"""Extended HIL suite, output OFF throughout (never sends N). Usage: python tools/hil/hil_output_off.py PORT

Writes hil_off_debug.log and hil_off_results.json to $HIL_OUT (default: current
directory). Restores the original settings."""
import json
import os
import logging
import random
import statistics
import sys
import threading
import time
from decimal import Decimal

from dc6006l import DC6006L, DC6006LError, VerificationError
from dc6006l import protocol as p

PORT = sys.argv[1]
OUT = os.environ.get("HIL_OUT", ".")
logging.basicConfig(filename=os.path.join(OUT, "hil_off_debug.log"), level=logging.DEBUG,
                    format="%(relativeCreated)9.1f %(threadName)s %(name)s %(message)s")
results = {}


class Abort(Exception):
    pass


def guard(s):
    if s.output_on:
        raise Abort(f"output unexpectedly ON: {s.raw!r}")
    return s


def section(name):
    print(f"\n=== {name} ===", flush=True)


def run():
    psu = DC6006L(PORT).open()
    try:
        section("1. status")
        t0 = time.monotonic()
        s0 = guard(psu.get_status())
        print("raw", s0.raw, f"{time.monotonic()-t0:.3f}s")
        orig = dict(v=s0.voltage_set, i=s0.current_set, ovp=s0.ovp, ocp=s0.ocp)
        results["original"] = {k: str(x) for k, x in orig.items()}
        print("original settings", results["original"])

        section("2. output_off")
        s = guard(psu.output_off())
        results["output_off"] = "OK"
        print("output OFF confirmed", s.raw)

        section("3. field semantics")
        sem = []
        for meth, val, field in [("set_ovp", 5.5, "ovp"), ("set_ocp", 0.2, "ocp"),
                                 ("set_voltage", 3.3, "voltage_set"), ("set_current", 0.1, "current_set"),
                                 ("set_voltage", 0.7, "voltage_set")]:
            try:
                s = guard(getattr(psu, meth)(val))
                sem.append((meth, val, str(getattr(s, field)), "OK"))
            except VerificationError as e:
                sem.append((meth, val, str(e.actual), "MISMATCH"))
            print(sem[-1])
        results["semantics"] = sem

        section("3b. boundaries and historic bug values")
        bnd = []
        cases = [("set_ovp", x) for x in (0.2, 61, 60.99, 10.0, 0.7)] + \
                [("set_voltage", x) for x in (0, 0.01, 0.07, 0.7, 7.0, 9.99, 10.0, 59.99, 60)] + \
                [("set_current", x) for x in (0, 0.001, 0.999, 1.0, 5.999, 6)] + \
                [("set_ocp", x) for x in (0, 0.001, 6, 5.999, 0.2)]
        # Keep OVP above voltage for later cases: set OVP 61 before the voltage sweep.
        for meth, val in cases:
            if meth == "set_voltage" and not bnd_ovp_high[0]:
                psu.set_ovp(61)
                bnd_ovp_high[0] = True
            try:
                getattr(psu, meth)(val)
                bnd.append((meth, val, "OK", ""))
            except VerificationError as e:
                bnd.append((meth, val, "MISMATCH", str(e.actual)))
            except DC6006LError as e:
                bnd.append((meth, val, type(e).__name__, str(e)))
            guard(psu.get_status()) if bnd[-1][2] != "OK" else None
            print(bnd[-1])
        results["boundaries"] = bnd

        section("4. random sweep at default pacing")
        results["sweep_default"] = sweep(psu, 150)

        section("5. open question 1: replies to commands")
        replies = {}
        t = psu._t
        for cmd in (p.encode_voltage(123), p.encode_current(456), p.encode_ovp(6100), p.encode_ocp(200),
                    p.encode_simple("F"), p.encode_simple("W")):
            with t.transaction():
                t.write(cmd, discard_input_first=True)
                end = time.monotonic() + 0.6
                got = b""
                while time.monotonic() < end:
                    got += t._read_chunk()
            replies[cmd.decode().strip()] = got.decode("latin-1")
            print(cmd, "->", got)
        results["replies"] = replies
        guard(psu.get_status())

        section("6. open question 2: report rate")
        psu.start_reporting()
        stamps, frames = [], []
        t1 = time.monotonic()
        with t.transaction():
            while len(stamps) < 20 and time.monotonic() - t1 < 15:
                for f in t.read_frames(time.monotonic() + 2):
                    if not isinstance(f, Exception):
                        stamps.append(time.monotonic())
                        frames.append(f.raw.decode())
        psu.stop_reporting()
        gaps = [b - a for a, b in zip(stamps, stamps[1:])]
        results["report_rate"] = dict(n=len(stamps), mean_gap=statistics.mean(gaps) if gaps else None,
                                      min_gap=min(gaps, default=None), max_gap=max(gaps, default=None),
                                      sample=frames[:3])
        print(results["report_rate"])
        if any(f[-2] == "1" for f in frames):
            raise Abort("report frame shows output ON")

        section("7. get_status latency x50")
        lat = []
        for _ in range(50):
            a = time.monotonic()
            guard(psu.get_status())
            lat.append(time.monotonic() - a)
        results["status_latency"] = dict(mean=statistics.mean(lat), min=min(lat), max=max(lat))
        print(results["status_latency"])

        section("8. concurrency: 4 threads x 10 get_status")
        errs = []

        def worker():
            for _ in range(10):
                try:
                    guard(psu.get_status())
                except Exception as e:
                    errs.append(repr(e))
        ths = [threading.Thread(target=worker) for _ in range(4)]
        [x.start() for x in ths]
        [x.join() for x in ths]
        results["concurrency_errors"] = errs
        print("errors:", errs)

        section("9. second sweep at defaults")
        results["sweep_default_2"] = sweep(psu, 100)

        section("10. restore original settings")
        psu.set_ovp(orig["ovp"])
        psu.set_ocp(orig["ocp"])
        psu.set_voltage(orig["v"])
        psu.set_current(orig["i"])
        s = guard(psu.output_off())
        results["restored"] = dict(v=str(s.voltage_set), i=str(s.current_set), ovp=str(s.ovp), ocp=str(s.ocp))
        print("restored", results["restored"])
    except Abort as e:
        print("ABORT:", e)
        results["abort"] = str(e)
        try:
            psu.output_off()
        except Exception as e2:
            print("OFF FAILED", e2)
    finally:
        psu.close()
        json.dump(results, open(os.path.join(OUT, "hil_off_results.json"), "w"), indent=1, default=str)


bnd_ovp_high = [False]


def sweep(psu, n):
    rnd = random.Random(42)
    psu.set_ovp(61)
    mism, other, t0 = [], [], time.monotonic()
    for _ in range(n):
        meth, q, lo, hi, scale = rnd.choice([("set_voltage", "voltage_set", 0, 6000, Decimal("0.01")),
                                             ("set_current", "current_set", 0, 6000, Decimal("0.001"))])
        val = rnd.randint(lo, hi) * scale
        try:
            guard(getattr(psu, meth)(val))
        except VerificationError as e:
            mism.append((meth, str(val), str(e.actual)))
            print("  MISMATCH", mism[-1], flush=True)
        except DC6006LError as e:
            other.append((meth, str(val), repr(e)))
            print("  ERROR", other[-1], flush=True)
            if not psu.is_open:
                psu.open()
    r = dict(n=n, mismatches=mism, errors=other, seconds=round(time.monotonic() - t0, 1))
    print(" ", {k: (len(x) if isinstance(x, list) else x) for k, x in r.items()})
    return r


if __name__ == "__main__":
    run()
