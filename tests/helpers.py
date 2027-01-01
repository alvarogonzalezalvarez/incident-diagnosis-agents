"""Small builders that the tests share."""

from typing import Any

from incident_lab.model import Reply, call
from incident_lab.money import Usage
from incident_lab.tools import SUBMIT

SMALL = Usage(output=100)
PERIOD = {"start": "10:00", "end": "13:00"}


def tools(*calls: tuple[str, dict[str, Any]], usage: Usage = SMALL) -> Reply:
    blocks = [call(name, arguments, f"call_{i}") for i, (name, arguments) in enumerate(calls)]
    return Reply(
        [{"type": "thinking", "thinking": "", "signature": "s"}, *blocks], "tool_use", usage
    )


def metrics(component: str) -> tuple[str, dict[str, Any]]:
    return ("query_metrics", {"component": component, **PERIOD})


def logs(component: str = "any", level: str = "any", text: str = "") -> tuple[str, dict[str, Any]]:
    return ("search_logs", {"component": component, "level": level, "text": text, **PERIOD})


def submit(
    *causes: tuple[str, str, list[str]],
    incident: bool | None = None,
    usage: Usage = SMALL,
) -> Reply:
    items = [{"component": c, "fault": f, "evidence": ids} for c, f, ids in causes]
    answer = {"incident": bool(causes) if incident is None else incident, "causes": items}
    return Reply([call(SUBMIT, answer, "call_submit")], "tool_use", usage)
