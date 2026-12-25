"""
Host-runnable protocol, CRC32, frame validation, and JSON control parser tests
for the ESP32-S3 WiFi Bridge firmware (C:\\Repos\\hv-probe-15kv\\daq\\esp32_fw).
"""

import json
import re
import struct
import unittest
import zlib
from pathlib import Path

FW_ROOT = Path(__file__).resolve().parents[1]
PROTO_H = FW_ROOT / "include" / "daq_proto.h"
SPI_RX_CPP = FW_ROOT / "src" / "spi_slave_rx.cpp"
WIFI_TX_H = FW_ROOT / "src" / "wifi_tx.h"
WIFI_TX_CPP = FW_ROOT / "src" / "wifi_tx.cpp"
MAIN_CPP = FW_ROOT / "src" / "main.cpp"
PLATFORMIO_INI = FW_ROOT / "platformio.ini"

HEADER_FMT = "<HBBBBHIIIHH"
HEADER_SIZE = 24
PROTO_MAGIC = 0xAA55
PROTO_VERSION = 1
MAX_SAMPLES = 1024
CRC32_POLY = 0xEDB88320

MODE_STREAM = 0
MODE_BURST = 1

RANGE_1000 = 0
RANGE_5000_UNI = 1
RANGE_10000_BIP = 2

FLAG_TRIG = 1 << 0
FLAG_CLAMP = 1 << 1
FLAG_LOW_BAT = 1 << 2


def crc32_ieee_bitbybit(data: bytes) -> int:
    """Reference bit-by-bit IEEE 802.3 CRC32 matching daq_crc32_ieee() in daq_proto.h."""
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ CRC32_POLY
            else:
                crc >>= 1
    return (~crc) & 0xFFFFFFFF


def build_frame(
    mode: int,
    range_code: int,
    flags: int,
    vbat_mv: int,
    seq: int,
    sample_rate_hz: int,
    trig_idx: int,
    samples: list[int],
    magic: int = PROTO_MAGIC,
    version: int = PROTO_VERSION,
    reserved: int = 0,
) -> bytes:
    hdr = struct.pack(
        HEADER_FMT,
        magic,
        version,
        mode,
        range_code,
        flags,
        vbat_mv,
        seq,
        sample_rate_hz,
        trig_idx,
        len(samples),
        reserved,
    )
    payload = struct.pack(f"<{len(samples)}H", *samples) if samples else b""
    body = hdr + payload
    crc = crc32_ieee_bitbybit(body)
    return body + struct.pack("<I", crc)


def validate_frame(buf: bytes) -> tuple[str, dict | None]:
    """Mirror of daq_frame_validate() in include/daq_proto.h."""
    if len(buf) < HEADER_SIZE + 4:
        return "DAQ_ERR_TOO_SHORT", None
    (
        magic,
        version,
        mode,
        range_code,
        flags,
        vbat_mv,
        seq,
        sample_rate_hz,
        trig_idx,
        n_samples,
        reserved,
    ) = struct.unpack_from(HEADER_FMT, buf, 0)

    if magic != PROTO_MAGIC:
        return "DAQ_ERR_BAD_MAGIC", None
    if version != PROTO_VERSION:
        return "DAQ_ERR_BAD_VERSION", None
    if mode > MODE_BURST:
        return "DAQ_ERR_BAD_MODE", None
    if range_code > RANGE_10000_BIP:
        return "DAQ_ERR_BAD_RANGE", None
    if n_samples > MAX_SAMPLES:
        return "DAQ_ERR_TOO_MANY_SAMPLES", None

    expected_len = HEADER_SIZE + n_samples * 2 + 4
    if len(buf) < expected_len:
        return "DAQ_ERR_LENGTH_MISMATCH", None

    crc_offset = expected_len - 4
    expected_crc = crc32_ieee_bitbybit(buf[:crc_offset])
    (wire_crc,) = struct.unpack_from("<I", buf, crc_offset)
    if expected_crc != wire_crc:
        return "DAQ_ERR_BAD_CRC", None

    return "DAQ_OK", {
        "magic": magic,
        "version": version,
        "mode": mode,
        "range_code": range_code,
        "flags": flags,
        "vbat_mv": vbat_mv,
        "seq": seq,
        "sample_rate_hz": sample_rate_hz,
        "trig_idx": trig_idx,
        "n_samples": n_samples,
        "reserved": reserved,
        "frame_len": expected_len,
    }


