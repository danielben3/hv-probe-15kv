# Wireless 15 kV HV Probe DAQ — System Architecture & Wire Protocol Specification

<div dir="rtl" style="direction: rtl; text-align: right;">

## תקציר מנהלים (עברית)

מסמך זה מגדיר את הארכיטקטורה ההנדסית המלאה של מערכת הדגימה האלחוטית המבודדת גלוונית עבור הגשוש למתח גבוה `hv-probe-15kv` (יחס קבוע `1:1000`, התנגדות כניסה `120 MΩ || 2.75 pF`, רוחב פס `>= 100 MHz`). המערכת מופעלת מסוללת `2S LiFePO4` ללא חיבור קווי למחשב או לרשת החשמל בזמן ניסוי מתח גבוה, ובכך מבטיחה בידוד גלווני מלא ובטיחות מפעיל וציוד.

שרשרת המדידה כוללת:
- **ממשק אנלוגי (AFE) ובורר תחומים תלת-מצבי**: מצב `1:1000` (מעבר BNC ישיר לאוסצילוסקופ), מצב `1:5000` חד-קוטבי (`0..+15 kV` למיפוי `0..+3.00 V`), ומצב `1:10000` דו-קוטבי (`-15..+15 kV` למיפוי `+0.15..+3.15 V`, נקודת אפס ב-`+1.65 V`), עם מסנן אנטי-אליאסינג `1.5 MHz` והגנת קליפינג `BAT54S + TVS` שנבדקה בסימולציית `ngspice` בעומס יתר של `±22.5 kV` (Hipot) ושומרת את רגל ה-ADC של ה-STM32G474 בתחום בטוח (`+0.004 V .. +3.289 V`, עמוק בתוך הגבול `-0.3 V .. +3.6 V`).
- **ליבת דגימה `STM32G474`**: ממיר ADC 12-bit עד `4 MSPS` עם DMA בשני מצבי עבודה — הזרמה רציפה (`STREAM`, `10–100 kSPS`) ולכידת פרץ מהיר (`BURST`, `4 MSPS`, חוצץ טבעתי של `48,000` דגימות / `96 KB` עם pre-trigger וטריגר חומרה `COMP1`).
- **גשר אלחוטי `ESP32-S3`**: קישור `SPI` במהירות `20–40 MHz` מה-STM32, והעברת מסגרות בינאריות מוגנות `IEEE CRC32` על גבי WiFi (`UDP 5051` ל-STREAM, `TCP 5052` ל-BURST, `TCP 5050` לבקרת JSON).

</div>

---

## 1. System Overview & Signal Chain

The Wireless HV Probe DAQ turns the passive `hv-probe-15kv` (`1:1000`, `120 MΩ || 2.75 pF`, `>= 100 MHz`) into a fully floating, galvanically isolated, battery-powered telemetry instrument suitable for pulsed-power, railgun/EMLA capacitor-bank charging, and high-voltage transient capture.

```mermaid
flowchart LR
    HV["HV Node<br/>±15 kV (22.5 kV Hipot)"] --> PROBE["hv-probe-15kv<br/>1:1000 (120 MΩ || 2.75 pF)<br/>1.2 m 50 Ω Coax"]
    PROBE --> SW["3-Way Range Switch<br/>(2-bit GPIO to STM32)"]
    SW -- "0: 1:1000" --> BNC["BNC Pass-Through<br/>External Scope (1 MΩ || 15 pF)"]
    SW -- "1: 1:5000 Uni<br/>2: 1:10000 Bip" --> AFE["AFE (1 MΩ || 15 pF)<br/>Compensated Div + OPA350<br/>1.5 MHz AAF + BAT54S/TVS"]
    AFE --> STM["STM32G474<br/>12-bit 4 MSPS ADC + DMA<br/>COMP1/DAC1 Trigger"]
    STM -- "SPI 20–40 MHz<br/>CS + DATA_READY" --> ESP["ESP32-S3<br/>Dual-Core FreeRTOS<br/>WiFi STA/AP Bridge"]
    ESP -- "UDP 5051 (STREAM)<br/>TCP 5052 (BURST)<br/>TCP 5050 (JSON Ctrl)" --> PC["PC Receiver<br/>Real-time Decode &<br/>CSV/JSON Export"]
```

### Key Subsystems & Repository Layout

