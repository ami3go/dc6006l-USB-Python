# HIL report 2026-11-28

**Scope:** runbook steps 1–3, reporting part of step 7, extended
protocol/timing investigation (sections 1–4, **output OFF**: `N` never sent,
every status read checked for `output_on=False`), then step 4 with open
terminals (section 5, the only time the output was ON). No DMM, no load,
front panel not inspected (remote session); voltages are the supply's own
measurements. Steps 5–6 and the unplug test are **not** covered.

**Setup:** DC6006L on `/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0`
(CH340, `/dev/ttyUSB0`), Linux, Python 3.13, pyserial 3.5. Firmware/hardware
revision not recorded. Initial settings 0.00 V / 0.100 A, OVP 61.00 V,
OCP 0.200 A, OPP 360.00 W; restored at the end.

## 1. First run with the previous defaults – FAILED

With 0.1 s between commands and each command written as one burst:

* `set_ovp(5.5)`, `set_voltage(3.3)`, `set_voltage(0.7)` → `VerificationError`
  (old values read back); `set_ocp(0.2)`/`set_current(0.1)` "passed" only
  because they equalled the stored values.
* After 6 commands the device stopped answering status requests;
  `get_status()` in a loop then failed on every second call (15/30).

The driver behaved fail-safe throughout (errors raised, output never ON).

## 2. Root causes

| Probe | Result |
|---|---|
| Delay W→Q, 2 s rest between trials | answered 0/6 at 0 s, 5/6 at 0.05 s, ≥ 5/6 from 0.1 s |
| Answer latency vs gap | gap + latency ≈ 0.265 / 0.49 / 0.72 / 0.94 s → device tick ≈ 0.226 s |
| Report frame interval | 0.228 s (min 0.2279, max 0.2300, n = 20) |
| Driver, status_attempts = 1, 15 reads + 25 setpoints, 2 ms byte delay | 0.1 s: 7/15, 0/25 · 0.2 s: 9/15, 16/25 · 0.3 s: 15/15, 25/25 |
| `Vnnnn` as one burst, 0.3 s apart, n = 60 | 52 exact, 4 corrupted (2.32→2.30, 0.98→0.91, 2.03→2.02, **0.16→1.68**), 4 lost |
| Same, 1 / 2 / 5 ms between bytes, n = 60 each | 60/60 exact each |
| Ack vs following status frame, n = 30 (burst writes) | ack always equalled status; 3 corrupted (2.43→2.40, **0.08→0.80**) |

Conclusions:

1. Bytes of a command sent back-to-back are lost or garbled; a lost digit
   turns the CR into a trailing `0` – the historic "0.7 V → 7 V" bug.
2. The firmware handles one line per ~226 ms tick; commands closer together
   overwrite each other.
3. `V`/`I` are acked with `VVVVA IIIIA`, `B`/`D` with the 27-byte protection
   block, both carrying the applied values. `N`, `F`, `W`: no reply.

## 3. Driver changes

* `inter_byte_delay` (default 2 ms) – bytes of a command are written one at a
  time.
* `min_command_interval` default 0.1 s → 0.3 s.
* Simulator sends the acks; tests cover byte pacing and the acks in the
  frame scanner.

## 4. Re-run with the new defaults – PASSED

`tools/hil/hil_output_off.py`:

| Item | Result |
|---|---|
| 1 Status | OK, 0.91 s |
| 2 `output_off()` | confirmed |
| 3 Field semantics (OVP 5.5, OCP 0.2, V 3.3, I 0.1, V 0.7) | 5/5 exact |
| 3b Boundaries: OVP 0.2/0.7/10/60.99/61, V 0/0.01/0.07/0.7/7/9.99/10/59.99/60, I 0/0.001/0.999/1/5.999/6, OCP 0/0.001/0.2/5.999/6 | 25/25 exact |
| Random V/I setpoints | 250/250 exact, 0 errors (307 s) |
| `get_status()` ×50 | 50/50, 0.913–0.915 s |
| 4 threads × 10 `get_status()` | 0 errors |
| Settings restored | 0.00 V / 0.100 A / 61.00 V / 0.200 A |

## 5. Step 4 – output ON, open terminals – PASSED (no DMM)

OVP 5.5 V, OCP 0.2 A, Iset 0.1 A, Vset 3.3 V, all verified; then:

| Item | Result |
|---|---|
| `output_on()` | confirmed in 1.22 s; that status frame still showed Vout 0.00 V |
| Reports (228 ms apart) | 1.62 V (CC) → 3.18 V → **3.30 V** CV steady for 12 reports, I 0.000 A, err 0 |
| `output_off()` | confirmed in 1.22 s, Vout 0.00 V in the same frame |
| Restore | 0.00 V / 0.100 A / 61.00 V / 0.200 A, output OFF |

Finding: the output **soft-starts over ~0.5 s**. `output_on()` confirms the
output state, not that the voltage has settled; callers that need a settled
voltage must wait or poll `read_report()`.

## 6. Not covered / open

* DMM confirmation of step 4, load and CV/CC (step 5), OVP/OCP trip
  (step 6), USB unplug (step 7), power > 100 W (open question 7).
* Physical meaning of OVP/OCP fields (only command→field mapping observed).
* Front panel comparison, firmware revision.
