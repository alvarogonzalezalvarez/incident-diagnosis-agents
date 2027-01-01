"""Variant A: one agent, and the loop that drives it."""

from dataclasses import dataclass, field
from typing import Any

from incident_lab import site
from incident_lab.case import Answer, Case, parse_answer
from incident_lab.model import Model, Request
from incident_lab.tools import READ_TOOLS, SUBMIT, SUBMIT_TOOL, run_tool

MODEL = "claude-haiku-5-5"
EFFORT = "medium"
MAX_OUTPUT = 4_000


@dataclass
class Run:
    answer: Answer | None = None
    seen: set[str] = field(default_factory=set)
    messages: list[dict[str, Any]] = field(default_factory=list)


def _request(messages: list[dict[str, Any]]) -> Request:
    return {
        "model": MODEL,
        "max_tokens": MAX_OUTPUT,
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": EFFORT},
        "cache_control": {"type": "ephemeral"},
        "system": site.description(),
        "tools": [*READ_TOOLS, SUBMIT_TOOL],
        "messages": list(messages),
    }


def diagnose(case: Case, model: Model) -> Run:
    run = Run()
    run.messages = [
        {"role": "user", "content": case.symptom},
        {"role": "system", "content": "Go."},
    ]
    while True:
        reply = model.send(_request(run.messages))
        run.messages.append({"role": "assistant", "content": reply.content})
        calls = [block for block in reply.content if block["type"] == "tool_use"]
        for block in calls:
            if block["name"] == SUBMIT:
                run.answer = parse_answer(block["input"])
                return run
        results = []
        for block in calls:
            result = run_tool(case, block["name"], block["input"])
            run.seen |= result.ids
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block["id"],
                    "content": result.text,
                    "is_error": result.error,
                }
            )
        run.messages.append({"role": "user", "content": results})