def parse_ctrl_json(raw: str) -> tuple[bool, dict]:
    """Reference mirror of daq_parse_ctrl_json() in src/wifi_tx.cpp."""
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return False, {"error": "malformed_json"}

    if not isinstance(obj, dict) or not isinstance(obj.get("cmd"), str):
        return False, {"error": "missing_cmd"}

    cmd = obj["cmd"]
    if cmd in ("arm", "disarm", "status"):
        return True, {"cmd": cmd}

    if cmd == "set_mode":
        if "mode" not in obj:
            return False, {"error": "missing_mode"}
        m = obj["mode"]
        if isinstance(m, str):
            low = m.lower()
            if low == "stream":
                return True, {"cmd": cmd, "mode": MODE_STREAM}
            if low == "burst":
                return True, {"cmd": cmd, "mode": MODE_BURST}
            return False, {"error": "invalid_mode"}
        if isinstance(m, int) and not isinstance(m, bool) and m in (MODE_STREAM, MODE_BURST):
            return True, {"cmd": cmd, "mode": m}
        return False, {"error": "invalid_mode"}

    if cmd == "set_rate":
        r = obj.get("rate_hz")
        if isinstance(r, int) and not isinstance(r, bool) and 1000 <= r <= 4_000_000:
            return True, {"cmd": cmd, "rate_hz": r}
        return False, {"error": "invalid_rate_hz"}

    if cmd == "set_trig_mv":
        t = obj.get("trig_mv")
        if isinstance(t, int) and not isinstance(t, bool) and 0 <= t <= 3300:
            return True, {"cmd": cmd, "trig_mv": t}
        return False, {"error": "invalid_trig_mv"}

    return False, {"error": "unknown_cmd"}


