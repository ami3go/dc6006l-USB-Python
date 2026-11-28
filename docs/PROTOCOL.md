# DC6006L serial protocol (reverse-engineered)

FNIRSI has not published a protocol specification. Everything below was
obtained by sniffing the serial line with a logic analyser (original author)
and from the behaviour of the original driver. Each item is marked:

* **[observed]** – seen on the wire / relied upon by the original driver that
  was used with real hardware;
* **[assumed]** – inferred, not confirmed by a controlled capture;
* **[unknown]** – open question.

## Link

* USB CDC / virtual COM port, 115200 baud, 8N1 **[observed]**.
* Commands: ASCII, terminated by CR LF (`\r\n`) **[observed]**.
* Device frames: ASCII digit fields, each followed by `A`; **no terminator**
  between frames **[observed]** (the original driver read back-to-back
  27-byte chunks and checked `A` positions).

## Commands

| Command | Meaning | Unit | Range used by driver | Implemented |
|---|---|---|---|---|
| `Vnnnn` | output voltage setpoint | 0.01 V | 0000–6000 | `set_voltage` |
| `Innnn` | output current limit | 1 mA | 0000–6000 | `set_current` |
| `Bnnnn` | over-voltage protection (OVP) | 0.01 V | 0020–6100 | `set_ovp` |
| `Dnnnn` | over-current protection (OCP) | 1 mA | 0000–6000 | `set_ocp` |
| `Ennnn` | over-power protection (OPP) | 0.1 W **[assumed]** | – | no |
| `Hnn` / `Mnn` / `Snn` | timer hours / minutes / seconds | – | – | no |
| `X` / `Y` | enable / disable timer | – | – | no |
| `N` | output ON (absolute, not a toggle) **[observed]** | – | – | `output_on` |
| `F` | output OFF (absolute, not a toggle) **[observed]** | – | – | `output_off` |
| `Q` | start periodic reporting; device first sends a status frame **[observed]** | – | – | `start_reporting`, `get_status` |
| `W` | stop periodic reporting | – | – | `stop_reporting`, `get_status` |

Numeric fields are exactly 4 decimal digits, zero-padded.

Range limits come from the original driver and the nominal 60 V / 6 A rating;
they are **not** confirmed for every hardware/firmware revision **[assumed]**.

## Report frame (27 bytes, periodic while reporting is on)

```
0199A 0700A 0139A 0A 029A 0A 0A 1A      (spaces for readability only)
VVVV  IIII  PPPP  x  TTT  m  e  o
```

| Field | Width | Meaning | Unit |
|---|---|---|---|
| V | 4 | measured output voltage | 0.01 V |
| I | 4 | measured output current | 1 mA |
| P | 4 | output power | 0.01 W (1.99 V × 0.700 A = 1.39 W); see open question 7 |
| x | 1 | **[unknown]**, exposed as `unknown_p1` | – |
| T | 3 | temperature | °C **[assumed]** |
| m | 1 | 0 = CV, 1 = CC | – |
| e | 1 | 0 = OK, 1 = OVP, 2 = OCP, 3 = over-time; other values **[unknown]** | – |
| o | 1 | output 0 = OFF, 1 = ON | – |

Examples **[observed]**:

```
0199A0700A0139A0A029A0A0A1A   output on
0000A0000A0000A0A029A0A0A0A   output off
0000A0000A0000A0A029A0A2A0A   short circuit (OCP)
0058A0098A0005A0A028A1A0A1A   current limit active (CC)
```

## Status frame (66 bytes, sent once after `Q`)

`KB` + the 27-byte report body + 37 bytes:

```
SSSSA CCCCA LLLLA KKKKA WWWWWA tA hhA mmA ssA
```

| Field | Width | Meaning (from original driver) | Unit |
|---|---|---|---|
| S | 4 | voltage setpoint | 0.01 V |
| C | 4 | current setpoint | 1 mA |
| L | 4 | OVP limit | 0.01 V |
| K | 4 | OCP limit | 1 mA |
| W | 5 | OPP limit | 0.01 W |
| t | 1 | timer enabled | 0/1 |
| hh, mm, ss | 2 each | timer | h, min, s |