| Subsystem | Path | Responsibility |
|---|---|---|
| Architecture & Spec | `docs/daq_architecture.md` | System architecture, AFE design, wire protocol, power/EMI isolation |
| AFE SPICE Verification | `daq/afe_sim/` | Real `ngspice` cascade simulation of `hv-probe-15kv` + AFE + 22.5 kV fault clamping |
| STM32G474 Firmware | `daq/stm32_fw/` | 12-bit 4 MSPS ADC+DMA, COMP1 trigger, ring buffer, SPI master, wire framing |
| ESP32-S3 WiFi Bridge | `daq/esp32_fw/` | SPI slave DMA RX, CRC32 validation, UDP/TCP telemetry TX, TCP JSON control |
| PC Receiver & Tools | `daq/pc_receiver/` | UDP/TCP receiver, CRC32 check, `adc_to_kv()` scaling, simulator, CSV/JSON export |

---

## 2. Analog Front-End (AFE) & 3-Way Range Switch

To preserve the `>= 100 MHz` compensation of `hv-probe-15kv` (`R1 = 120 MΩ`, `C1 = 2.75 pF`, `R2_phys = 136.52 kΩ`, calibrated `C2 = 2335.16 pF`, `1.2 m` 50 Ω coax), every active AFE range presents an exact **`1.000 MΩ || 15.0 pF`** input impedance to ground at the probe BNC connector (`so`), identical to a standard oscilloscope input.

### 2.1 Range Switch Encoding

| `range_code` | Switch Position | GPIO `[SW1:SW0]` | Attenuation | HV Input Range | ADC Pin Voltage (`VREF+ = 3.300 V`) |
|---:|---|---|---|---|---|
| `0` | `1000` | `00` | `1:1000` | ±15 kV | BNC pass-through to external scope (`1 MΩ || 15 pF`) |
| `1` | `5000_UNI` | `01` | `1:5000` | `0 .. +15 kV` | `0.000 V .. +3.000 V` (10% headroom to 3.3 V) |
| `2` | `10000_BIP` | `10` | `1:10000` | `-15 .. +15 kV` | `+0.150 V .. +3.150 V` (`0 kV -> +1.650 V`) |

### 2.2 Range 1:5000 Unipolar Topology (`range_code = 1`)
- **Compensated 1:5 Input Divider**: `Ra = 800 kΩ || Ca = 18.75 pF`, `Rb = 200 kΩ || Cb_total = 75.0 pF` (discrete `66.8 pF` C0G + OPA350 `5 pF` + reverse-biased BAT54S `~3.2 pF`).
  - DC impedance: `Ra + Rb = 1.000 MΩ`; AC capacitance: `Ca * Cb_total / (Ca + Cb_total) = 15.0 pF`; time-constant match `Ra * Ca = Rb * Cb_total = 15.0 µs`.
- **Pre-Buffer Clamp**: `BAT54S` dual Schottky to `0 V` and `+3.3 V` + `Riso = 100 Ω`.
- **Buffer**: TI `OPA350` (38 MHz GBW, rail-to-rail I/O, single-supply `0 .. +3.3 V`) configured as unity-gain voltage follower.
- **Anti-Aliasing Filter (AAF)**: 1st-order RC low-pass (`Raaf = 100 Ω`, `Caaf = 1.06 nF` C0G + clamp/ADC capacitance) setting `f(-3 dB) ≈ 1.47 MHz` (below the `2.0 MHz` Nyquist limit at `4 MSPS`).
- **ADC Pin Protection**: `BAT54S` Schottky clamp to `3.3 V / GND` + `3.3 V` low-capacitance TVS (`SMF3.3A` / `TVS3V3`) directly at the STM32G474 ADC pin.

### 2.3 Range 1:10000 Bipolar Topology (`range_code = 2`)
A naive passive bias divider tied to `+1.833 V` would inject `1.83 µA` back into the probe's `136.5 kΩ` low arm, causing a `+250 mV` (`+250 V` HV-referred) zero offset. To guarantee **zero DC bias current into the probe**:
- **Compensated 1:10 Input Divider to GND**: `Ra = 900 kΩ || Ca = 16.67 pF`, `Rb = 100 kΩ || Cb_total = 150.0 pF` (discrete `141.5 pF` C0G + OPA350 `5 pF` + BAT54S `~3.5 pF`).
  - Presents exact `1.000 MΩ || 15.0 pF` strictly to `AGND`; output is `±1.500 V` for `±15 kV`.
