"""The commands for the owner: one that is free, one that spends money, and one to see the data."""

import os
import sys
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from incident_lab.agent import EFFORT, MODEL, Limits
from incident_lab.cards import CARDS
from incident_lab.case import Case
from incident_lab.demo import scripted_model
from incident_lab.generator import generate
from incident_lab.haiku import HaikuModel
from incident_lab.money import USD, Ledger, LedgerBusy, dollars
from incident_lab.runner import ExperimentStopped, MakeModel, Result, run_with_repeats
from incident_lab.site import ROOT
from incident_lab.tools import render

KEY = "INCIDENT_LAB_API_KEY"
PILOT = Limits(ceiling=50 * USD // 1000)  # $0.050, section 8 of the protocol

MakeClient = Callable[[str], MakeModel]


def _folder(name: str) -> Path:
    return ROOT / "runs" / f"{datetime.now():%Y%m%d-%H%M%S}-{name}"


def _show(result: Result) -> None:
    answer: dict[str, Any] | None = result["answer"]
    if answer is None:
        said = "no answer"
    elif not answer["causes"]:
        said = "incident without a cause" if answer["incident"] else "no incident"
    else:
        said = ", ".join(f"{cause['component']}: {cause['fault']}" for cause in answer["causes"])
    tokens = ", ".join(f"{kind} {n:,}" for kind, n in result["tokens"].items())
    evidence = "right" if result["evidence_right"] else "wrong"
    at_least = "more than " if result["limit"] == "money" else ""
    print(f"{result['case']}  {result['outcome']}, limit reached: {result['limit'] or 'none'}")
    print(f"  answer          {said}")
    print(f"  verdict         {'RIGHT' if result['correct'] else 'WRONG'}, evidence {evidence}")
    print(f"  tokens          {tokens}")
    print(f"  requests        {result['requests']}, and {result['tool_calls']} tool calls")
    print(f"  cost            ${result['cost_usd']:.6f}")
    print(f"  needed ceiling  {at_least}${result['needed_ceiling_usd']:.6f}")


def _run_all(
    cases: list[Case],
    make_model: Callable[[Case], MakeModel],
    ledger: Ledger,
    limits: Limits,
    folder: Path,
) -> None:
    """One run per case. All together, repetitions included, stay within the announced money."""
    announced = len(cases) * limits.ceiling
    before = ledger.spent
    for case in cases:
        allowance = announced - (ledger.spent - before)
        results = run_with_repeats(case, make_model(case), ledger, limits, folder, allowance)
        _show(results[-1])
    print(f"\nTotal ${dollars(ledger.spent - before):.6f}. Traces and transcripts: {folder}")


def free_run() -> None:
    """The development cases with the scripted model: no key, no network, no money."""
    folder = _folder("free")
    cases = [generate(card) for card in CARDS]
    print("Scripted model: it knows the answers, and the cost is simulated.\n")
    with Ledger(folder / "ledger.jsonl") as ledger:
        _run_all(cases, scripted_model, ledger, Limits(), folder)


def show_case() -> None:
    """The symptom and the data of a case, without its answer: what the tools could return."""
    cases = {card.name: card for card in CARDS}
    if len(sys.argv) != 2 or sys.argv[1] not in cases:
        sys.exit(f"usage: show-case {'|'.join(cases)}")
    case = generate(cases[sys.argv[1]])
    print(f"SYMPTOM: {case.symptom}")
    for kind in ("deployment", "config", "pod", "metric", "log"):
        print(f"\n== {kind}")
        for line in case.lines:
            if line.kind == kind:
                print(render(line))


def _real_model(key: str) -> MakeModel:
    return lambda provider: HaikuModel(key, provider)


def pilot(
    environment: Mapping[str, str],
    interactive: bool,
    ask: Callable[[str], str],
    make_client: MakeClient,
    ledger_path: Path,
    folder: Path,
) -> None:
    """Section 8 of the protocol: the three cases with the real model. It costs money.

    Everything that could stop it comes first, and the key is read only after the confirmation.
    """
    if "CLAUDECODE" in environment:
        raise ExperimentStopped("paid commands do not run inside Claude Code: use another terminal")
    if not interactive:
        raise ExperimentStopped("paid commands need an interactive terminal")
    cases = [generate(card) for card in CARDS]
    worst = len(cases) * PILOT.ceiling
    with Ledger(ledger_path) as ledger:
        print(f"Model       {MODEL}, effort {EFFORT}")
        print(f"Runs        {len(cases)}, up to ${dollars(PILOT.ceiling):.3f} each")
        print(f"Worst case  ${dollars(worst):.2f}, repeated runs included")
        left = f"${dollars(ledger.spendable):.4f} left outside the reserve"
        print(f"Ledger      ${dollars(ledger.spent):.4f} spent, {left}")
        if worst > ledger.spendable:
            raise ExperimentStopped("the worst case does not fit in the money that is left")
        if ask("Type `pilot` to spend it: ").strip() != "pilot":
            raise ExperimentStopped("not confirmed, nothing was sent")
        key = environment.get(KEY)
        if not key:
            raise ExperimentStopped(f"{KEY} is not set")
        make_model = make_client(key)
        _run_all(cases, lambda _: make_model, ledger, PILOT, folder)


def paid_run() -> None:
    if sys.argv[1:] != ["pilot"]:
        sys.exit("usage: paid-run pilot")
    try:
        pilot(
            environment=os.environ,
            interactive=sys.stdin.isatty() and sys.stdout.isatty(),
            ask=input,
            make_client=_real_model,
            ledger_path=ROOT / "ledger.jsonl",
            folder=_folder("pilot"),
        )
    except (ExperimentStopped, LedgerBusy) as reason:
        sys.exit(f"Stopped: {reason}.")
