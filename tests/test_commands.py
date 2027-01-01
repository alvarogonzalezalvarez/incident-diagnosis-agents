import json
import os
import subprocess
import sys

import pytest
from helpers import submit

from incident_lab import commands
from incident_lab.model import InfrastructureError, ScriptedModel
from incident_lab.money import Ledger
from incident_lab.runner import ExperimentStopped
from incident_lab.site import ROOT


class Environment(dict):
    """Notices when somebody reads the key."""

    read = False

    def get(self, key, default=None):
        self.read = self.read or key == commands.KEY
        return super().get(key, default)

    def __getitem__(self, key):
        self.read = self.read or key == commands.KEY
        return super().__getitem__(key)


def start(tmp_path, environment=None, interactive=True, typed="pilot", model=None, ask=None):
    """Runs the pilot with everything fake. Returns the clients built, and the environment."""
    environment = Environment({commands.KEY: "fake"} if environment is None else environment)
    built: list[str] = []

    def make_client(key):
        built.append(key)
        return lambda _: model or ScriptedModel([submit()])

    error = None
    try:
        commands.pilot(
            environment=environment,
            interactive=interactive,
            ask=ask or (lambda _: typed),
            make_client=make_client,
            ledger_path=tmp_path / "ledger.jsonl",
            folder=tmp_path / "runs",
        )
    except ExperimentStopped as stopped:
        error = str(stopped)
    return built, environment, error


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"environment": {"CLAUDECODE": "1", commands.KEY: "fake"}}, "inside Claude Code"),
        ({"environment": {"CLAUDECODE": "", commands.KEY: "fake"}}, "inside Claude Code"),
        ({"interactive": False}, "interactive terminal"),
        ({"typed": ""}, "not confirmed"),
        ({"typed": "y"}, "not confirmed"),
    ],
)
def test_paid_run_guards(tmp_path, change, reason):
    built, environment, error = start(tmp_path, **change)
    assert reason in error
    assert built == []
    assert environment.read is False
    assert not (tmp_path / "runs").exists()


def test_paid_run_shows_the_worst_case_and_goes_on_after_the_confirmation(tmp_path, capsys):
    shown_before: list[str] = []

    def ask(_):
        shown_before.append(capsys.readouterr().out)
        assert not (tmp_path / "runs").exists()
        return "pilot"

    built, _, error = start(tmp_path, ask=ask)
    shown = capsys.readouterr().out
    assert error is None
    assert built == ["fake"]
    (announced,) = shown_before
    assert "claude-haiku-5-5" in announced
    assert "Runs        3, up to $0.050 each" in announced
    assert "Worst case  $0.15" in announced
    assert len(list((tmp_path / "runs").iterdir())) == 3
    assert shown.count("needed ceiling") == 3


def test_paid_run_needs_a_key(tmp_path):
    built, _, error = start(tmp_path, environment={})
    assert built == []
    assert "is not set" in error


def test_paid_run_stops_if_the_worst_case_would_touch_the_reserve(tmp_path):
    with Ledger(tmp_path / "ledger.jsonl") as ledger:
        ledger.reserve(ledger.spendable - 149_000_000)
    built, environment, error = start(tmp_path)
    assert "does not fit" in error
    assert built == []
    assert environment.read is False


def test_the_pilot_never_spends_more_than_it_announced(tmp_path, monkeypatch):
    monkeypatch.setattr("incident_lab.runner.SECONDS_BEFORE_REPEATING", 0)

    class Lost(ScriptedModel):
        def send(self, request):
            raise InfrastructureError("no reply", billed=True)

    _, _, error = start(tmp_path, model=Lost([]))
    assert error
    with Ledger(tmp_path / "ledger.jsonl") as ledger:
        assert 0 < ledger.spent <= 150_000_000


def test_the_real_command_stops_here():
    """Through the real entry point, as a program without a terminal."""
    program = "import sys; sys.argv[1:] = ['pilot']; from incident_lab.commands import paid_run; "
    for extra, reason in [({"CLAUDECODE": "1"}, "Claude Code"), ({}, "interactive terminal")]:
        environment = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"} | extra
        result = subprocess.run(
            [sys.executable, "-c", program + "paid_run()"],
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 1
        assert reason in result.stderr
        assert result.stdout == ""


@pytest.mark.slow
def test_free_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(commands, "ROOT", tmp_path)
    commands.free_run()
    shown = capsys.readouterr().out
    assert shown.count("RIGHT, evidence right") == 3
    results = [json.loads(path.read_text()) for path in tmp_path.rglob("result.json")]
    assert len(results) == 3
    assert all(0 < result["cost_usd"] < 0.015 for result in results)


def test_show_case_gives_no_answer(monkeypatch, capsys):
    for name in ("dev-01", "dev-02", "dev-03"):
        monkeypatch.setattr(sys, "argv", ["show-case", name])
        commands.show_case()
        shown = capsys.readouterr().out
        assert shown.startswith("SYMPTOM: ")
        assert "Cause" not in shown
        assert "_full" not in shown
        assert "_leak" not in shown


def test_the_commands_exist():
    text = (ROOT / "pyproject.toml").read_text()
    for name, function in [("free-run", "free_run"), ("show-case", "show_case")]:
        assert f'{name} = "incident_lab.commands:{function}"' in text
    assert 'paid-run = "incident_lab.commands:paid_run"' in text
