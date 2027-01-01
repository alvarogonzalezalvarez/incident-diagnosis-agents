import pytest

from incident_lab.case import Answer, Case, Cause, InvalidAnswer, Line, parse_answer
from incident_lab.judge import judge

DISK = Cause("database", "disk_full")
LEAK = Cause("search", "memory_leak")


def line(line_id: str, *supports: Cause) -> Line:
    return Line(line_id, "log", 600, "web", "INFO", "text", frozenset(supports))


LINES = (line("L1", DISK), line("L2", LEAK), line("L3"))
ONE = Case("one", "symptom", frozenset({DISK}), LINES)
TWO = Case("two", "symptom", frozenset({DISK, LEAK}), LINES)
NONE = Case("none", "symptom", frozenset(), LINES)
SEEN = frozenset({"L1", "L2", "L3"})


def answer(*causes: Cause, incident: bool = True, evidence: tuple[str, ...] = ()) -> Answer:
    return Answer(incident, causes, frozenset(evidence))


@pytest.mark.parametrize(
    ("case", "given", "correct"),
    [
        (ONE, answer(DISK), True),
        (TWO, answer(DISK, LEAK), True),
        (TWO, answer(LEAK, DISK), True),
        (NONE, answer(incident=False), True),
        (ONE, answer(Cause("queue", "disk_full")), False),
        (ONE, answer(Cause("database", "bad_config")), False),
        (TWO, answer(DISK), False),
        (TWO, answer(DISK, DISK), False),
        (TWO, answer(Cause("database", "memory_leak"), Cause("search", "disk_full")), False),
        (ONE, answer(DISK, LEAK), False),
        (ONE, answer(), False),
        (NONE, answer(DISK), False),
        (NONE, answer(), False),
        (NONE, answer(DISK, incident=False), False),
        (ONE, answer(incident=False), False),
        (ONE, answer(DISK, incident=False), False),
        (ONE, None, False),
        (NONE, None, False),
    ],
)
def test_judge_main_measure(case, given, correct):
    assert judge(given, case, SEEN).correct is correct


@pytest.mark.parametrize(
    ("case", "given", "seen", "evidence_right"),
    [
        (ONE, answer(DISK, evidence=("L1",)), SEEN, True),
        (ONE, answer(DISK, evidence=("L1", "L3")), SEEN, True),
        (ONE, answer(DISK, evidence=("L1", "L9")), SEEN, False),  # an invented id
        (ONE, answer(DISK, evidence=("L1",)), {"L2", "L3"}, False),  # real, never returned
        (ONE, answer(DISK, evidence=("L3",)), SEEN, False),  # supports nothing
        (ONE, answer(DISK), SEEN, False),
        (TWO, answer(DISK, LEAK, evidence=("L1", "L2")), SEEN, True),
        (TWO, answer(DISK, LEAK, evidence=("L1",)), SEEN, False),
        (NONE, answer(incident=False), SEEN, True),
    ],
)
def test_judge_evidence(case, given, seen, evidence_right):
    verdict = judge(given, case, frozenset(seen))
    assert verdict.evidence_right is evidence_right
    assert verdict.correct is True


def test_evidence_of_a_wrong_or_missing_answer():
    wrong = judge(answer(LEAK, evidence=("L1",)), ONE, SEEN)
    assert (wrong.correct, wrong.evidence_right) == (False, True)
    missing = judge(None, NONE, SEEN)
    assert (missing.correct, missing.evidence_right) == (False, False)


def raw(**changes):
    cause = {"component": "database", "fault": "disk_full", "evidence": ["L1"]} | changes
    return {"incident": True, "causes": [cause]}


def test_parse_answer():
    assert parse_answer(raw()) == answer(DISK, evidence=("L1",))
    assert parse_answer({"incident": False, "causes": []}) == answer(incident=False)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        {"incident": "yes", "causes": []},
        {"incident": True},
        {"incident": True, "causes": [], "extra": 1},
        {"incident": True, "causes": raw()["causes"] * 3},
        raw(component="mainframe"),
        raw(fault="gremlins"),
        raw(evidence="L1"),
        raw(evidence=[1]),
        raw(extra=1),
    ],
)
def test_parse_answer_rejects(bad):
    with pytest.raises(InvalidAnswer):
        parse_answer(bad)