- **Stage 1 Buffer (`U1`)**: `OPA350` unity-gain follower powered from a low-noise `±2.5 V` split rail (TI `LM27762` inverting charge pump + dual LDO), clamped at input by `BAT54S` to `±2.5 V`.
- **Stage 2 Level Shifter (`U2`)**: `OPA350` on single-supply `0 .. +3.3 V`:
  - Equal `2.0 kΩ` summing resistors combine `U1` output (`±1.500 V`) and buffered `VREF/2 = +1.650 V` into `U2 +IN`, keeping `V_+` strictly positive (`+0.075 V .. +1.575 V`).
  - Non-inverting gain `+2` (`Rf = 2.0 kΩ`, `Rg = 2.0 kΩ`) yields `V_out = V_div + 1.650 V` (`+3.150 V` at `+15 kV`, `+1.650 V` at `0 kV`, `+0.150 V` at `-15 kV`).
  - Because `U2` runs on `0 .. +3.3 V`, its output inherently rail-limits before the STM32 ADC even during `±22.5 kV` faults.
- **AAF & ADC Protection**: Identical `1.5 MHz` RC AAF (`100 Ω`, `1.06 nF`) + `BAT54S` + `3.3 V` TVS at the STM32G474 ADC pin.

---

## 3. Acquisition & Wireless Transport Architecture

### 3.1 STM32G474 Acquisition Core
- **ADC**: 12-bit SAR `ADC1` (`0..4095`, `VREF+ = 3.300 V`), clocked via `TIM2` trigger:
  - **`STREAM` Mode (`mode = 0`)**: `10–100 kSPS` continuous DMA ping-pong double buffer (`2 × 512` samples = `2 × 1024 B`). Each half-transfer interrupt frames 512 samples and asserts `DATA_READY`.
  - **`BURST` Mode (`mode = 1`)**: `4 MSPS` into a `48,000`-sample (`96 KB`) circular DMA buffer (`12 ms` capture window at `4 MSPS`). Triggered by internal `COMP1` (comparing ADC input against `DAC1` programmable threshold `set_trig_mv`) or external optical trigger input. Configurable pre-trigger sample count; upon post-trigger completion, the linearized burst is sent over SPI in framed chunks.
- **Telemetry**: Periodic battery divider ADC channel reports `vbat_mv` in every frame header and sets `flags.low_bat` when `vbat_mv < 6000 mV` (`2S LiFePO4` discharge knee).

### 3.2 Inter-MCU SPI Link (STM32G474 ↔ ESP32-S3)
- **Bus**: Full-duplex SPI, `20–40 MHz` SCLK (`CPOL=0, CPHA=0`), DMA-backed on both ends.
- **Roles**: STM32G474 = SPI Master; ESP32-S3 = SPI Slave DMA RX (`Core 1`).
- **Handshake**: STM32 asserts `DATA_READY` GPIO when a complete framed packet is ready; ESP32-S3 validates `magic` and `crc32` before enqueueing to the FreeRTOS network TX queue (`Core 0`).
- **Control Path**: JSON control commands received on TCP `5050` are parsed on ESP32-S3 and forwarded to STM32G474 over the control SPI/UART link.

### 3.3 Network Ports & JSON Control Protocol

| Port | Protocol | Direction | Purpose |
|---:|---|---|---|
| `5051` | UDP | ESP32-S3 → PC | Low-latency live `STREAM` frames (`mode = 0`, 512 samples/frame) |
| `5052` | TCP | ESP32-S3 → PC | Reliable `BURST` capture upload (`mode = 1`, 48,000 samples reassembled) |
| `5050` | TCP | PC ↔ ESP32-S3 | Line-delimited JSON control channel |

Supported TCP `5050` JSON commands:
- `{"cmd": "arm"}` / `{"cmd": "disarm"}` — arm or disarm hardware burst trigger
- `{"cmd": "set_mode", "mode": 0}` — `0` = `STREAM`, `1` = `BURST`
- `{"cmd": "set_rate", "rate_hz": 50000}` — configure `TIM2` ADC sample rate
- `{"cmd": "set_trig_mv", "trig_mv": 1800}` — set `COMP1`/`DAC1` hardware trigger threshold in mV
- `{"cmd": "status"}` — query current mode, armed state, range code, sample rate, and `vbat_mv`

---

## 4. Exact Binary Wire Protocol Specification

All multi-byte fields are **little-endian** (`<`). Every frame on SPI, UDP `5051`, and TCP `5052` uses the exact same wire format:

```
+---------------------------+------------------------------+--------------------+
| 24-Byte Packed Header     | u16 samples[n_samples]       | u32 crc32          |
| (offset 0..23)            | (offset 24 .. 24+2N-1)       | (offset 24+2N..+3) |
+---------------------------+------------------------------+--------------------+
|<---------------- CRC32 coverage (24 + 2 * n_samples bytes) ------------------>|
```

### 4.1 24-Byte Header Layout (`struct "<HBBBBHIIIHH"`)

