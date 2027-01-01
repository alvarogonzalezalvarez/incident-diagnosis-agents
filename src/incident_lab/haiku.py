"""The real model: Claude Haiku 5.5 through the official SDK. Only a paid command builds it."""

from typing import Any

import anthropic
import httpx2
from opentelemetry.trace import TracerProvider

from incident_lab.model import InfrastructureError, Reply, Request
from incident_lab.money import Usage


def with_margin(estimate: int) -> int:
    """The provider says that its count can differ a little from what it charges."""
    return estimate + estimate // 50 + 50


class HaikuModel:
    def __init__(
        self,
        api_key: str,
        tracer_provider: TracerProvider | None = None,
        http_client: httpx2.Client | None = None,
    ) -> None:
        self._client = anthropic.Anthropic(
            api_key=api_key,
            base_url="https://api.anthropic.com",  # never one from the environment
            max_retries=0,  # we count each error, and we repeat the whole run
            timeout=120,
            open_telemetry={
                "tracer_provider": tracer_provider,
                "traces": {"content_mode": "metadata_only"},
            }
            if tracer_provider
            else False,
            http_client=http_client,
        )

    def count(self, request: Request) -> int:
        """Free of charge, and it is not one of the requests that the run may send."""
        prompt = {k: v for k, v in request.items() if k not in ("max_tokens", "cache_control")}
        return with_margin(self._call(self._client.messages.count_tokens, prompt).input_tokens)

    def send(self, request: Request) -> Reply:
        message = self._call(self._client.messages.create, request)
        usage = message.usage
        return Reply(
            content=message.to_dict()["content"],
            stop_reason=message.stop_reason,
            usage=Usage(
                input=usage.input_tokens,
                output=usage.output_tokens,
                cache_write=usage.cache_creation_input_tokens or 0,
                cache_read=usage.cache_read_input_tokens or 0,
            ),
            id=message.id,
        )

    def _call(self, method: Any, arguments: dict[str, Any]) -> Any:
        try:
            return method(**arguments)
        except anthropic.RateLimitError as error:
            raise InfrastructureError("rate limit", billed=False) from error
        except anthropic.InternalServerError as error:
            # Probably free, but nobody confirms it: the ledger keeps the worst case.
            raise InfrastructureError(f"server error {error.status_code}", billed=True) from error
        except anthropic.APIConnectionError as error:
            raise InfrastructureError("network failure", billed=True) from error
