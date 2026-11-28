"""Finding 15: examples compile and run against the fake device (no hardware)."""

import importlib
import os
import py_compile
import subprocess
import sys

import pytest

from dc6006l import DC6006L

EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "examples")
SCRIPTS = sorted(f for f in os.listdir(EXAMPLES) if f.endswith(".py"))


@pytest.mark.parametrize("name", SCRIPTS)
def test_example_compiles(name):
    py_compile.compile(os.path.join(EXAMPLES, name), doraise=True)


@pytest.mark.parametrize("name", [s for s in SCRIPTS if not s.startswith("_")])
def test_example_help_runs(name):
    r = subprocess.run([sys.executable, os.path.join(EXAMPLES, name), "--help"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize(
    "name,overrides",
    [
        ("basic_usage", {}),
        ("protection_setup", {}),
        ("square_wave", {"REPEATS": 2, "ON_TIME": 0, "OFF_TIME": 0}),
        ("voltage_ramp", {"CYCLES": 1, "STEP_DELAY": 0}),
    ],
)
def test_example_runs_against_fake(monkeypatch, capsys, dev, name, overrides):
    monkeypatch.syspath_prepend(EXAMPLES)
    mod = importlib.import_module(name)
    if hasattr(mod, "time"):
        monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    for k, val in overrides.items():
        monkeypatch.setattr(mod, k, val)
    monkeypatch.setattr(
        mod,
        "DC6006L",
        lambda port: DC6006L(port, serial_factory=dev.serial_factory, min_command_interval=0, inter_byte_delay=0, status_timeout=0.2),
    )
    monkeypatch.setattr(sys, "argv", [name, "FAKE"])
    mod.main()
    out = capsys.readouterr().out
    assert "ERROR" not in out
    assert "Output OFF confirmed" in out
    assert not dev.output


def test_status_readout_does_not_write_settings(monkeypatch, capsys, dev):
    monkeypatch.syspath_prepend(EXAMPLES)
    mod = importlib.import_module("status_readout")
    monkeypatch.setattr(
        mod, "DC6006L", lambda port: DC6006L(port, serial_factory=dev.serial_factory, min_command_interval=0, inter_byte_delay=0)
    )
    monkeypatch.setattr(sys, "argv", ["status_readout", "FAKE"])
    mod.main()
    out = capsys.readouterr().out
    assert "Setpoints   : 5.00 V  1.000 A" in out
    assert {c for _, c in dev.commands} <= {"W", "Q"}


def test_protection_setup_reports_mismatch(monkeypatch, capsys, dev):
    monkeypatch.syspath_prepend(EXAMPLES)
    mod = importlib.import_module("protection_setup")
    dev.setpoint_transform = lambda letter, u: u + 1 if letter == "B" else u
    monkeypatch.setattr(
        mod, "DC6006L", lambda port: DC6006L(port, serial_factory=dev.serial_factory, min_command_interval=0, inter_byte_delay=0)
    )
    monkeypatch.setattr(sys, "argv", ["protection_setup", "FAKE"])
    mod.main()
    out = capsys.readouterr().out
    assert "requested 13.00, got 13.01" in out
    assert "Output OFF confirmed" in out


def test_monitor_restarts_output_and_shuts_down(monkeypatch, capsys, dev):
    monkeypatch.syspath_prepend(EXAMPLES)
    mod = importlib.import_module("monitor")
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)

    class StopAfter(DC6006L):
        reports = 0

        def read_report(self, timeout=1.0):
            StopAfter.reports += 1
            if StopAfter.reports > 3:
                raise KeyboardInterrupt
            return super().read_report(timeout)

    monkeypatch.setattr(
        mod, "DC6006L", lambda port: StopAfter(port, serial_factory=dev.serial_factory, min_command_interval=0, inter_byte_delay=0)
    )
    monkeypatch.setattr(sys, "argv", ["monitor", "FAKE"])
    mod.main()
    out = capsys.readouterr().out
    assert "restarting output" in out  # the fake always measures 0 A
    assert "Output OFF confirmed" in out and not dev.output


def test_monitor_gives_up_when_reports_stop(monkeypatch, capsys, dev):
    monkeypatch.syspath_prepend(EXAMPLES)
    mod = importlib.import_module("monitor")
    from dc6006l import ResponseTimeoutError

    class Silent(DC6006L):
        def read_report(self, timeout=1.0):
            raise ResponseTimeoutError("silent")

    monkeypatch.setattr(
        mod, "DC6006L", lambda port: Silent(port, serial_factory=dev.serial_factory, min_command_interval=0, inter_byte_delay=0)
    )
    monkeypatch.setattr(sys, "argv", ["monitor", "FAKE"])
    mod.main()
    out = capsys.readouterr().out
    assert f"({mod.MAX_MISSED_REPORTS}/{mod.MAX_MISSED_REPORTS})" in out
    assert "device stopped reporting" in out and "Output OFF confirmed" in out