| Offset | Size | Field | C Type | Python `struct` | Value / Encoding |
|---:|---:|---|---|---|---|
| `0` | 2 | `magic` | `uint16_t` | `H` | `0xAA55` (wire bytes `55 AA`) |
| `2` | 1 | `version` | `uint8_t` | `B` | `1` (protocol version) |
| `3` | 1 | `mode` | `uint8_t` | `B` | `0 = STREAM`, `1 = BURST` |
| `4` | 1 | `range_code` | `uint8_t` | `B` | `0 = 1000`, `1 = 5000_UNI`, `2 = 10000_BIP` |
| `5` | 1 | `flags` | `uint8_t` | `B` | Bitmask: `b0 (0x01) = trig`, `b1 (0x02) = clamp`, `b2 (0x04) = low_bat` |
| `6` | 2 | `vbat_mv` | `uint16_t` | `H` | Battery pack voltage in millivolts (e.g., `6600` = `6.60 V`) |
| `8` | 4 | `seq` | `uint32_t` | `I` | Monotonic frame sequence counter |
| `12` | 4 | `sample_rate_hz` | `uint32_t` | `I` | ADC sampling rate in Hz (e.g., `50000` or `4000000`) |
| `16` | 4 | `trig_idx` | `uint32_t` | `I` | Trigger sample index within burst/frame (`0xFFFFFFFF` if untriggered) |
| `20` | 2 | `n_samples` | `uint16_t` | `H` | Number of `uint16_t` ADC samples following header |
| `22` | 2 | `reserved` | `uint16_t` | `H` | `0` (reserved for future use, must be zero) |

**Header total size**: `2 + 1 + 1 + 1 + 1 + 2 + 4 + 4 + 4 + 2 + 2 = 24` bytes (strictly packed, zero padding).

### 4.2 IEEE 802.3 CRC32 Trailer
- **Algorithm**: Standard IEEE 802.3 CRC-32 (reflected polynomial `0xEDB88320`, initial value `0xFFFFFFFF`, final XOR `0xFFFFFFFF`).
- **Equivalence**: Matches Python `zlib.crc32(frame_bytes[:-4]) & 0xFFFFFFFF`.
- **Coverage**: Computed over the 24-byte header + `2 * n_samples` payload bytes (`24 + 2 * n_samples` bytes total), appended as a 4-byte little-endian `uint32_t`.
- **Standard Test Vector**: `CRC32(b"123456789") == 0xCBF43926`.

### 4.3 ADC Counts to High-Voltage (kV) Conversion (`VREF+ = 3.300 V`, 12-bit)
Let `v_adc = (counts / 4095.0) * vref`:
- `range_code == 0` (`1:1000`): `V_kv = v_adc * 1.0` (nominal BNC pass-through scaling)
- `range_code == 1` (`1:5000_UNI`): `V_kv = v_adc * 5.0` (`3.000 V -> +15.000 kV`)
- `range_code == 2` (`1:10000_BIP`): `V_kv = (v_adc - vref / 2.0) * 10.0` (`3.150 V -> +15.000 kV`, `1.650 V -> 0.000 kV`, `0.150 V -> -15.000 kV`)

---

## 5. Power Architecture, Galvanic Isolation & EMI Hardening

```mermaid
flowchart TD
    BAT["2S LiFePO4 Battery Pack<br/>6.4 V nom (5.0–7.3 V)<br/>Floating — Zero Mains/USB"] --> FUSE["Polyfuse + Reverse Pol.<br/>+ Ferrite Isolation"]
    FUSE --> BUCK["3.3 V High-Eff. Buck<br/>(ESP32-S3 Digital/RF Domain)"]
    FUSE --> LDO_A["Low-Noise 3.3 V LDO<br/>(AFE, STM32 VDDA, VREF+)"]
    LDO_A --> CP["LM27762 Low-Noise<br/>±2.5 V Split Rail (U1 Buffer)"]
    BUCK --> DGND["DGND Plane<br/>(ESP32-S3 + WiFi)"]
    LDO_A --> AGND["AGND Plane<br/>(Shielded Analog Box)"]
    DGND --- STAR["Single-Point Star Ground<br/>(under STM32G474)"]
    AGND --- STAR
```