The layout is **[observed]** (parsed by the original `get_status`). The
mapping command → field (`V`→S, `I`→C, `B`→L, `D`→K) is **[observed, HIL
2026-11-28]**: every write was reflected in exactly that field and in the
command ack. The front panel was not compared, so the *physical* meaning
(e.g. that L really trips OVP) is still **[assumed]** until HIL steps 4–6.

The meaning of the `KB` prefix is **[unknown]**.

## Command replies (acks) **[observed, HIL 2026-11-28]**

The device acknowledges setpoint commands with the values it actually
applied (no terminator, like all frames):

| Command | Reply | Bytes |
|---|---|---|
| `V` / `I` | `VVVVA IIIIA` – voltage and current setpoint | 10 |
| `B` / `D` | `LLLLA KKKKA WWWWWA tA hhA mmA ssA` – the protection block of the status frame | 27 |
| `N` / `F` / `W` | none observed | – |

In every trial the ack matched the following status frame, including the
corrupted cases below. The driver currently ignores acks (they can never be
parsed as a report or status frame) and verifies via a status frame.

## Timing **[observed, HIL 2026-11-28]**

* **Device tick ≈ 226–229 ms.** Reports arrive every 228 ms; command→answer
  latencies are quantised to that tick. The firmware appears to handle one
  received line per tick: a second command arriving before the tick
  replaces (loses) the first. With 0.1 s between commands, up to 100 % of
  setpoints and ~50 % of status requests were lost; with 0.2 s ~35 %;
  with **0.3 s, 0 of 275**.
* **Bytes of one command must not be sent back-to-back.** Written as one
  burst, ~7 % of `Vnnnn` commands were applied with a wrong value and ~7 %
  were lost (n = 60), e.g. `V0016` → 1.68 V, `V0008` → 0.80 V,
  `V0243` → 2.40 V. A lost digit makes the CR read as a trailing `0`
  (`V0070` → `V070` → 7.00 V): this is the **root cause of the historic
  "0.7 V applied as 7 V / 70 V" report**. With ≥ 1 ms between bytes: 0 of
  180 corrupted.
* A status frame arrives one tick or so after `Q` (≈ 0.04–0.3 s).
* After `N` the output soft-starts: ~0.5 s from 0 to 3.30 V (open
  terminals); the first status frame after `N` already reports
  `output_on=1` with 0.00 V. After `F` the next frame showed 0.00 V.

## How the driver uses the protocol

* **Pacing**: ≥ 0.3 s between commands (`min_command_interval`) and 2 ms
  between the bytes of one command (`inter_byte_delay`). Do not lower these
  for real hardware.
* **Status read** (`get_status`): `W`, then drop all received bytes, `Q`,
  wait for a `KB` status frame received after `Q`, then `W` again if
  reporting was off before. Retried up to `status_attempts` times (read-only,
  safe to retry). ≈ 0.9 s with default pacing.
* **Setpoint/protection**: write the command once, then perform a status
  read and compare the corresponding field exactly (same resolution). Never
  resent automatically. On mismatch with output ON, or on failed readback,
  output OFF is sent.
* **Output**: write `N`/`F`, then a status read; resend up to
  `output_attempts` times (absolute commands, idempotent).

## Open questions

1. ~~Replies to commands~~ – answered, see "Command replies".
2. ~~Report frame rate~~ – answered: 228 ms.
3. Meaning of field `x` and of `KB`.
4. ~~Root cause of "0.7 V applied as 7 V / 70 V"~~ – answered: bytes lost
   when a command is sent as one burst, see "Timing". The readback still
   catches any remaining corruption; with the output ON a wrong value is
   live until then (≈ 1.2 s with default pacing).
5. Whether limits differ between hardware/firmware revisions.
6. Whether values written while the output is ON take effect immediately.
7. The report power field has 4 digits at 0.01 W (max 99.99 W) but the
   supply is rated 360 W. Above 99.99 W the device must either change scale
   or wrap; the driver assumes 0.01 W always. Confirm with a load > 100 W.
8. A status frame that arrives after its read already timed out can be taken
   for the answer to the next request; the frames carry no sequence number.
   The driver drains input before each request, which only narrows this
   window.
