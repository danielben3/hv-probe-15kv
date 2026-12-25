"""Multi-threaded PC WiFi DAQ receiver, burst reassembler, control client, and exporter.

Network architecture (matches ESP32-S3 WiFi bridge):
  - UDP port 5051: Live STREAM mode frames (10-100 kSPS continuous telemetry)
  - TCP port 5052: Reliable BURST mode shot upload (4 MSPS high-speed capture)
  - TCP port 5050: JSON control channel (arm, disarm, set_mode, set_rate, set_trig_mv, status)

Exports completed shots as emla-rs compatible CSV + JSON metadata files,
with optional high-DPI matplotlib waveform plots.
"""

from __future__ import annotations

import argparse
from collections import deque
import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import socket
import threading
import time
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

import numpy as np

from protocol import (
    BURST_TCP_PORT,
    CTRL_TCP_PORT,
    DEFAULT_VREF,
    Flags,
    FrameStreamDecoder,
    Mode,
    ProtocolError,
    RANGE_NAMES,
    RangeCode,
    STREAM_UDP_PORT,
    DaqFrame,
    adc_to_kv,
    unpack_frame,
)

logger = logging.getLogger("hv_probe_daq")


@dataclass
class ReceiverStats:
    stream_frames_ok: int = 0
    stream_crc_errors: int = 0
    stream_seq_drops: int = 0
    stream_samples_total: int = 0
    burst_shots_ok: int = 0
    burst_frames_ok: int = 0
    burst_crc_errors: int = 0
    last_vbat_mv: int = 0
    last_flags: int = 0
    last_range_code: int = 0


@dataclass
class BurstShot:
    """Reassembled multi-frame BURST capture."""

    samples: np.ndarray          # uint16 ADC counts
    voltage_kv: np.ndarray       # float64 calibrated probe voltage in kV
    time_s: np.ndarray           # float64 time vector relative to trigger (t=0 at trig_idx)
    sample_rate_hz: int
    range_code: RangeCode
    trig_idx: int
    vbat_mv: int
    flags: Flags
    first_seq: int
    last_seq: int
    frame_count: int
    timestamp_utc: str
    vref: float = DEFAULT_VREF

    @property
    def n_samples(self) -> int:
        return int(self.samples.size)

    def summary_stats(self) -> Dict[str, float]:
        if self.voltage_kv.size == 0:
            return {
                "v_min_kv": 0.0,
                "v_max_kv": 0.0,
                "v_peak_abs_kv": 0.0,
                "v_rms_kv": 0.0,
                "duration_us": 0.0,
            }
        v = self.voltage_kv
        duration_us = (self.n_samples / float(self.sample_rate_hz)) * 1e6 if self.sample_rate_hz > 0 else 0.0
        return {
            "v_min_kv": float(np.min(v)),
            "v_max_kv": float(np.max(v)),
            "v_peak_abs_kv": float(np.max(np.abs(v))),
            "v_rms_kv": float(np.sqrt(np.mean(v * v))),
            "duration_us": float(duration_us),
        }


@dataclass
class ExportPaths:
    csv_path: Path
    json_path: Path
    plot_path: Optional[Path] = None


def reassemble_burst(frames: List[DaqFrame], vref: float = DEFAULT_VREF) -> BurstShot:
    """Sort and concatenate BURST frames into a single calibrated BurstShot."""
    if not frames:
        raise ValueError("Cannot reassemble empty frame list")

    ordered = sorted(frames, key=lambda f: f.header.seq)
    first = ordered[0].header
    last = ordered[-1].header

    samples = np.concatenate([f.samples for f in ordered]).astype(np.uint16, copy=False)
    voltage_kv = adc_to_kv(samples, first.range_code, vref=vref)

    fs = float(first.sample_rate_hz) if first.sample_rate_hz > 0 else 1.0
    idx = np.arange(samples.size, dtype=np.float64)
    time_s = (idx - float(first.trig_idx)) / fs

    combined_flags = Flags.NONE
    for f in ordered:
        combined_flags |= f.header.flags

    ts_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    return BurstShot(
        samples=samples,
        voltage_kv=voltage_kv,
        time_s=time_s,
        sample_rate_hz=first.sample_rate_hz,
        range_code=first.range_code,
        trig_idx=first.trig_idx,
        vbat_mv=last.vbat_mv,
        flags=combined_flags,
        first_seq=first.seq,
        last_seq=last.seq,
        frame_count=len(ordered),
        timestamp_utc=ts_utc,
        vref=vref,
    )


