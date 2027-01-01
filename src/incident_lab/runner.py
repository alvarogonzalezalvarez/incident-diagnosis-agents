"""Runs the agent on a case, judges it, and leaves a trace, a transcript and a result."""

import json
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

from incident_lab.agent import EFFORT, MODEL, Limits, Run, build_request, diagnose
from incident_lab.case import Case
from incident_lab.judge import judge
from incident_lab.model import Model
from incident_lab.money import Ledger, dollars

REPEATS = 3  # of a run that ended with an infrastructure error
SECONDS_BEFORE_REPEATING = 30

MakeModel = Callable[[TracerProvider], Model]
Result = dict[str, Any]


class ExperimentStopped(Exception):
    """Something that only a person can decide."""


class FileExporter(SpanExporter):
    """One line of JSON per span. The official file exporter is still a beta."""

    def __init__(self, path: Path) -> None:
        self._file = path.open("w")

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        for span in spans:
            self._file.write(span.to_json(indent=None) + "\n")
        self._file.flush()
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        self._file.close()


def run_case(
    case: Case,
    make_model: MakeModel,
    ledger: Ledger,
    limits: Limits,
    folder: Path,
    attempt: int = 1,
) -> Result:
    """One run of variant A on one case. Everything that it leaves goes into `folder`."""
    folder.mkdir(parents=True)
    provider = TracerProvider(resource=Resource.create({"service.name": "incident-lab"}))
    provider.add_span_processor(SimpleSpanProcessor(FileExporter(folder / "trace.jsonl")))
    tracer = provider.get_tracer("incident_lab")
    started = time.monotonic()
    try:
        with tracer.start_as_current_span("run") as span:
            span.set_attributes({"lab.case": case.name, "lab.variant": "A", "lab.attempt": attempt})
            run = diagnose(case, make_model(provider), ledger, limits, tracer, folder.name)
    finally:
        provider.shutdown()
    result = _result(case, run, limits, attempt, time.monotonic() - started)
    _write(folder / "transcript.json", _transcript(run, limits))
    _write(folder / "result.json", result)
    return result


def run_with_repeats(
    case: Case,
    make_model: MakeModel,
    ledger: Ledger,
    limits: Limits,
    folder: Path,
    allowance: int,
    wait: Callable[[float], None] = time.sleep,
) -> list[Result]:
    """Repeat the whole run after an infrastructure error. The last result is the one that counts.

    `allowance` is the money that this run and its repetitions can spend together.
    """
    before = ledger.spent
    results: list[Result] = []
    for attempt in range(1, REPEATS + 2):
        if ledger.spent - before + limits.ceiling > allowance:
            raise ExperimentStopped("another run does not fit in the worst case that was announced")
        if results:
            wait(SECONDS_BEFORE_REPEATING)
        attempt_folder = folder / f"{case.name}-{attempt}"
        results.append(run_case(case, make_model, ledger, limits, attempt_folder, attempt))
        if results[-1]["outcome"] != "infrastructure_error":
            return results
    raise ExperimentStopped(f"{case.name} failed {len(results)} times because of the provider")


def _result(case: Case, run: Run, limits: Limits, attempt: int, seconds: float) -> Result:
    verdict = judge(run.answer, case, run.seen)
    answer = run.answer and {
        "incident": run.answer.incident,
        "causes": [asdict(cause) for cause in run.answer.causes],
        "evidence": sorted(run.answer.evidence),
    }
    return {
        "case": case.name,
        "variant": "A",
        "attempt": attempt,
        "model": MODEL,
        "effort": EFFORT,
        "outcome": run.outcome,
        "limit": run.limit,
        "answer": answer,
        "correct": verdict.correct,
        "evidence_right": verdict.evidence_right,
        "ids_seen": sorted(run.seen),
        "tokens": asdict(run.usage),
        "requests": run.requests,
        "tool_calls": run.tool_calls,
        "cost_usd": dollars(run.cost),
        "needed_ceiling_usd": dollars(run.needed),
        "ceiling_usd": dollars(limits.ceiling),
        "seconds": round(seconds, 3),
    }


def _transcript(run: Run, limits: Limits) -> dict[str, Any]:
    request = build_request([], limits)
    del request["messages"]
    replies = [
        {"id": reply.id, "stop_reason": reply.stop_reason, "usage": asdict(reply.usage)}
        for reply in run.replies
    ]
    return {"request": request, "messages": run.messages, "replies": replies}


def _write(path: Path, content: dict[str, Any]) -> None:
    path.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n")