class TestEsp32Protocol(unittest.TestCase):
    def test_header_size_and_field_order(self):
        self.assertEqual(struct.calcsize(HEADER_FMT), 24)
        text = PROTO_H.read_text(encoding="utf-8")

        # Verify exact C struct fields in order inside daq_frame_header_t
        m = re.search(r"typedef\s+struct.*?\{(.*?)\}\s*daq_frame_header_t;", text, re.S)
        self.assertIsNotNone(m, "daq_frame_header_t struct not found in include/daq_proto.h")
        body = m.group(1)
        fields = re.findall(r"\b(uint(?:8|16|32)_t)\s+(\w+)\s*;", body)
        expected_fields = [
            ("uint16_t", "magic"),
            ("uint8_t", "version"),
            ("uint8_t", "mode"),
            ("uint8_t", "range_code"),
            ("uint8_t", "flags"),
            ("uint16_t", "vbat_mv"),
            ("uint32_t", "seq"),
            ("uint32_t", "sample_rate_hz"),
            ("uint32_t", "trig_idx"),
            ("uint16_t", "n_samples"),
            ("uint16_t", "reserved"),
        ]
        self.assertEqual(fields, expected_fields)

        # Verify key constants and ports in daq_proto.h
        self.assertIn("#define DAQ_PROTO_MAGIC             0xAA55u", text)
        self.assertIn("#define DAQ_PROTO_VERSION           1u", text)
        self.assertIn("#define DAQ_HEADER_SIZE             24u", text)
        self.assertIn("#define DAQ_CRC32_POLY              0xEDB88320u", text)
        self.assertIn("#define DAQ_PORT_CTRL_TCP           5050u", text)
        self.assertIn("#define DAQ_PORT_STREAM_UDP         5051u", text)
        self.assertIn("#define DAQ_PORT_BURST_TCP          5052u", text)

    def test_crc32_ieee_standard_vector(self):
        vec = b"123456789"
        self.assertEqual(crc32_ieee_bitbybit(vec), 0xCBF43926)
        self.assertEqual(zlib.crc32(vec) & 0xFFFFFFFF, 0xCBF43926)
        self.assertEqual(crc32_ieee_bitbybit(b""), zlib.crc32(b"") & 0xFFFFFFFF)
        self.assertEqual(crc32_ieee_bitbybit(b"\x00\x55\xAA\xFF"), zlib.crc32(b"\x00\x55\xAA\xFF") & 0xFFFFFFFF)

    def test_frame_build_and_validate_stream_and_burst(self):
        samples = [0, 1024, 2048, 3072, 4095]
        frame = build_frame(
            mode=MODE_STREAM,
            range_code=RANGE_10000_BIP,
            flags=FLAG_TRIG | FLAG_LOW_BAT,
            vbat_mv=5900,
            seq=42,
            sample_rate_hz=100_000,
            trig_idx=0,
            samples=samples,
        )
        # Exact wire length: 24 + 5*2 + 4 = 38 bytes
        self.assertEqual(len(frame), 38)
        # Verify little-endian magic bytes 0x55, 0xAA
        self.assertEqual(frame[0:2], b"\x55\xaa")
        # Verify CRC matches zlib.crc32
        (wire_crc,) = struct.unpack_from("<I", frame, 34)
        self.assertEqual(wire_crc, zlib.crc32(frame[:34]) & 0xFFFFFFFF)

        status, hdr = validate_frame(frame)
        self.assertEqual(status, "DAQ_OK")
        self.assertEqual(hdr["seq"], 42)
        self.assertEqual(hdr["vbat_mv"], 5900)
        self.assertEqual(hdr["n_samples"], 5)

        # Fixed-size DMA padding trailing bytes must still validate cleanly
        padded_dma = frame + b"\x00" * (2080 - len(frame))
        status_p, hdr_p = validate_frame(padded_dma)
        self.assertEqual(status_p, "DAQ_OK")
        self.assertEqual(hdr_p["frame_len"], 38)

        # Burst mode with 512 samples
        burst_samples = [(i * 7) & 0x0FFF for i in range(512)]
        burst_frame = build_frame(
            mode=MODE_BURST,
            range_code=RANGE_5000_UNI,
            flags=FLAG_TRIG | FLAG_CLAMP,
            vbat_mv=6500,
            seq=1001,
            sample_rate_hz=4_000_000,
            trig_idx=12000,
            samples=burst_samples,
        )
        self.assertEqual(len(burst_frame), 24 + 1024 + 4)
        st_b, hdr_b = validate_frame(burst_frame)
        self.assertEqual(st_b, "DAQ_OK")
        self.assertEqual(hdr_b["mode"], MODE_BURST)
        self.assertEqual(hdr_b["trig_idx"], 12000)

    def test_frame_validation_rejects_corruption(self):
        good = bytearray(
            build_frame(MODE_STREAM, RANGE_1000, 0, 4100, 1, 50_000, 0, [100, 200, 300])
        )

        # Bad magic
        bad_magic = bytearray(good)
        bad_magic[0] ^= 0xFF
        self.assertEqual(validate_frame(bytes(bad_magic))[0], "DAQ_ERR_BAD_MAGIC")

        # Bad version
        bad_ver = bytearray(good)
        bad_ver[2] = 99
        self.assertEqual(validate_frame(bytes(bad_ver))[0], "DAQ_ERR_BAD_VERSION")

        # Corrupted payload bitflip -> bad CRC
        bad_crc = bytearray(good)
        bad_crc[25] ^= 0x01
        self.assertEqual(validate_frame(bytes(bad_crc))[0], "DAQ_ERR_BAD_CRC")

        # Truncated frame
        self.assertEqual(validate_frame(bytes(good[:-2]))[0], "DAQ_ERR_LENGTH_MISMATCH")
        self.assertEqual(validate_frame(b"\x55\xaa")[0], "DAQ_ERR_TOO_SHORT")

    def test_json_control_parser(self):
        ok, res = parse_ctrl_json('{"cmd": "arm"}')
        self.assertTrue(ok)
        self.assertEqual(res["cmd"], "arm")

        ok, res = parse_ctrl_json('{"cmd": "disarm"}')
        self.assertTrue(ok)
        self.assertEqual(res["cmd"], "disarm")

        ok, res = parse_ctrl_json('{"cmd": "status"}')
        self.assertTrue(ok)
        self.assertEqual(res["cmd"], "status")

        ok, res = parse_ctrl_json('{"cmd": "set_mode", "mode": "stream"}')
        self.assertTrue(ok)
        self.assertEqual(res["mode"], MODE_STREAM)

        ok, res = parse_ctrl_json('{"cmd": "set_mode", "mode": "burst"}')
        self.assertTrue(ok)
        self.assertEqual(res["mode"], MODE_BURST)

        ok, res = parse_ctrl_json('{"cmd": "set_mode", "mode": 1}')
        self.assertTrue(ok)
        self.assertEqual(res["mode"], MODE_BURST)

        ok, res = parse_ctrl_json('{"cmd": "set_rate", "rate_hz": 4000000}')
        self.assertTrue(ok)
        self.assertEqual(res["rate_hz"], 4_000_000)

        ok, res = parse_ctrl_json('{"cmd": "set_trig_mv", "trig_mv": 1650}')
        self.assertTrue(ok)
        self.assertEqual(res["trig_mv"], 1650)

        # Invalid cases
        self.assertFalse(parse_ctrl_json('{"cmd": "set_mode", "mode": "invalid"}')[0])
        self.assertFalse(parse_ctrl_json('{"cmd": "set_rate", "rate_hz": 50000000}')[0])
        self.assertFalse(parse_ctrl_json('{"cmd": "set_trig_mv", "trig_mv": 5000}')[0])
        self.assertFalse(parse_ctrl_json('{"cmd": "reboot"}')[0])
        self.assertFalse(parse_ctrl_json("not json")[0])

    def test_firmware_files_and_architecture_symbols(self):
        for p in (PLATFORMIO_INI, PROTO_H, SPI_RX_CPP, WIFI_TX_H, WIFI_TX_CPP, MAIN_CPP):
            self.assertTrue(p.is_file(), f"Missing required firmware file: {p}")

        pio_txt = PLATFORMIO_INI.read_text(encoding="utf-8")
        self.assertIn("board = esp32-s3-devkitc-1", pio_txt)
        self.assertIn("framework = espidf", pio_txt)

        spi_txt = SPI_RX_CPP.read_text(encoding="utf-8")
        self.assertIn("spi_slave_initialize", spi_txt)
        self.assertIn("SPI_DMA_CH_AUTO", spi_txt)
        self.assertIn("data_ready_isr_handler", spi_txt)
        self.assertIn("daq_frame_validate", spi_txt)

        wifi_txt = WIFI_TX_CPP.read_text(encoding="utf-8")
        for kw in ("DAQ_PORT_STREAM_UDP", "DAQ_PORT_BURST_TCP", "DAQ_PORT_CTRL_TCP",
                   "\"arm\"", "\"disarm\"", "\"set_mode\"", "\"set_rate\"", "\"set_trig_mv\"", "\"status\""):
            self.assertIn(kw, wifi_txt)

        main_txt = MAIN_CPP.read_text(encoding="utf-8")
        self.assertIn("xTaskCreatePinnedToCore", main_txt)
        self.assertIn("DAQ_CORE_SPI", main_txt)
        self.assertIn("DAQ_CORE_WIFI", main_txt)
        self.assertIn("battery_watchdog_task", main_txt)
        self.assertIn("VBAT_WARN_MV       = 6000u", main_txt)
        self.assertIn("VBAT_CRITICAL_MV   = 5500u", main_txt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
