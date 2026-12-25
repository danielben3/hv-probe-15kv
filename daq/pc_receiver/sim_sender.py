"""Hardware-free ESP32-S3 WiFi simulator for testing the hv-probe-15kv PC receiver.

Generates realistic synthetic waveforms:
  1. 15 kV capacitor bank charging ramp (UDP STREAM mode on port 5051)
  2. Fast 15 kV damped railgun/pulsed-power discharge (TCP BURST mode on port 5052)
  3. Optional mock TCP JSON control server (port 5050) for end-to-end command testing
"""

from __future__ import annotations

import argparse
import json
import socket
import threading
import time
from typing import Any, Dict, List, Optional

import numpy as np

from protocol import (
    BURST_TCP_PORT,
    CTRL_TCP_PORT,
    DEFAULT_VREF,
    Flags,
    Mode,
    RangeCode,
    STREAM_UDP_PORT,
    kv_to_adc,
    pack_frame,
)


def generate_charging_ramp_kv(
    n_samples: int = 4096,
    sample_rate_hz: int = 50_000,
    target_kv: float = 15.0,
    tau_s: float = 0.015,
    ripple_kv: float = 0.02,
    seed: int = 42,
) -> np.ndarray:
    """Generate a realistic RC exponential 0 -> 15 kV charging ramp with light ripple."""
    rng = np.random.default_rng(seed)
    t = np.arange(n_samples, dtype=np.float64) / float(sample_rate_hz)
    # Scale asymptotically so end of ramp reaches target_kv cleanly
    norm = 1.0 - np.exp(-t[-1] / tau_s) if n_samples > 1 and tau_s > 0 else 1.0
    ramp = target_kv * (1.0 - np.exp(-t / tau_s)) / norm
    ripple = ripple_kv * np.sin(2.0 * np.pi * 2000.0 * t)
    noise = rng.normal(0.0, 0.005, size=n_samples)
    return np.clip(ramp + ripple + noise, 0.0, target_kv * 1.02)


def generate_damped_pulse_kv(
    n_samples: int = 4096,
    sample_rate_hz: int = 4_000_000,
    trig_idx: int = 512,
    peak_kv: float = 15.0,
    bipolar: bool = False,
    f_ring_hz: float = 80_000.0,
    tau_decay_s: float = 120e-6,
    seed: int = 123,
) -> np.ndarray:
    """Generate a realistic fast 15 kV damped discharge pulse with pre-trigger baseline."""
    rng = np.random.default_rng(seed)
    t = (np.arange(n_samples, dtype=np.float64) - float(trig_idx)) / float(sample_rate_hz)
    v = np.zeros(n_samples, dtype=np.float64)

    post = t >= 0.0
    tp = t[post]
    if bipolar:
        # Underdamped RLC ringing normalized so first positive peak hits +peak_kv
        raw = np.exp(-tp / tau_decay_s) * np.sin(2.0 * np.pi * f_ring_hz * tp)
        max_val = float(np.max(raw)) if raw.size else 1.0
        v[post] = peak_kv * (raw / max_val)
    else:
        # Unipolar double-exponential HV impulse (fast rise ~2 us, damped decay)
        tau_rise = 2.0e-6
        raw = np.exp(-tp / tau_decay_s) - np.exp(-tp / tau_rise)
        max_val = float(np.max(raw)) if raw.size else 1.0
        v[post] = peak_kv * (raw / max_val)

    noise = rng.normal(0.0, 0.008, size=n_samples)
    return v + noise


def send_udp_stream(
    *,
    host: str = "127.0.0.1",
    port: int = STREAM_UDP_PORT,
    n_samples: int = 4096,
    chunk_size: int = 512,
    sample_rate_hz: int = 50_000,
    range_code: RangeCode = RangeCode.RANGE_5000_UNI,
    target_kv: float = 15.0,
    vbat_mv: int = 6600,
    vref: float = DEFAULT_VREF,
    start_seq: int = 1,
    inter_packet_delay_s: float = 0.001,
) -> int:
    """Send synthetic charging ramp over UDP as STREAM frames. Returns frame count sent."""
    kv = generate_charging_ramp_kv(
        n_samples=n_samples,
        sample_rate_hz=sample_rate_hz,
        target_kv=target_kv,
    )
    adc = kv_to_adc(kv, range_code, vref=vref)

    frames_sent = 0
    seq = start_seq
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for offset in range(0, adc.size, chunk_size):
            chunk = adc[offset : offset + chunk_size]
            pkt = pack_frame(
                chunk,
                mode=Mode.STREAM,
                range_code=range_code,
                flags=Flags.NONE,
                vbat_mv=vbat_mv,
                seq=seq,
                sample_rate_hz=sample_rate_hz,
                trig_idx=0,
            )
            sock.sendto(pkt, (host, port))
            seq += 1
            frames_sent += 1
            if inter_packet_delay_s > 0:
                time.sleep(inter_packet_delay_s)
    return frames_sent


