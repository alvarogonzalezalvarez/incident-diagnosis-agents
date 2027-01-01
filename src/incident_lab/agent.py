"""Variant A: one agent with the five read tools, and the loop that drives it.

Each turn of the loop sends the whole conversation, gets a reply, runs the tools that the reply asks
for, and adds their results. Before each request the loop also checks that one more step still
leaves room for a last request to answer.
"""

from dataclasses import dataclass, field
from typing import Any, Literal

from opentelemetry.trace import NoOpTracer, Tracer

from incident_lab import site
from incident_lab.case import Answer, Case, InvalidAnswer, parse_answer
from incident_lab.model import InfrastructureError, Model, Reply, Request
from incident_lab.money import USD, Ledger, Usage, cost, worst_case
from incident_lab.tools import MAX_RESULT_BYTES, READ_TOOLS, SUBMIT, SUBMIT_TOOL, run_tool

MODEL = "claude-haiku-5-5"
EFFORT = "medium"

MAX_CALLS = 4  # read tools that run in one turn
# The most that the results of a turn and the notice can add to the prompt. A token is never shorter
# than one byte, so the bytes of the results are a safe bound; the rest is for the notice.
TURN_TOKENS = MAX_CALLS * MAX_RESULT_BYTES + 500

INSTRUCTIONS = f"""\
You are the person on call for the website described below. You receive the symptom that someone \
reported. Find out whether there is an incident and, if there is one, its cause or causes.

- Investigate with the read tools. You can call up to {MAX_CALLS} in one turn, and you get all \
their results together.
- Every line that a tool returns starts with an id. Cite as evidence the ids of the lines that \
support each cause.
- When you know the answer, call `{SUBMIT}` once. Only that call counts as an answer.
- After each step the program tells you what you have left. When another step does not fit, it \
asks you to answer with what you know.

"""

NO_TRACER = NoOpTracer()

Outcome = Literal[
    "answered",
    "no_answer",  # the last request brought no answer
    "output_cut",  # a response reached the limit of output tokens
    "refusal",
    "invalid_answer",
    "infrastructure_error",
]
LimitName = Literal["money", "requests", "prompt"]


@dataclass(frozen=True)
class Limits:
    ceiling: int = 15_000_000  # nanodollars per run; provisional, section 8 of the protocol
    requests: int = 12
    prompt: int = 95_000  # tokens; the price goes up at 100,000
    output: int = 4_000  # tokens per response, thinking included


DEFAULT_LIMITS = Limits()


@dataclass
class Run:
    """What happened in one run. The judge gets only `answer` and `seen`."""

    outcome: Outcome = "no_answer"
    limit: LimitName | None = None  # the limit that forced the last request
    answer: Answer | None = None
    seen: set[str] = field(default_factory=set)  # ids that the tools returned
    messages: list[dict[str, Any]] = field(default_factory=list)
    replies: list[Reply] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    cost: int = 0  # as the ledger counts it
    needed: int = 0  # the needed ceiling, section 8 of the protocol
    requests: int = 0
    tool_calls: int = 0


def build_request(messages: list[dict[str, Any]], limits: Limits) -> Request:
    """Only `messages` changes during a run, and it only grows: the cache and the thinking blocks
    are valid only while everything before them stays the same."""
    return {
        "model": MODEL,
        "max_tokens": limits.output,
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": EFFORT},
        "cache_control": {"type": "ephemeral"},
        "system": INSTRUCTIONS + site.description(),
        "tools": [*READ_TOOLS, SUBMIT_TOOL],
        "messages": messages,
    }


def _money(nanodollars: int) -> str:
    """Rounded down to four decimals, so that it never promises money that is not there."""
    return f"${nanodollars * 10_000 // USD / 10_000:.4f}"


def notice(run: Run, limits: Limits, last: LimitName | None = None) -> dict[str, Any]:
    """What the agent has left. It is a system message, so that nobody takes it for site data."""
    previous = run.replies[-1].usage if run.replies else Usage()
    text = (
        "From the program that runs this investigation: you have left "
        f"{_money(limits.ceiling - run.cost)} of {_money(limits.ceiling)}, "
        f"{limits.requests - run.requests} of {limits.requests} requests, and "
        f"{limits.prompt - previous.prompt - previous.output:,} of {limits.prompt:,} tokens of "
        f"prompt. Each response can write up to {limits.output:,} tokens, thinking included."
    )
    if last:
        text += (
            f" This is your last request, because of the limit of {last}. Call `{SUBMIT}` now with "
            "what you know: no other tool will run."
        )
    return {"role": "system", "content": text}


