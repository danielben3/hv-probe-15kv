"""Binary wire protocol and ADC scaling for the hv-probe-15kv wireless DAQ.

Wire format (little-endian, packed):
    24-byte header: struct format "<HBBBBHIIIHH"
        - magic          (u16): 0xAA55
        - version        (u8) : 1
        - mode           (u8) : 0 = STREAM, 1 = BURST
        - range_code     (u8) : 0 = 1:1000, 1 = 1:5000 unipolar, 2 = 1:10000 bipolar
        - flags          (u8) : bit0 = trig, bit1 = clamp, bit2 = low_bat
        - vbat_mv        (u16): battery voltage in millivolts
        - seq            (u32): monotonic frame sequence number
        - sample_rate_hz (u32): ADC sampling rate in Hz
        - trig_idx       (u32): trigger sample index within burst (0 in stream mode)
        - n_samples      (u16): number of uint16 ADC samples in payload
        - reserved       (u16): 0
    Payload: u16[n_samples] (little-endian, 12-bit ADC counts in 0..4095)
    Trailer: u32 IEEE 802.3 CRC32 (poly 0xEDB88320) over header + payload
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, IntFlag
import struct
from typing import Iterable, List, Sequence, Union
import zlib

import numpy as np

MAGIC: int = 0xAA55
MAGIC_BYTES: bytes = struct.pack("<H", MAGIC)
PROTO_VERSION: int = 1

HEADER_FMT: str = "<HBBBBHIIIHH"
HEADER_STRUCT = struct.Struct(HEADER_FMT)
HEADER_SIZE: int = HEADER_STRUCT.size  # 24 bytes
CRC_STRUCT = struct.Struct("<I")
CRC_SIZE: int = CRC_STRUCT.size  # 4 bytes

ADC_BITS: int = 12
ADC_MAX_COUNTS: int = (1 << ADC_BITS) - 1  # 4095
DEFAULT_VREF: float = 3.3

# Default network ports shared with ESP32-S3 WiFi bridge
CTRL_TCP_PORT: int = 5050
STREAM_UDP_PORT: int = 5051
BURST_TCP_PORT: int = 5052


class Mode(IntEnum):
    STREAM = 0
    BURST = 1


class RangeCode(IntEnum):
    RANGE_1000 = 0      # 1:1000 scope pass-through
    RANGE_5000_UNI = 1  # 1:5000 unipolar (0..3.0 V -> 0..15.0 kV)
    RANGE_10000_BIP = 2 # 1:10000 bipolar (1.65 +- 1.5 V -> +-15.0 kV)


RANGE_NAMES = {
    RangeCode.RANGE_1000: "1:1000 (pass-through)",
    RangeCode.RANGE_5000_UNI: "1:5000 unipolar (0..15 kV)",
    RangeCode.RANGE_10000_BIP: "1:10000 bipolar (±15 kV)",
}


class Flags(IntFlag):
    NONE = 0x00
    TRIG = 0x01
    CLAMP = 0x02
    LOW_BAT = 0x04


class ProtocolError(ValueError):
    """Raised when a binary DAQ frame fails framing, magic, version, or CRC checks."""


@dataclass(frozen=True)
class FrameHeader:
    magic: int
    version: int
    mode: Mode
    range_code: RangeCode
    flags: Flags
    vbat_mv: int
    seq: int
    sample_rate_hz: int
    trig_idx: int
    n_samples: int
    reserved: int = 0

    @property
    def triggered(self) -> bool:
        return bool(self.flags & Flags.TRIG)

    @property
    def clamped(self) -> bool:
        return bool(self.flags & Flags.CLAMP)

    @property
    def low_bat(self) -> bool:
        return bool(self.flags & Flags.LOW_BAT)

    @property
    def vbat_v(self) -> float:
        return self.vbat_mv / 1000.0

    @property
    def frame_size(self) -> int:
        return HEADER_SIZE + (2 * self.n_samples) + CRC_SIZE


@dataclass(frozen=True)
class DaqFrame:
    header: FrameHeader
    samples: np.ndarray  # dtype uint16, shape (n_samples,)
    crc32: int

    def to_kv(self, vref: float = DEFAULT_VREF) -> np.ndarray:
        """Convert this frame's ADC samples to kilovolts."""
        return adc_to_kv(self.samples, self.header.range_code, vref=vref)