def send_tcp_burst(
    *,
    host: str = "127.0.0.1",
    port: int = BURST_TCP_PORT,
    n_samples: int = 4096,
    chunk_size: int = 512,
    sample_rate_hz: int = 4_000_000,
    trig_idx: int = 512,
    range_code: RangeCode = RangeCode.RANGE_5000_UNI,
    peak_kv: float = 15.0,
    bipolar: Optional[bool] = None,
    vbat_mv: int = 6580,
    vref: float = DEFAULT_VREF,
    start_seq: int = 100,
    timeout: float = 5.0,
) -> int:
    """Send synthetic fast 15 kV damped pulse over TCP as BURST frames. Returns frame count sent."""
    use_bipolar = (range_code == RangeCode.RANGE_10000_BIP) if bipolar is None else bipolar
    kv = generate_damped_pulse_kv(
        n_samples=n_samples,
        sample_rate_hz=sample_rate_hz,
        trig_idx=trig_idx,
        peak_kv=peak_kv,
        bipolar=use_bipolar,
    )
    adc = kv_to_adc(kv, range_code, vref=vref)

    frames_sent = 0
    seq = start_seq
    with socket.create_connection((host, port), timeout=timeout) as sock:
        for offset in range(0, adc.size, chunk_size):
            chunk = adc[offset : offset + chunk_size]
            pkt = pack_frame(
                chunk,
                mode=Mode.BURST,
                range_code=range_code,
                flags=Flags.TRIG,
                vbat_mv=vbat_mv,
                seq=seq,
                sample_rate_hz=sample_rate_hz,
                trig_idx=trig_idx,
            )
            sock.sendall(pkt)
            seq += 1
            frames_sent += 1
    return frames_sent


class MockControlServer:
    """Lightweight TCP JSON control server emulating ESP32-S3 port 5050."""

    def __init__(self, host: str = "127.0.0.1", port: int = CTRL_TCP_PORT) -> None:
        self.host = host
        self.port = port
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.state: Dict[str, Any] = {
            "armed": False,
            "mode": "STREAM",
            "rate_hz": 50_000,
            "trig_mv": 500,
            "vbat_mv": 6600,
            "range_code": int(RangeCode.RANGE_5000_UNI),
        }

    @property
    def bound_port(self) -> int:
        if self._sock is None:
            return self.port
        return int(self._sock.getsockname()[1])

    def start(self) -> None:
        self._stop.clear()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.host, self.port))
        sock.listen(4)
        sock.settimeout(0.2)
        self._sock = sock
        self._thread = threading.Thread(target=self._serve, name="mock-ctrl-srv", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def __enter__(self) -> "MockControlServer":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.stop()

    def _serve(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(2.0)
                raw = conn.recv(4096)
                if not raw:
                    continue
                try:
                    req = json.loads(raw.decode("utf-8").splitlines()[0])
                    resp = self._handle(req)
                except Exception as exc:
                    resp = {"ok": False, "error": str(exc)}
                conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))

    def _handle(self, req: Dict[str, Any]) -> Dict[str, Any]:
        cmd = req.get("cmd")
        if cmd == "arm":
            self.state["armed"] = True
        elif cmd == "disarm":
            self.state["armed"] = False
        elif cmd == "set_mode":
            mode = str(req.get("mode", "")).upper()
            if mode not in ("STREAM", "BURST"):
                return {"ok": False, "error": f"invalid mode: {mode}"}
            self.state["mode"] = mode
        elif cmd == "set_rate":
            self.state["rate_hz"] = int(req["rate_hz"])
        elif cmd == "set_trig_mv":
            self.state["trig_mv"] = int(req["trig_mv"])
        elif cmd == "status":
            pass
        else:
            return {"ok": False, "error": f"unknown cmd: {cmd}"}
        return {"ok": True, "state": dict(self.state)}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="HV-Probe-15kV Hardware-Free WiFi Simulator")
    parser.add_argument("--host", default="127.0.0.1", help="Receiver IP/host (default: 127.0.0.1)")
    parser.add_argument("--udp-port", type=int, default=STREAM_UDP_PORT, help="UDP stream port (default: 5051)")
    parser.add_argument("--tcp-port", type=int, default=BURST_TCP_PORT, help="TCP burst port (default: 5052)")
    parser.add_argument("--mode", choices=["stream", "burst", "both"], default="both")
    parser.add_argument("--range", type=int, choices=[0, 1, 2], default=1, help="Range code: 0=1000, 1=5000_UNI, 2=10000_BIP")
    parser.add_argument("--samples", type=int, default=4096, help="Total samples to transmit")
    args = parser.parse_args(argv)

    rc = RangeCode(args.range)
    if args.mode in ("stream", "both"):
        n = send_udp_stream(host=args.host, port=args.udp_port, n_samples=args.samples, range_code=rc)
        print(f"Sent {n} UDP STREAM frames ({args.samples} samples) to {args.host}:{args.udp_port}")
    if args.mode in ("burst", "both"):
        n = send_tcp_burst(host=args.host, port=args.tcp_port, n_samples=args.samples, range_code=rc)
        print(f"Sent {n} TCP BURST frames ({args.samples} samples) to {args.host}:{args.tcp_port}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