def export_shot(
    shot: BurstShot,
    output_dir: Path,
    *,
    prefix: str = "shot",
    save_plot: bool = False,
) -> ExportPaths:
    """Write emla-rs compatible CSV + JSON metadata (and optional PNG plot) for a shot."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    stem = f"{prefix}_{ts_slug}_seq{shot.first_seq}"
    csv_path = out / f"{stem}.csv"
    json_path = out / f"{stem}.json"

    time_us = shot.time_s * 1e6
    voltage_v = shot.voltage_kv * 1000.0

    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["sample_idx", "time_us", "adc_raw", "voltage_kv", "voltage_v"])
        for i in range(shot.n_samples):
            writer.writerow([
                i,
                f"{time_us[i]:.4f}",
                int(shot.samples[i]),
                f"{shot.voltage_kv[i]:.6f}",
                f"{voltage_v[i]:.3f}",
            ])

    stats = shot.summary_stats()
    trig_time_us = (shot.trig_idx / float(shot.sample_rate_hz)) * 1e6 if shot.sample_rate_hz > 0 else 0.0

    metadata: Dict[str, Any] = {
        "schema_version": 1,
        "instrument": "hv-probe-15kv",
        "mode": "BURST",
        "timestamp_utc": shot.timestamp_utc,
        "range_code": int(shot.range_code),
        "range_name": RANGE_NAMES.get(shot.range_code, str(shot.range_code)),
        "sample_rate_hz": shot.sample_rate_hz,
        "n_samples": shot.n_samples,
        "trig_idx": shot.trig_idx,
        "trig_time_us": trig_time_us,
        "vref_v": shot.vref,
        "vbat_mv": shot.vbat_mv,
        "vbat_v": shot.vbat_mv / 1000.0,
        "flags": {
            "raw": int(shot.flags),
            "triggered": bool(shot.flags & Flags.TRIG),
            "clamped": bool(shot.flags & Flags.CLAMP),
            "low_bat": bool(shot.flags & Flags.LOW_BAT),
        },
        "sequence": {
            "first_seq": shot.first_seq,
            "last_seq": shot.last_seq,
            "frame_count": shot.frame_count,
        },
        "stats": stats,
        "csv_file": csv_path.name,
    }

    plot_path: Optional[Path] = None
    if save_plot:
        plot_path = out / f"{stem}.png"
        save_shot_plot(shot, plot_path)
        metadata["plot_file"] = plot_path.name

    with json_path.open("w", encoding="utf-8") as fh:
        json.dump(metadata, fh, indent=2)

    return ExportPaths(csv_path=csv_path, json_path=json_path, plot_path=plot_path)


def save_shot_plot(shot: BurstShot, plot_path: Path) -> Path:
    """Render a clean, high-DPI waveform plot of a BurstShot using matplotlib Agg backend."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    stats = shot.summary_stats()
    time_us = shot.time_s * 1e6

    fig, ax = plt.subplots(figsize=(10, 4.8), dpi=150)
    ax.plot(time_us, shot.voltage_kv, color="#0f62fe", linewidth=1.2, label="Probe Voltage (kV)")
    ax.axvline(0.0, color="#da1e28", linestyle="--", linewidth=1.0, alpha=0.85, label="Trigger (t = 0)")
    ax.axhline(0.0, color="#6f6f6f", linestyle=":", linewidth=0.8)

    range_label = RANGE_NAMES.get(shot.range_code, str(shot.range_code))
    ax.set_title(
        f"HV-Probe-15kV Burst Capture | {range_label} | {shot.sample_rate_hz / 1e6:.2f} MSPS | "
        f"Peak: {stats['v_max_kv']:+.3f} / {stats['v_min_kv']:+.3f} kV"
    )
    ax.set_xlabel("Time relative to trigger (µs)")
    ax.set_ylabel("Voltage (kV)")
    ax.grid(True, which="both", linestyle="--", alpha=0.35)
    ax.legend(loc="upper right")
    fig.tight_layout()
    fig.savefig(plot_path, dpi=150)
    plt.close(fig)
    return plot_path


