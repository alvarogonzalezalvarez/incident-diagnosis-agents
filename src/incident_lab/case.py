"""The closed lists of the protocol, and the shape of a case and of an answer."""

from dataclasses import dataclass
from typing import Any

COMPONENTS = (
    "cdn",
    "load_balancer",
    "web",
    "catalog",
    "search",
    "checkout",
    "cache",
    "database",
    "queue",
    "payment_provider",
)

FAULTS = (
    "bad_release",
    "bad_config",
    "memory_leak",
    "cpu_saturation",
    "traffic_overload",
    "connection_exhaustion",
    "disk_full",
    "network_failure",
    "expired_certificate",
    "external_outage",
)

MAX_CAUSES = 2


@dataclass(frozen=True)
class Cause:
    component: str
    fault: str


@dataclass(frozen=True)
class Line:
    """One line of data. `supports` is the hidden mark: no tool ever prints it."""

    id: str
    kind: str
    minute: int
    component: str
    level: str
    text: str
    supports: frozenset[Cause] = frozenset()


@dataclass(frozen=True)
class Case:
    name: str
    symptom: str
    causes: frozenset[Cause]
    lines: tuple[Line, ...]

    def supporting(self, cause: Cause) -> frozenset[str]:
        return frozenset(line.id for line in self.lines if cause in line.supports)


@dataclass(frozen=True)
class Answer:
    incident: bool
    causes: tuple[Cause, ...] = ()
    evidence: frozenset[str] = frozenset()


class InvalidAnswer(ValueError):
    """The answer does not fit the format."""


def parse_answer(raw: Any) -> Answer:
    """Check an answer again in our code, although the strict tool should already guarantee it."""
    match raw:
        case {"incident": bool(incident), "causes": list(items)} if len(raw) == 2:
            pass
        case _:
            raise InvalidAnswer("expected exactly `incident` and `causes`")
    if len(items) > MAX_CAUSES:
        raise InvalidAnswer(f"at most {MAX_CAUSES} causes")
    causes: list[Cause] = []
    evidence: set[str] = set()
    for item in items:
        match item:
            case {"component": str(component), "fault": str(fault), "evidence": list(ids)} if (
                len(item) == 3
            ):
                pass
            case _:
                raise InvalidAnswer("a cause has `component`, `fault` and `evidence`")
        if component not in COMPONENTS or fault not in FAULTS:
            raise InvalidAnswer(f"unknown component or fault: {component}, {fault}")
        if not all(isinstance(line_id, str) for line_id in ids):
            raise InvalidAnswer("evidence is a list of ids")
        causes.append(Cause(component, fault))
        evidence.update(ids)
    return Answer(incident, tuple(causes), frozenset(evidence))