def crc32_ieee(data: Union[bytes, bytearray, memoryview]) -> int:
    """Compute standard IEEE 802.3 CRC32 (reflected poly 0xEDB88320)."""
    return zlib.crc32(data) & 0xFFFFFFFF


def adc_to_kv(
    samples: Union[int, float, Sequence[int], np.ndarray],
    range_code: Union[int, RangeCode],
    vref: float = DEFAULT_VREF,
) -> Union[float, np.ndarray]:
    """Convert 12-bit ADC counts (0..4095) to probe input voltage in kV.

    Scaling rules:
      - range 0 (1:1000):         v_adc * 1000 / 1000 = v_adc (kV)
      - range 1 (1:5000 uni):     (counts / 4095.0) * vref * 5.0 (3.0 V -> 15.0 kV)
      - range 2 (1:10000 bip):    ((counts / 4095.0) * vref - vref / 2.0) * 10.0
                                  (3.15 V -> +15.0 kV, 1.65 V -> 0 kV, 0.15 V -> -15.0 kV)
    """
    rc = int(range_code)
    is_scalar = np.ndim(samples) == 0
    counts = np.asarray(samples, dtype=np.float64)
    v_adc = (counts / float(ADC_MAX_COUNTS)) * float(vref)

    if rc == RangeCode.RANGE_1000:
        kv = v_adc * (1000.0 / 1000.0)
    elif rc == RangeCode.RANGE_5000_UNI:
        kv = v_adc * 5.0
    elif rc == RangeCode.RANGE_10000_BIP:
        kv = (v_adc - (float(vref) / 2.0)) * 10.0
    else:
        raise ValueError(f"Unsupported range_code: {range_code!r}")

    if is_scalar:
        return float(kv)
    return kv


def kv_to_adc(
    kv: Union[int, float, Sequence[float], np.ndarray],
    range_code: Union[int, RangeCode],
    vref: float = DEFAULT_VREF,
) -> Union[int, np.ndarray]:
    """Inverse of adc_to_kv: convert probe voltage in kV to 12-bit ADC counts (0..4095)."""
    rc = int(range_code)
    is_scalar = np.ndim(kv) == 0
    kv_arr = np.asarray(kv, dtype=np.float64)

    if rc == RangeCode.RANGE_1000:
        v_adc = kv_arr
    elif rc == RangeCode.RANGE_5000_UNI:
        v_adc = kv_arr / 5.0
    elif rc == RangeCode.RANGE_10000_BIP:
        v_adc = (kv_arr / 10.0) + (float(vref) / 2.0)
    else:
        raise ValueError(f"Unsupported range_code: {range_code!r}")

    counts = np.rint((v_adc / float(vref)) * float(ADC_MAX_COUNTS))
    counts = np.clip(counts, 0, ADC_MAX_COUNTS).astype(np.uint16)

    if is_scalar:
        return int(counts)
    return counts


def pack_frame(
    samples: Union[Sequence[int], np.ndarray],
    *,
    mode: Union[int, Mode] = Mode.STREAM,
    range_code: Union[int, RangeCode] = RangeCode.RANGE_5000_UNI,
    flags: Union[int, Flags] = Flags.NONE,
    vbat_mv: int = 6600,
    seq: int = 0,
    sample_rate_hz: int = 50_000,
    trig_idx: int = 0,
    version: int = PROTO_VERSION,
    reserved: int = 0,
) -> bytes:
    """Serialize a DAQ frame into exact little-endian wire bytes with trailing CRC32."""
    arr = np.asarray(samples, dtype="<u2")
    if arr.ndim != 1:
        raise ValueError(f"samples must be 1-D, got shape {arr.shape}")
    n_samples = int(arr.size)
    if n_samples > 0xFFFF:
        raise ValueError(f"n_samples exceeds uint16 max: {n_samples}")

    header_bytes = HEADER_STRUCT.pack(
        MAGIC,
        int(version) & 0xFF,
        int(mode) & 0xFF,
        int(range_code) & 0xFF,
        int(flags) & 0xFF,
        int(vbat_mv) & 0xFFFF,
        int(seq) & 0xFFFFFFFF,
        int(sample_rate_hz) & 0xFFFFFFFF,
        int(trig_idx) & 0xFFFFFFFF,
        n_samples,
        int(reserved) & 0xFFFF,
    )
    payload_bytes = arr.tobytes()
    body = header_bytes + payload_bytes
    crc = crc32_ieee(body)
    return body + CRC_STRUCT.pack(crc)


