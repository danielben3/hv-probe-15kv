"""End-to-end automated test suite for the hv-probe-15kv PC receiver.

Covers:
  1. Wire format layout (exact 24-byte header + payload + IEEE CRC32) & CRC32 test vector.
  2. adc_to_kv / kv_to_adc accuracy across all 3 ranges (+15 kV, 0 V, -15 kV).
  3. Live localhost UDP stream + TCP burst loopback between sim_sender and daq_receiver,
     plus TCP JSON control client <-> mock control server.
  4. CSV + JSON (+ PNG plot) shot export verification on disk.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
import struct
import tempfile
import time
import unittest

import numpy as np

from daq_receiver import ControlClient, DaqReceiver
from protocol import (
    CRC_SIZE,
    HEADER_FMT,
    HEADER_SIZE,
    MAGIC,
    PROTO_VERSION,
    Flags,
    FrameStreamDecoder,
    Mode,
    ProtocolError,
    RangeCode,
    adc_to_kv,
    crc32_ieee,
    kv_to_adc,
    pack_frame,
    unpack_frame,
)
from sim_sender import MockControlServer, send_tcp_burst, send_udp_stream


class TestProtocolWireFormat(unittest.TestCase):
    def test_header_size_and_crc32_vector(self) -> None:
        self.assertEqual(HEADER_SIZE, 24)
        self.assertEqual(struct.calcsize(HEADER_FMT), 24)
        self.assertEqual(CRC_SIZE, 4)
        # Standard IEEE 802.3 CRC32 check value
        self.assertEqual(crc32_ieee(b"123456789"), 0xCBF43926)

    def test_exact_wire_bytes_and_roundtrip(self) -> None:
        samples = [0, 2048, 3723, 4095]
        raw = pack_frame(
            samples,
            mode=Mode.BURST,
            range_code=RangeCode.RANGE_5000_UNI,
            flags=Flags.TRIG | Flags.LOW_BAT,
            vbat_mv=6420,
            seq=0x11223344,
            sample_rate_hz=4_000_000,
            trig_idx=512,
            reserved=0,
        )
        # Total size = 24 + 4*2 + 4 = 36 bytes
        self.assertEqual(len(raw), 36)

        # Verify exact little-endian header bytes
        expected_hdr = struct.pack(
            "<HBBBBHIIIHH",
            MAGIC,
            PROTO_VERSION,
            1,       # BURST
            1,       # 1:5000 unipolar
            0x05,    # TRIG | LOW_BAT
            6420,
            0x11223344,
            4_000_000,
            512,
            4,
            0,
        )
        self.assertEqual(raw[:24], expected_hdr)
        self.assertEqual(raw[0:2], b"\x55\xaa")

        expected_payload = struct.pack("<4H", *samples)
        self.assertEqual(raw[24:32], expected_payload)

        expected_crc = crc32_ieee(expected_hdr + expected_payload)
        self.assertEqual(struct.unpack("<I", raw[32:36])[0], expected_crc)

        # Round-trip unpack
        frame = unpack_frame(raw)
        self.assertEqual(frame.header.magic, MAGIC)
        self.assertEqual(frame.header.version, PROTO_VERSION)
        self.assertEqual(frame.header.mode, Mode.BURST)
        self.assertEqual(frame.header.range_code, RangeCode.RANGE_5000_UNI)
        self.assertTrue(frame.header.triggered)
        self.assertFalse(frame.header.clamped)
        self.assertTrue(frame.header.low_bat)
        self.assertEqual(frame.header.vbat_mv, 6420)
        self.assertEqual(frame.header.seq, 0x11223344)
        self.assertEqual(frame.header.sample_rate_hz, 4_000_000)
        self.assertEqual(frame.header.trig_idx, 512)
        self.assertEqual(frame.header.n_samples, 4)
        self.assertEqual(frame.crc32, expected_crc)
        np.testing.assert_array_equal(frame.samples, np.array(samples, dtype=np.uint16))

    def test_corrupted_frame_rejection(self) -> None:
        raw = bytearray(pack_frame([100, 200, 300], seq=7))

        # Flip 1 bit in payload -> CRC mismatch
        bad_crc = bytearray(raw)
        bad_crc[25] ^= 0x01
        with self.assertRaises(ProtocolError):
            unpack_frame(bad_crc)

        # Bad magic
        bad_magic = bytearray(raw)
        bad_magic[0] = 0x00
        with self.assertRaises(ProtocolError):
            unpack_frame(bad_magic)

        # Truncated
        with self.assertRaises(ProtocolError):
            unpack_frame(raw[:-2])

    def test_stream_decoder_fragmentation_and_resync(self) -> None:
        f1 = pack_frame([10, 20, 30], mode=Mode.BURST, seq=1)
        f2 = pack_frame([40, 50, 60, 70], mode=Mode.BURST, seq=2)
        stream = b"\x00\xde\xad\xbe" + f1 + b"\xff" + f2

        dec = FrameStreamDecoder()
        out = []
        # Feed 7 bytes at a time to exercise arbitrary TCP fragmentation
        for i in range(0, len(stream), 7):
            out.extend(dec.feed(stream[i : i + 7]))

        self.assertEqual(len(out), 2)
        self.assertEqual(out[0].header.seq, 1)
        self.assertEqual(out[1].header.seq, 2)
        self.assertEqual(dec.buffered_bytes, 0)
        self.assertEqual(dec.resync_bytes, 5)


class TestAdcToKvScaling(unittest.TestCase):
    def test_range_0_1000_passthrough(self) -> None:
        self.assertAlmostEqual(adc_to_kv(0, RangeCode.RANGE_1000), 0.0, places=6)
        self.assertAlmostEqual(adc_to_kv(4095, RangeCode.RANGE_1000, vref=3.3), 3.3, places=6)
        c_1v5 = kv_to_adc(1.5, RangeCode.RANGE_1000, vref=3.3)
        self.assertAlmostEqual(adc_to_kv(c_1v5, RangeCode.RANGE_1000, vref=3.3), 1.5, delta=0.002)

    def test_range_1_5000_unipolar(self) -> None:
        # 0 V -> 0 kV
        self.assertAlmostEqual(adc_to_kv(0, RangeCode.RANGE_5000_UNI, vref=3.3), 0.0, places=6)
        # 3.0 V -> 15.0 kV (exact counts = 3.0/3.3 * 4095 = 3722.727 -> 3723)
        c_15kv = kv_to_adc(15.0, RangeCode.RANGE_5000_UNI, vref=3.3)
        self.assertEqual(c_15kv, 3723)
        self.assertAlmostEqual(adc_to_kv(c_15kv, RangeCode.RANGE_5000_UNI, vref=3.3), 15.0, delta=0.005)
        # Exact floating check at 3.0V equivalent
        self.assertAlmostEqual(adc_to_kv(4095.0 * (3.0 / 3.3), RangeCode.RANGE_5000_UNI, vref=3.3), 15.0, places=9)

    def test_range_2_10000_bipolar(self) -> None:
        # +15.0 kV <-> 3.15 V
        c_pos = kv_to_adc(+15.0, RangeCode.RANGE_10000_BIP, vref=3.3)
        self.assertAlmostEqual(adc_to_kv(c_pos, RangeCode.RANGE_10000_BIP, vref=3.3), +15.0, delta=0.01)
        # 0.0 kV <-> 1.65 V
        c_zero = kv_to_adc(0.0, RangeCode.RANGE_10000_BIP, vref=3.3)
        self.assertAlmostEqual(adc_to_kv(c_zero, RangeCode.RANGE_10000_BIP, vref=3.3), 0.0, delta=0.01)
        # -15.0 kV <-> 0.15 V
        c_neg = kv_to_adc(-15.0, RangeCode.RANGE_10000_BIP, vref=3.3)
        self.assertAlmostEqual(adc_to_kv(c_neg, RangeCode.RANGE_10000_BIP, vref=3.3), -15.0, delta=0.01)

        # Vectorized numpy array check
        arr = np.array([c_neg, c_zero, c_pos], dtype=np.uint16)
        kv_arr = adc_to_kv(arr, RangeCode.RANGE_10000_BIP, vref=3.3)
        self.assertIsInstance(kv_arr, np.ndarray)
        np.testing.assert_allclose(kv_arr, [-15.0, 0.0, 15.0], atol=0.01)

    def test_invalid_range_raises(self) -> None:
        with self.assertRaises(ValueError):
            adc_to_kv(100, 99)


class TestEndToEndLoopbackAndExport(unittest.TestCase):
    def test_live_udp_stream_tcp_burst_and_disk_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)

            with DaqReceiver(
                bind_host="127.0.0.1",
                udp_port=0,
                tcp_port=0,
                output_dir=out_dir,
                save_plot=True,
            ) as rx:
                udp_port = rx.bound_udp_port
                tcp_port = rx.bound_tcp_port
                self.assertGreater(udp_port, 0)
                self.assertGreater(tcp_port, 0)

                # 1. Live UDP STREAM loopback (15 kV charging ramp)
                n_stream_frames = send_udp_stream(
                    host="127.0.0.1",
                    port=udp_port,
                    n_samples=4096,
                    chunk_size=512,
                    sample_rate_hz=50_000,
                    range_code=RangeCode.RANGE_5000_UNI,
                    target_kv=15.0,
                    inter_packet_delay_s=0.002,
                )
                self.assertEqual(n_stream_frames, 8)

                deadline = time.monotonic() + 3.0
                while rx.stats.stream_frames_ok < n_stream_frames and time.monotonic() < deadline:
                    time.sleep(0.02)

                self.assertEqual(rx.stats.stream_frames_ok, n_stream_frames)
                self.assertEqual(rx.stats.stream_crc_errors, 0)
                self.assertEqual(rx.stats.stream_seq_drops, 0)
                self.assertEqual(rx.stats.stream_samples_total, 4096)

                _t_s, stream_kv = rx.get_stream_waveform_kv()
                self.assertEqual(stream_kv.size, 4096)
                self.assertLess(float(stream_kv[0]), 0.5)
                self.assertAlmostEqual(float(np.max(stream_kv)), 15.0, delta=0.2)

                # 2. Live TCP BURST loopback — unipolar 1:5000 (0..+15 kV)
                n_burst_1 = send_tcp_burst(
                    host="127.0.0.1",
                    port=tcp_port,
                    n_samples=4096,
                    chunk_size=512,
                    sample_rate_hz=4_000_000,
                    trig_idx=512,
                    range_code=RangeCode.RANGE_5000_UNI,
                    peak_kv=15.0,
                    start_seq=100,
                )
                self.assertEqual(n_burst_1, 8)

                # 3. Live TCP BURST loopback — bipolar 1:10000 (+-15 kV damped ringing)
                n_burst_2 = send_tcp_burst(
                    host="127.0.0.1",
                    port=tcp_port,
                    n_samples=2048,
                    chunk_size=512,
                    sample_rate_hz=4_000_000,
                    trig_idx=256,
                    range_code=RangeCode.RANGE_10000_BIP,
                    peak_kv=15.0,
                    start_seq=200,
                )
                self.assertEqual(n_burst_2, 4)

                deadline = time.monotonic() + 5.0
                while rx.stats.burst_shots_ok < 2 and time.monotonic() < deadline:
                    time.sleep(0.02)

                self.assertEqual(rx.stats.burst_shots_ok, 2)
                self.assertEqual(rx.stats.burst_frames_ok, n_burst_1 + n_burst_2)
                self.assertEqual(rx.stats.burst_crc_errors, 0)

                # Verify both reassembled shots and their on-disk exports
                shots_by_seq = {s.first_seq: (s, p) for s, p in rx.burst_shots}
                self.assertIn(100, shots_by_seq)
                self.assertIn(200, shots_by_seq)

                shot_uni, paths_uni = shots_by_seq[100]
                self.assertEqual(shot_uni.n_samples, 4096)
                self.assertEqual(shot_uni.sample_rate_hz, 4_000_000)
                self.assertEqual(shot_uni.trig_idx, 512)
                self.assertTrue(bool(shot_uni.flags & Flags.TRIG))
                self.assertAlmostEqual(float(np.max(shot_uni.voltage_kv)), 15.0, delta=0.15)
                self.assertIsNotNone(paths_uni)
                assert paths_uni is not None

                # Verify JSON + CSV + PNG on disk for unipolar shot
                self.assertTrue(paths_uni.csv_path.is_file())
                self.assertTrue(paths_uni.json_path.is_file())
                self.assertIsNotNone(paths_uni.plot_path)
                assert paths_uni.plot_path is not None
                self.assertTrue(paths_uni.plot_path.is_file())
                self.assertTrue(paths_uni.plot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

                meta = json.loads(paths_uni.json_path.read_text(encoding="utf-8"))
                self.assertEqual(meta["instrument"], "hv-probe-15kv")
                self.assertEqual(meta["mode"], "BURST")
                self.assertEqual(meta["sample_rate_hz"], 4_000_000)
                self.assertEqual(meta["n_samples"], 4096)
                self.assertEqual(meta["trig_idx"], 512)
                self.assertEqual(meta["csv_file"], paths_uni.csv_path.name)
                self.assertTrue(meta["flags"]["triggered"])
                self.assertAlmostEqual(meta["stats"]["v_max_kv"], 15.0, delta=0.15)

                with paths_uni.csv_path.open("r", encoding="utf-8") as fh:
                    reader = csv.DictReader(fh)
                    self.assertEqual(
                        reader.fieldnames,
                        ["sample_idx", "time_us", "adc_raw", "voltage_kv", "voltage_v"],
                    )
                    rows = list(reader)
                self.assertEqual(len(rows), 4096)
                self.assertAlmostEqual(float(rows[512]["time_us"]), 0.0, places=4)
                csv_max_kv = max(float(r["voltage_kv"]) for r in rows)
                self.assertAlmostEqual(csv_max_kv, meta["stats"]["v_max_kv"], delta=1e-4)

                # Verify bipolar shot shows both positive (+15 kV) and negative (< -5 kV) swing
                shot_bip, paths_bip = shots_by_seq[200]
                self.assertEqual(shot_bip.n_samples, 2048)
                self.assertAlmostEqual(float(np.max(shot_bip.voltage_kv)), 15.0, delta=0.2)
                self.assertLess(float(np.min(shot_bip.voltage_kv)), -5.0)
                self.assertIsNotNone(paths_bip)
                assert paths_bip is not None
                self.assertTrue(paths_bip.csv_path.is_file())
                self.assertTrue(paths_bip.json_path.is_file())

    def test_tcp_json_control_client(self) -> None:
        with MockControlServer(host="127.0.0.1", port=0) as srv:
            client = ControlClient(host="127.0.0.1", port=srv.bound_port)

            r1 = client.status()
            self.assertTrue(r1["ok"])
            self.assertFalse(r1["state"]["armed"])

            r2 = client.set_mode("BURST")
            self.assertTrue(r2["ok"])
            self.assertEqual(r2["state"]["mode"], "BURST")

            r3 = client.set_rate(4_000_000)
            self.assertTrue(r3["ok"])
            self.assertEqual(r3["state"]["rate_hz"], 4_000_000)

            r4 = client.set_trig_mv(750)
            self.assertTrue(r4["ok"])
            self.assertEqual(r4["state"]["trig_mv"], 750)

            r5 = client.arm()
            self.assertTrue(r5["ok"])
            self.assertTrue(r5["state"]["armed"])

            r6 = client.disarm()
            self.assertTrue(r6["ok"])
            self.assertFalse(r6["state"]["armed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
