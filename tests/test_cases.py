import copy
import hashlib
import re
import subprocess
import sys
from dataclasses import replace

import pytest
from helpers import PERIOD, submit

from incident_lab.agent import Limits
from incident_lab.cards import CARDS
from incident_lab.case import COMPONENTS, FAULTS, Answer, Case, Cause
from incident_lab.generator import SIGNATURES, generate
from incident_lab.judge import judge
from incident_lab.model import ScriptedModel
from incident_lab.money import Ledger
from incident_lab.runner import run_case
from incident_lab.site import CAPACITY, MAX_ERROR_PERCENT, MAX_P95_MS, STEP
from incident_lab.tools import MAX_RESULT_BYTES, READ_TOOLS, run_tool

CASES = {card.name: generate(card) for card in CARDS}
MISLEADING = next(card for card in CARDS if card.causes and card.false_leads)
NO_INCIDENT = next(card for card in CARDS if not card.causes)


def every_variant():
    """The three cards, and the same cards with each other signature of their fault."""
    for card in CARDS:
        yield card
        for cause in card.causes:
            for signature in set(SIGNATURES[cause.fault]) - {cause.signature}:
                yield replace(card, causes=(replace(cause, signature=signature),))


VARIANTS = [pytest.param(generate(card), id=f"{i}") for i, card in enumerate(every_variant())]


def every_query(case: Case):
    """Small queries that together return the whole case, as an agent could do."""
    for component in COMPONENTS:
        yield run_tool(case, "query_metrics", {"component": component, **PERIOD})
        for name in ("get_pods", "list_deployments", "list_config_changes"):
            yield run_tool(case, name, {"component": component})
        for minute in range(600, 780, 10):
            period = {"start": clock(minute), "end": clock(minute + 9)}
            arguments = {"component": component, "level": "any", "text": "", **period}
            yield run_tool(case, "search_logs", arguments)
    for name in ("get_pods", "list_deployments", "list_config_changes"):
        yield run_tool(case, name, {"component": "any"})


def clock(minute: int) -> str:
    return f"{minute // 60:02}:{minute % 60:02}"


def returned_lines(case: Case) -> dict[str, str]:
    lines: dict[str, str] = {}
    for result in every_query(case):
        assert not result.error
        for text in result.text.splitlines()[1:]:
            line_id = text.split()[0]
            assert line_id in result.ids
            assert lines.setdefault(line_id, text) == text  # equal in every query
    return lines


def fingerprint() -> str:
    return hashlib.sha256(repr([generate(card).lines for card in CARDS]).encode()).hexdigest()


def test_generator_is_deterministic():
    assert fingerprint() == fingerprint()
    program = (
        "import hashlib;from incident_lab.cards import CARDS;"
        "from incident_lab.generator import generate;"
        "print([[(l.id, l.minute, l.component, l.level, l.text, "
        "sorted(map(repr, l.supports))) for l in generate(c).lines] for c in CARDS])"
    )
    outputs = {
        subprocess.run(
            [sys.executable, "-c", program],
            env={"PYTHONHASHSEED": seed},
            capture_output=True,
            check=True,
        ).stdout
        for seed in ("1", "2")
    }
    assert len(outputs) == 1


@pytest.mark.parametrize("case", VARIANTS)
def test_ids_are_stable_and_reveal_nothing(case):
    ids = [line.id for line in case.lines]
    assert len(ids) == len(set(ids))
    lines = returned_lines(case)
    assert set(lines) == set(ids)  # nothing is out of reach, and nothing is made up
    everything = "\n".join([case.symptom, *lines.values()]).lower()
    plain = re.sub(r"[^a-z]+", " ", everything)
    for fault in FAULTS:
        assert fault.replace("_", " ") not in plain
    assert "support" not in plain
    assert not [line_id for line_id in ids if not re.fullmatch(r"[LMPDC]\d{3}", line_id)]


@pytest.mark.parametrize("case", VARIANTS)
def test_each_cause_can_be_found(case):
    reachable = set(returned_lines(case))
    for cause in case.causes:
        assert case.supporting(cause) & reachable


def test_the_innocent_deployment_is_visible():
    (lead,) = MISLEADING.false_leads
    case = CASES[MISLEADING.name]
    result = run_tool(case, "list_deployments", {"component": "any"})
    (today,) = [
        line for line in result.text.splitlines()[1:] if not line.split()[1].startswith("-")
    ]
    assert f"{clock(lead.minute)} {lead.component}" in today
    (cause,) = MISLEADING.causes
    assert lead.component != cause.component
    assert 0 < cause.start - lead.minute <= 15  # just before the failure
    (line,) = [line for line in case.lines if line.id == today.split()[0]]
    assert not line.supports
    # What tells them apart: the true cause was already growing before the deployment.
    disk = [
        int(line.text.split("disk=")[1].split("%")[0])
        for line in case.lines
        if line.kind == "metric" and line.component == cause.component and line.minute < lead.minute
    ]
    assert disk == sorted(disk)
    assert disk[-1] - disk[0] > 20