def unpack_header(data: Union[bytes, bytearray, memoryview]) -> FrameHeader:
    """Parse and validate the 24-byte DAQ frame header."""
    if len(data) < HEADER_SIZE:
        raise ProtocolError(f"Header truncated: got {len(data)} bytes, need {HEADER_SIZE}")

    (
        magic,
        version,
        mode_raw,
        range_raw,
        flags_raw,
        vbat_mv,
        seq,
        sample_rate_hz,
        trig_idx,
        n_samples,
        reserved,
    ) = HEADER_STRUCT.unpack_from(data, 0)

    if magic != MAGIC:
        raise ProtocolError(f"Invalid magic: 0x{magic:04X} (expected 0x{MAGIC:04X})")
    if version != PROTO_VERSION:
        raise ProtocolError(f"Unsupported protocol version: {version} (expected {PROTO_VERSION})")

    try:
        mode = Mode(mode_raw)
    except ValueError as exc:
        raise ProtocolError(f"Invalid mode: {mode_raw}") from exc

    try:
        range_code = RangeCode(range_raw)
    except ValueError as exc:
        raise ProtocolError(f"Invalid range_code: {range_raw}") from exc

    return FrameHeader(
        magic=magic,
        version=version,
        mode=mode,
        range_code=range_code,
        flags=Flags(flags_raw),
        vbat_mv=vbat_mv,
        seq=seq,
        sample_rate_hz=sample_rate_hz,
        trig_idx=trig_idx,
        n_samples=n_samples,
        reserved=reserved,
    )


def unpack_frame(data: Union[bytes, bytearray, memoryview]) -> DaqFrame:
    """Parse and CRC-verify a complete binary DAQ frame."""
    mv = memoryview(data)
    header = unpack_header(mv)
    expected_len = header.frame_size
    if len(mv) != expected_len:
        raise ProtocolError(
            f"Frame length mismatch: got {len(mv)} bytes, expected {expected_len} "
            f"(n_samples={header.n_samples})"
        )

    body = mv[: expected_len - CRC_SIZE]
    (rx_crc,) = CRC_STRUCT.unpack_from(mv, expected_len - CRC_SIZE)
    calc_crc = crc32_ieee(body)
    if rx_crc != calc_crc:
        raise ProtocolError(
            f"CRC32 mismatch on seq={header.seq}: rx=0x{rx_crc:08X}, calc=0x{calc_crc:08X}"
        )

    payload_mv = mv[HEADER_SIZE : expected_len - CRC_SIZE]
    samples = np.frombuffer(payload_mv, dtype="<u2").copy()
    return DaqFrame(header=header, samples=samples, crc32=rx_crc)


class FrameStreamDecoder:
    """Incremental byte-stream decoder for TCP burst connections.

    Handles arbitrary TCP packet fragmentation and resynchronizes on magic
    0xAA55 if corrupted bytes appear in the stream.
    """

    def __init__(self) -> None:
        self._buf = bytearray()
        self.crc_errors: int = 0
        self.resync_bytes: int = 0

    def feed(self, chunk: bytes) -> List[DaqFrame]:
        """Feed received bytes and return any complete, CRC-valid frames."""
        if chunk:
            self._buf.extend(chunk)

        frames: List[DaqFrame] = []
        while True:
            if len(self._buf) < 2:
                break

            idx = self._buf.find(MAGIC_BYTES)
            if idx == -1:
                # Keep last byte in case it is 0x55 (start of 0xAA55)
                drop = len(self._buf) - 1
                if drop > 0:
                    del self._buf[:drop]
                    self.resync_bytes += drop
                break

            if idx > 0:
                del self._buf[:idx]
                self.resync_bytes += idx

            if len(self._buf) < HEADER_SIZE:
                break

            try:
                header = unpack_header(self._buf)
            except ProtocolError:
                # False magic sync; advance by 1 byte and continue scanning
                del self._buf[:1]
                self.resync_bytes += 1
                continue

            frame_len = header.frame_size
            if len(self._buf) < frame_len:
                break

            raw_frame = bytes(self._buf[:frame_len])
            try:
                frame = unpack_frame(raw_frame)
            except ProtocolError:
                self.crc_errors += 1
                del self._buf[:2]
                self.resync_bytes += 2
                continue

            del self._buf[:frame_len]
            frames.append(frame)

        return frames

    @property
    def buffered_bytes(self) -> int:
        return len(self._buf)