- **True Galvanic Isolation**: Powered exclusively by an internal `2S LiFePO4` battery (`6.4 V` nominal, flat discharge curve, thermally stable chemistry). USB/charging port is physically disconnected (and mechanically interlocked/covered) during HV operation — eliminating ground loops and protecting operators and host PCs up to the probe's `22.5 kV` Hipot rating.
- **Rail Separation**:
  - **Analog Domain (`3.3V_ANA` & `VREF+`)**: Dedicated ultra-low-noise LDO (`< 10 µVrms`, high PSRR) feeding the OPA350 buffers, `STM32G474 VDDA/VREF+`, and `LM27762` `±2.5 V` split rail for the bipolar front-end buffer `U1`.
  - **Digital/RF Domain (`3.3V_DIG`)**: Independent synchronous `3.3 V` Buck converter feeding the `ESP32-S3` so `> 500 mA` WiFi TX current bursts cannot couple into `VREF+` or the high-impedance AFE nodes.
- **EMI & Mechanical Shielding**:
  - **Shielded Analog Box**: Probe compensation network and AFE reside inside a grounded aluminum RF shield can (`AGND`), physically partitioned from the `ESP32-S3` RF section.
  - **External WiFi Antenna**: `2.4 GHz` whip/dipole antenna routed via bulkhead SMA connector outside the shielded enclosure to keep RF fields away from the `1 MΩ` AFE nodes.
  - **Domain Crossings**: Ferrite beads (`600 Ω @ 100 MHz`) + `100 nF` / `10 nF` bypass arrays on power entries; series `33 Ω` damping resistors on SPI lines crossing from STM32 to ESP32-S3; single-point star ground uniting `AGND` and `DGND` directly beneath the `STM32G474`.

---

## 6. Empirical `ngspice` Cascade Verification

The complete cascade (`12-stage hv-probe-15kv` + `1.2 m` 50 Ω coax + AFE + `1.5 MHz` AAF + `BAT54S/TVS` clamps + STM32 ADC load) was simulated in `ngspice-47` (`C:\Spice64\bin\ngspice_con.exe`) via `daq/afe_sim/afe_sim.py`. Full numerical outputs are saved in `daq/afe_sim/out/afe_summary.json`, netlists in `daq/afe_sim/out/*.cir`, and waveforms in `daq/afe_sim/out/afe_sim.png`.

### 6.1 Nominal Performance Summary

| Metric | Range `1:5000` Unipolar | Range `1:10000` Bipolar | Target / Pass Criterion | Status |
|---|---|---|---|---|
| DC at `+15.0 kV` | `2.9998 V` (`-0.007%`) | `3.1497 V` (`-0.27 mV`) | `3.000 V` / `3.150 V` (`±0.5%`) | **PASS** |
| DC at `0.0 kV` | `0.0174 V` (rail floor) | `1.6500 V` (`-0.02 mV`) | `< 20 mV` / `1.650 V` | **PASS** |
| DC at `-15.0 kV` | N/A (unipolar) | `0.1501 V` (`+0.10 mV`) | `0.150 V` (`±5 mV`) | **PASS** |
| Cascade AC `-3 dB` BW | `1.474 MHz` | `1.474 MHz` | `1.2 – 1.8 MHz` (`< 2 MHz` Nyquist) | **PASS** |
| Step Rise Time (10–90%) | `242.4 ns` | `240.8 ns` | Smooth 1st-order AAF response | **PASS** |
| Step Overshoot | `0.057%` | `0.022%` | `< 2.0%` | **PASS** |

### 6.2 `±22.5 kV` Hipot / Overvoltage Surge Fault Verification

Fast `10 ns` rise-time `±22.5 kV` surges (`1.5×` working voltage) were applied to both ranges to verify STM32G474 ADC pin survivability (absolute maximum rating `-0.3 V .. +3.6 V`):

| Fault Case | Surge Peak | Probe BNC Peak | STM32 ADC Pin Min | STM32 ADC Pin Max | Safe (`[-0.3, +3.6] V`) |
|---|---:|---:|---:|---:|---|
| `1:5000` Unipolar (`+22.5 kV`) | `+22.5 kV` | `+22.89 V` | `+0.0174 V` | `+3.2887 V` | **SAFE (PASS)** |
| `1:5000` Unipolar (`-22.5 kV`) | `-22.5 kV` | `-22.88 V` | `+0.0046 V` | `+0.0174 V` | **SAFE (PASS)** |
| `1:10000` Bipolar (`+22.5 kV`) | `+22.5 kV` | `+22.95 V` | `+1.6500 V` | `+3.2829 V` | **SAFE (PASS)** |
| `1:10000` Bipolar (`-22.5 kV`) | `-22.5 kV` | `-22.95 V` | `+0.0043 V` | `+1.6500 V` | **SAFE (PASS)** |

![AFE Cascade ngspice Verification](../daq/afe_sim/out/afe_sim.png)
