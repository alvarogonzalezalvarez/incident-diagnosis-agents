"""What the loop needs from a model, and a scripted one for the tests and the free command."""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

from incident_lab.money import Usage

Request = dict[str, Any]  # the arguments of `messages.create`


@dataclass(frozen=True)
class Reply:
    content: list[dict[str, Any]]  # the blocks as they came, to send them back unchanged
    stop_reason: str | None
    usage: Usage
    id: str = ""


class InfrastructureError(Exception):
    """A network failure, a rate limit or a server error: not a fault of the agent."""

    def __init__(self, message: str, *, billed: bool) -> None:
        super().__init__(message)
        self.billed = billed  # whether the provider may have charged for the request


class Model(Protocol):
    def count(self, request: Request) -> int:
        """The tokens of the prompt, before sending it."""
        ...

    def send(self, request: Request) -> Reply: ...


Step = Reply | Exception | Callable[[Request], Reply]


@dataclass
class ScriptedModel:
    """Plays a list of replies and keeps what it was sent. It costs nothing and uses no network."""

    script: Iterable[Step]
    requests: list[Request] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._steps = iter(self.script)

    def count(self, request: Request) -> int:
        prompt = {key: request[key] for key in ("system", "tools", "messages")}
        return len(json.dumps(prompt, ensure_ascii=False).encode()) // 3

    def send(self, request: Request) -> Reply:
        self.requests.append(request)
        step = next(self._steps)
        if isinstance(step, Exception):
            raise step
        return step if isinstance(step, Reply) else step(request)


def call(name: str, arguments: dict[str, Any], call_id: str) -> dict[str, Any]:
    """A tool call as the provider writes it."""
    return {"type": "tool_use", "id": call_id, "name": name, "input": arguments}