def diagnose(
    case: Case,
    model: Model,
    ledger: Ledger,
    limits: Limits = DEFAULT_LIMITS,
    tracer: Tracer = NO_TRACER,
    name: str = "",
) -> Run:
    run = Run(messages=[{"role": "user", "content": case.symptom}])
    with tracer.start_as_current_span("agent") as span:
        try:
            _loop(case, model, ledger, limits, tracer, name, run)
        except InfrastructureError as error:
            run.outcome = "infrastructure_error"
            span.record_exception(error)
        span.set_attributes({"lab.outcome": run.outcome, "lab.limit": run.limit or "none"})
    return run


def _loop(
    case: Case,
    model: Model,
    ledger: Ledger,
    limits: Limits,
    tracer: Tracer,
    name: str,
    run: Run,
) -> None:
    while True:
        request = build_request([*run.messages, notice(run, limits)], limits)
        prompt = model.count(request)
        run.limit = _limit_reached(run, prompt, limits, ledger)
        if run.limit:
            request = build_request([*run.messages, notice(run, limits, run.limit)], limits)
            prompt = model.count(request)
            if not _fits(run, prompt, limits, ledger):
                return  # not even the last request can be paid
        run.messages = request["messages"]

        reply = _send(model, request, worst_case(prompt, limits.output), ledger, name, run)
        run.messages = [*run.messages, {"role": "assistant", "content": reply.content}]

        calls = [block for block in reply.content if block["type"] == "tool_use"]
        if _finished(run, reply, calls):
            return
        results = [_run_call(case, tracer, run, i, block) for i, block in enumerate(calls)]
        run.messages = [*run.messages, {"role": "user", "content": results}]


def _limit_reached(run: Run, prompt: int, limits: Limits, ledger: Ledger) -> LimitName | None:
    """Whether this request has to be the last one. Also keeps the needed ceiling."""
    this = worst_case(prompt, limits.output)
    if run.requests + 1 >= limits.requests:
        run.needed = max(run.needed, run.cost + this)
        return "requests"
    last_prompt = prompt + limits.output + TURN_TOKENS
    both = this + worst_case(last_prompt, limits.output)
    run.needed = max(run.needed, run.cost + both)
    if last_prompt > limits.prompt:
        return "prompt"
    if run.cost + both > limits.ceiling or both > ledger.spendable:
        return "money"
    return None


def _fits(run: Run, prompt: int, limits: Limits, ledger: Ledger) -> bool:
    this = worst_case(prompt, limits.output)
    return (
        prompt <= limits.prompt
        and run.cost + this <= limits.ceiling
        and this <= ledger.spendable
        and run.requests < limits.requests
    )


def _send(model: Model, request: Request, worst: int, ledger: Ledger, name: str, run: Run) -> Reply:
    """Count the request at its worst case, send it, and then write what it really cost."""
    before = run.cost
    number = ledger.reserve(worst, name)
    run.requests += 1
    run.cost = before + worst
    try:
        reply = model.send(request)
    except InfrastructureError as error:
        if not error.billed:
            ledger.settle(number, 0)
            run.cost = before
        raise
    ledger.settle(number, cost(reply.usage))
    run.cost = before + cost(reply.usage)
    run.usage += reply.usage
    run.replies.append(reply)
    return reply


def _finished(run: Run, reply: Reply, calls: list[dict[str, Any]]) -> bool:
    """Whether the run ends with this reply, and how."""
    answers = [block for block in calls if block["name"] == SUBMIT]
    if reply.stop_reason == "refusal":
        run.outcome = "refusal"
    elif reply.stop_reason in ("max_tokens", "model_context_window_exceeded"):
        run.outcome = "output_cut"
    elif reply.stop_reason == "schema_enforcement_failed" or len(answers) > 1:
        run.outcome = "invalid_answer"
    elif answers:
        try:
            run.answer = parse_answer(answers[0]["input"])
            run.outcome = "answered"
        except InvalidAnswer:
            run.outcome = "invalid_answer"
    elif run.limit:
        run.outcome = "no_answer"
    elif not calls:
        run.outcome = "invalid_answer"  # it stopped with a text instead of the answer
    else:
        return False
    return True


def _run_call(
    case: Case, tracer: Tracer, run: Run, position: int, block: dict[str, Any]
) -> dict[str, Any]:
    if position >= MAX_CALLS:
        text, error = f"Not run: {MAX_CALLS} calls per turn.", True
    else:
        with tracer.start_as_current_span(f"tool {block['name']}") as span:
            result = run_tool(case, block["name"], block["input"])
            span.set_attributes({"lab.lines": len(result.ids), "lab.tool_error": result.error})
        run.seen |= result.ids
        run.tool_calls += 1
        text, error = result.text, result.error
    return {
        "type": "tool_result",
        "tool_use_id": block["id"],
        "content": text,
        "is_error": error,
    }
