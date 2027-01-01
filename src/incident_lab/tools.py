"""The read tools. Each one filters the lines of a case; none of them can change it."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from incident_lab.case import COMPONENTS, FAULTS, Case, Line
from incident_lab.site import END, START, clock

MAX_RESULT_BYTES = 2_500
ANY = "any"
LEVELS = ("INFO", "WARN", "ERROR")
SUBMIT = "submit_diagnosis"


@dataclass(frozen=True)
class ToolResult:
    text: str
    ids: frozenset[str] = frozenset()
    error: bool = False


class BadArgument(ValueError):
    """The agent can read this message and try again."""


def _component(*extra: str) -> dict[str, Any]:
    return {"type": "string", "enum": [*extra, *COMPONENTS]}


TIME = {"type": "string", "description": f"HH:MM of today, from {clock(START)} to {clock(END)}"}


def _tool(name: str, description: str, properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


READ_TOOLS = (
    _tool(
        "search_logs",
        "Search the logs of the site, oldest first. Every condition must be true.",
        {
            "component": _component(ANY),
            "level": {"type": "string", "enum": [ANY, *LEVELS]},
            "text": {
                "type": "string",
                "description": "Words that the line contains, in any case. Empty for all lines.",
            },
            "start": TIME,
            "end": TIME,
        },
    ),
    _tool(
        "query_metrics",
        "Metrics of one component, one line every 10 minutes: requests per second, errors, p95 "
        "latency, and use of CPU, memory, disk and connections.",
        {"component": _component(), "start": TIME, "end": TIME},
    ),
    _tool(
        "get_pods",
        "The pods as they are now: state, version, restarts, last exit code and start time.",
        {"component": _component(ANY)},
    ),
    _tool(
        "list_deployments",
        "The deployments of the last days, oldest first.",
        {"component": _component(ANY)},
    ),
    _tool(
        "list_config_changes",
        "The configuration changes of the last days, oldest first.",
        {"component": _component(ANY)},
    ),
)

SUBMIT_TOOL = _tool(
    SUBMIT,
    "Give the final diagnosis. This ends the investigation.",
    {
        "incident": {"type": "boolean", "description": "Whether there is an incident."},
        "causes": {
            "type": "array",
            "description": "The independent causes: none without an incident, and at most two.",
            "items": {
                "type": "object",
                "properties": {
                    "component": _component(),
                    "fault": {"type": "string", "enum": list(FAULTS)},
                    "evidence": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Ids of the lines that support this cause.",
                    },
                },
                "required": ["component", "fault", "evidence"],
                "additionalProperties": False,
            },
        },
    },
)


def _minute(value: str, name: str) -> int:
    match = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", value)
    if not match:
        raise BadArgument(f"`{name}` must be a time like 11:30, not {value[:40]!r}")
    return int(match[1]) * 60 + int(match[2])


def _check(tool: dict[str, Any], arguments: Any) -> dict[str, str]:
    """Strict tools already guarantee this at the provider. We check it again."""
    properties = tool["input_schema"]["properties"]
    if not isinstance(arguments, dict) or set(arguments) != set(properties):
        raise BadArgument(f"the arguments are exactly: {', '.join(properties)}")
    for name, value in arguments.items():
        if not isinstance(value, str):
            raise BadArgument(f"`{name}` must be a string")
        allowed = properties[name].get("enum")
        if allowed and value not in allowed:
            raise BadArgument(f"`{name}` must be one of: {', '.join(allowed)}")
    return arguments


def _select(kind: str, case: Case, arguments: dict[str, str]) -> Iterable[Line]:
    component = arguments["component"]
    level = arguments.get("level", ANY)
    text = arguments.get("text", "").lower()
    period = None
    if "start" in arguments:
        period = (_minute(arguments["start"], "start"), _minute(arguments["end"], "end"))
        if period[0] > period[1]:
            raise BadArgument("`start` must not be after `end`")
    for line in case.lines:
        if (
            line.kind == kind
            and component in (ANY, line.component)
            and level in (ANY, line.level)
            and text in line.text.lower()
            and (period is None or period[0] <= line.minute <= period[1])
        ):
            yield line


def render(line: Line) -> str:
    return " ".join(
        part
        for part in (line.id, clock(line.minute), line.component, line.level, line.text)
        if part
    )


def _result(lines: list[Line]) -> ToolResult:
    """As many whole lines as fit. A cut result says so, and only the lines shown count as seen."""
    shown: list[str] = []
    size = 150  # room for the first line
    for line in lines:
        text = render(line)
        size += len(text.encode()) + 1
        if size > MAX_RESULT_BYTES:
            break
        shown.append(text)
    if len(shown) < len(lines):
        head = (
            f"CUT: the first {len(shown)} of {len(lines)} lines. "
            "Ask for a shorter period or a narrower search to see the rest."
        )
    else:
        head = f"{len(lines)} lines."
    ids = frozenset(line.id for line in lines[: len(shown)])
    return ToolResult("\n".join([head, *shown]), ids)


KINDS = {
    "search_logs": "log",
    "query_metrics": "metric",
    "get_pods": "pod",
    "list_deployments": "deployment",
    "list_config_changes": "config",
}


def run_tool(case: Case, name: str, arguments: Any) -> ToolResult:
    """Run a read tool. A mistake of the agent comes back as an error that it can read."""
    tool = next((tool for tool in READ_TOOLS if tool["name"] == name), None)
    if tool is None:
        return ToolResult(f"Error: there is no tool called {name[:40]!r}.", error=True)
    try:
        return _result(list(_select(KINDS[name], case, _check(tool, arguments))))
    except BadArgument as problem:
        return ToolResult(f"Error: {problem}.", error=True)