class ControlClient:
    """TCP JSON control client for ESP32-S3 port 5050."""

    def __init__(self, host: str = "127.0.0.1", port: int = CTRL_TCP_PORT, timeout: float = 3.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout

    def send_command(self, cmd: str, **params: Any) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"cmd": cmd}
        payload.update(params)
        wire = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")

        with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
            sock.settimeout(self.timeout)
            sock.sendall(wire)
            chunks: List[bytes] = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
                if b"\n" in data:
                    break

        raw = b"".join(chunks).decode("utf-8").strip()
        if not raw:
            raise RuntimeError("Empty response from control server")
        line = raw.splitlines()[0]
        return json.loads(line)

    def arm(self) -> Dict[str, Any]:
        return self.send_command("arm")

    def disarm(self) -> Dict[str, Any]:
        return self.send_command("disarm")

    def set_mode(self, mode: str) -> Dict[str, Any]:
        return self.send_command("set_mode", mode=mode)

    def set_rate(self, rate_hz: int) -> Dict[str, Any]:
        return self.send_command("set_rate", rate_hz=int(rate_hz))

    def set_trig_mv(self, trig_mv: int) -> Dict[str, Any]:
        return self.send_command("set_trig_mv", trig_mv=int(trig_mv))

    def status(self) -> Dict[str, Any]:
        return self.send_command("status")