def test_signatures_change_the_evidence():
    for card in CARDS:
        for cause in card.causes:
            signatures = SIGNATURES[cause.fault]
            assert len(signatures) >= 2
            truth = Cause(cause.component, cause.fault)
            evidence = []
            for signature in signatures:
                case = generate(replace(card, causes=(replace(cause, signature=signature),)))
                texts = {line.text for line in case.lines if truth in line.supports}
                logs = {
                    re.sub(r"\d+", "N", line.text)
                    for line in case.lines
                    if truth in line.supports and line.kind == "log"
                }
                assert logs
                evidence.append((texts, logs))
                one_id = min(case.supporting(truth))
                answer = Answer(True, (truth,), frozenset({one_id}))
                verdict = judge(answer, case, {one_id})
                assert verdict.correct
                assert verdict.evidence_right
            assert not evidence[0][1] & evidence[1][1]  # other messages, not other numbers


def test_an_expected_peak_stays_within_the_objectives():
    case = CASES[NO_INCIDENT.name]
    metrics = [line for line in case.lines if line.kind == "metric"]
    for line in metrics:
        values = {k: float(v) for k, v in re.findall(r"(\w+)=([\d.]+)", line.text)}
        assert values["rps"] <= CAPACITY.get(line.component, 10**6) * 0.95
        if line.component == "web":
            assert values["errors"] <= MAX_ERROR_PERCENT
            assert values["p95"] <= MAX_P95_MS


@pytest.mark.parametrize("card", [card for card in CARDS if card.causes], ids=lambda c: c.name)
def test_an_incident_breaks_the_objectives(card):
    """Otherwise `no incident` would be a fair answer, by the rules of the protocol."""
    (cause,) = card.causes
    for signature in SIGNATURES[cause.fault]:
        case = generate(replace(card, causes=(replace(cause, signature=signature),)))
        broken = []
        for line in case.lines:
            if line.kind == "metric" and line.component == "web":
                values = {k: float(v) for k, v in re.findall(r"(\w+)=([\d.]+)", line.text)}
                if values["errors"] > MAX_ERROR_PERCENT or values["p95"] > MAX_P95_MS:
                    broken.append(line.minute)
        assert broken
        # The symptom says when it started.
        assert abs(broken[0] - cause.start) <= STEP


def test_constant_answer_does_not_pass(tmp_path):
    """The whole path: a scripted agent that says the same in every case, and its result."""
    for card in CARDS:
        passed = []
        for name, case in CASES.items():
            constant = submit(*[(c.component, c.fault, []) for c in card.causes])
            folder = tmp_path / card.name / name
            with Ledger(tmp_path / "ledger.jsonl") as ledger:
                result = run_case(
                    case, lambda _, reply=constant: ScriptedModel([reply]), ledger, Limits(), folder
                )
            assert result["outcome"] == "answered"
            if result["correct"]:
                passed.append(name)
        assert passed == [card.name]


LOGS = {"component": "any", "level": "any", "text": "", **PERIOD}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES)
def test_tool_limits_and_errors(case):
    result = run_tool(case, "search_logs", LOGS)
    assert len(result.text.encode()) <= MAX_RESULT_BYTES
    total = sum(line.kind == "log" for line in case.lines)
    assert result.text.startswith(f"CUT: the first {len(result.ids)} of {total} lines.")
    assert len(result.text.splitlines()) == 1 + len(result.ids) < total
    for name, arguments, hint in [
        ("search_logs", LOGS | {"component": "mainframe"}, "must be one of: any, cdn"),
        ("search_logs", LOGS | {"level": "LOUD"}, "must be one of"),
        ("search_logs", LOGS | {"start": "noon"}, "must be a time like"),
        ("search_logs", LOGS | {"start": "12:00", "end": "11:00"}, "must not be after"),
        ("search_logs", LOGS | {"text": 3}, "must be a string"),
        ("search_logs", {"component": "web"}, "the arguments are exactly"),
        ("query_metrics", {"component": "any", **PERIOD}, "must be one of"),
        ("get_pods", None, "the arguments are exactly"),
        ("restart_pod", {}, "there is no tool"),
    ]:
        result = run_tool(case, name, arguments)
        assert result.error
        assert hint in result.text
        assert not result.ids
    empty = run_tool(case, "search_logs", LOGS | {"text": "no line says this"})
    assert (empty.text, empty.error) == ("0 lines.", False)


@pytest.mark.parametrize("case", CASES.values(), ids=CASES)
def test_tools_only_read(case):
    before = copy.deepcopy(case)
    first = [result.text for result in every_query(case)]
    run_tool(case, "search_logs", LOGS | {"start": "noon"})
    assert case == before
    assert [result.text for result in every_query(case)] == first


def test_there_are_five_read_tools():
    assert [tool["name"] for tool in READ_TOOLS] == [
        "search_logs",
        "query_metrics",
        "get_pods",
        "list_deployments",
        "list_config_changes",
    ]
    for tool in READ_TOOLS:
        assert tool["strict"] is True
