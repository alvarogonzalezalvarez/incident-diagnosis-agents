"""The judge: plain code that compares an answer with the truth, and never sees how it was made."""

from collections.abc import Set
from dataclasses import dataclass

from incident_lab.case import Answer, Case


@dataclass(frozen=True)
class Verdict:
    correct: bool  # the main measure: incident or not, and exactly the true causes
    evidence_right: bool  # reported apart; it never changes `correct`


def judge(answer: Answer | None, case: Case, seen: Set[str]) -> Verdict:
    """`seen` holds the ids that the tools returned in this run. No answer is a wrong answer."""
    if answer is None:
        return Verdict(correct=False, evidence_right=False)
    correct = answer.incident == bool(case.causes) and set(answer.causes) == case.causes
    evidence_right = answer.evidence <= seen and all(
        answer.evidence & case.supporting(cause) for cause in case.causes
    )
    return Verdict(correct, evidence_right)