class DaqReceiver:
    """Multi-threaded UDP stream + TCP burst receiver with automatic shot export."""

    def __init__(
        self,
        *,
        bind_host: str = "0.0.0.0",
        udp_port: int = STREAM_UDP_PORT,
        tcp_port: int = BURST_TCP_PORT,
        output_dir: Optional[Path] = None,
        vref: float = DEFAULT_VREF,
        save_plot: bool = False,
        stream_history_frames: int = 2000,
        on_stream_frame: Optional[Callable[[DaqFrame, np.ndarray], None]] = None,
        on_burst_shot: Optional[Callable[[BurstShot, Optional[ExportPaths]], None]] = None,
    ) -> None:
        self.bind_host = bind_host
        self.udp_port = udp_port
        self.tcp_port = tcp_port
        self.output_dir = Path(output_dir) if output_dir is not None else None
        self.vref = vref
        self.save_plot = save_plot
        self.on_stream_frame = on_stream_frame
        self.on_burst_shot = on_burst_shot

        self._lock = threading.Lock()
        self._stop_event = threading.Event()

        self._udp_sock: Optional[socket.socket] = None
        self._tcp_sock: Optional[socket.socket] = None
        self._udp_thread: Optional[threading.Thread] = None
        self._tcp_thread: Optional[threading.Thread] = None
        self._client_threads: List[threading.Thread] = []

        self.stats = ReceiverStats()
        self._last_stream_seq: Optional[int] = None
        self.stream_frames: Deque[DaqFrame] = deque(maxlen=stream_history_frames)
        self.burst_shots: List[Tuple[BurstShot, Optional[ExportPaths]]] = []

    @property
    def bound_udp_port(self) -> int:
        if self._udp_sock is None:
            return self.udp_port
        return int(self._udp_sock.getsockname()[1])

    @property
    def bound_tcp_port(self) -> int:
        if self._tcp_sock is None:
            return self.tcp_port
        return int(self._tcp_sock.getsockname()[1])

    def start(self) -> None:
        """Bind UDP + TCP sockets and launch receiver threads."""
        self._stop_event.clear()

        udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2 * 1024 * 1024)
        except OSError:
            pass
        udp_sock.bind((self.bind_host, self.udp_port))
        udp_sock.settimeout(0.2)
        self._udp_sock = udp_sock

        tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        tcp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        tcp_sock.bind((self.bind_host, self.tcp_port))
        tcp_sock.listen(8)
        tcp_sock.settimeout(0.2)
        self._tcp_sock = tcp_sock

        self._udp_thread = threading.Thread(target=self._udp_loop, name="daq-udp-rx", daemon=True)
        self._tcp_thread = threading.Thread(target=self._tcp_accept_loop, name="daq-tcp-accept", daemon=True)
        self._udp_thread.start()
        self._tcp_thread.start()

        logger.info(
            "DaqReceiver started (UDP=%s:%d, TCP=%s:%d)",
            self.bind_host,
            self.bound_udp_port,
            self.bind_host,
            self.bound_tcp_port,
        )

    def stop(self, join_timeout: float = 3.0) -> None:
        """Signal all threads to stop and close sockets cleanly."""
        self._stop_event.set()
        if self._udp_thread is not None:
            self._udp_thread.join(timeout=join_timeout)
        if self._tcp_thread is not None:
            self._tcp_thread.join(timeout=join_timeout)
        for t in list(self._client_threads):
            t.join(timeout=join_timeout)
        self._client_threads.clear()

        if self._udp_sock is not None:
            try:
                self._udp_sock.close()
            except OSError:
                pass
            self._udp_sock = None
        if self._tcp_sock is not None:
            try:
                self._tcp_sock.close()
            except OSError:
                pass
            self._tcp_sock = None

    def __enter__(self) -> "DaqReceiver":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.stop()

    def _udp_loop(self) -> None:
        assert self._udp_sock is not None
        while not self._stop_event.is_set():
            try:
                data, _addr = self._udp_sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break

            try:
                frame = unpack_frame(data)
            except ProtocolError as exc:
                with self._lock:
                    self.stats.stream_crc_errors += 1
                logger.warning("UDP frame rejected: %s", exc)
                continue

            kv = frame.to_kv(vref=self.vref)
            with self._lock:
                if self._last_stream_seq is not None:
                    expected = (self._last_stream_seq + 1) & 0xFFFFFFFF
                    if frame.header.seq != expected and frame.header.seq > self._last_stream_seq:
                        self.stats.stream_seq_drops += frame.header.seq - expected
                self._last_stream_seq = frame.header.seq
                self.stats.stream_frames_ok += 1
                self.stats.stream_samples_total += frame.header.n_samples
                self.stats.last_vbat_mv = frame.header.vbat_mv
                self.stats.last_flags = int(frame.header.flags)
                self.stats.last_range_code = int(frame.header.range_code)
                self.stream_frames.append(frame)

            if self.on_stream_frame is not None:
                try:
                    self.on_stream_frame(frame, kv)
                except Exception:
                    logger.exception("on_stream_frame callback raised")

    def _tcp_accept_loop(self) -> None:
        assert self._tcp_sock is not None
        while not self._stop_event.is_set():
            try:
                conn, addr = self._tcp_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            t = threading.Thread(
                target=self._handle_burst_connection,
                args=(conn, addr),
                name=f"daq-tcp-burst-{addr[1]}",
                daemon=True,
            )
            self._client_threads.append(t)
            t.start()

    def _handle_burst_connection(self, conn: socket.socket, addr: Tuple[str, int]) -> None:
        decoder = FrameStreamDecoder()
        frames: List[DaqFrame] = []
        conn.settimeout(2.0)

        try:
            with conn:
                while not self._stop_event.is_set():
                    try:
                        chunk = conn.recv(65536)
                    except socket.timeout:
                        if frames:
                            # Peer paused after sending frames; wait briefly or finish
                            continue
                        continue
                    except OSError:
                        break
                    if not chunk:
                        break
                    decoded = decoder.feed(chunk)
                    if decoded:
                        frames.extend(decoded)
        finally:
            if decoder.crc_errors:
                with self._lock:
                    self.stats.burst_crc_errors += decoder.crc_errors

        if not frames:
            logger.warning("TCP burst connection from %s closed with 0 valid frames", addr)
            return

        shot = reassemble_burst(frames, vref=self.vref)
        export_paths: Optional[ExportPaths] = None
        if self.output_dir is not None:
            export_paths = export_shot(shot, self.output_dir, save_plot=self.save_plot)

        with self._lock:
            self.stats.burst_shots_ok += 1
            self.stats.burst_frames_ok += len(frames)
            self.stats.last_vbat_mv = shot.vbat_mv
            self.stats.last_flags = int(shot.flags)
            self.stats.last_range_code = int(shot.range_code)
            self.burst_shots.append((shot, export_paths))

        if self.on_burst_shot is not None:
            try:
                self.on_burst_shot(shot, export_paths)
            except Exception:
                logger.exception("on_burst_shot callback raised")

    def get_stream_waveform_kv(self) -> Tuple[np.ndarray, np.ndarray]:
        """Concatenate buffered STREAM frames into (time_s, voltage_kv)."""
        with self._lock:
            frames = list(self.stream_frames)
        if not frames:
            return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)

        kv_parts = [f.to_kv(vref=self.vref) for f in frames]
        kv = np.concatenate(kv_parts)
        fs = float(frames[0].header.sample_rate_hz) if frames[0].header.sample_rate_hz > 0 else 1.0
        t = np.arange(kv.size, dtype=np.float64) / fs
        return t, kv


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="HV-Probe-15kV PC WiFi DAQ Receiver")
    parser.add_argument("--host", default="0.0.0.0", help="Local bind address (default: 0.0.0.0)")
    parser.add_argument("--udp-port", type=int, default=STREAM_UDP_PORT, help="UDP stream port (default: 5051)")
    parser.add_argument("--tcp-port", type=int, default=BURST_TCP_PORT, help="TCP burst port (default: 5052)")
    parser.add_argument("--out-dir", type=Path, default=Path("shots"), help="Directory for exported CSV/JSON shots")
    parser.add_argument("--plot", action="store_true", help="Also export PNG waveform plot for each burst shot")
    parser.add_argument("--vref", type=float, default=DEFAULT_VREF, help="ADC reference voltage (default: 3.3 V)")
    parser.add_argument("--duration", type=float, default=0.0, help="Run for N seconds then exit (0 = until Ctrl-C)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    def _on_burst(shot: BurstShot, paths: Optional[ExportPaths]) -> None:
        st = shot.summary_stats()
        logger.info(
            "Burst shot captured: %d samples @ %.2f MSPS | peak=%+.3f/%+.3f kV | saved=%s",
            shot.n_samples,
            shot.sample_rate_hz / 1e6,
            st["v_max_kv"],
            st["v_min_kv"],
            paths.csv_path if paths else "none",
        )

    with DaqReceiver(
        bind_host=args.host,
        udp_port=args.udp_port,
        tcp_port=args.tcp_port,
        output_dir=args.out_dir,
        vref=args.vref,
        save_plot=args.plot,
        on_burst_shot=_on_burst,
    ) as rx:
        try:
            start = time.monotonic()
            while True:
                time.sleep(0.2)
                if args.duration > 0 and (time.monotonic() - start) >= args.duration:
                    break
        except KeyboardInterrupt:
            pass
        logger.info("Final stats: %s", rx.stats)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
