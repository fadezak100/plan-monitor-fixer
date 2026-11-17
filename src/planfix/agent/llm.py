"""Thin Anthropic client wrapper: one structured call, with token and request logging.

Every call appends one JSON line to `log_path` holding the request, the raw response
content, stop reason, and usage, so runs can be audited and token use analyzed. The
response is validated here, after logging, rather than inside the SDK's `parse()` helper,
so an output that fails validation is still logged before the error is raised.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

import anthropic
from anthropic.lib._parse._transform import transform_schema
from pydantic import BaseModel, TypeAdapter, ValidationError

T = TypeVar("T", bound=BaseModel)


class RefusalError(RuntimeError):
    pass


class IncompleteOutputError(RuntimeError):
    pass


class InvalidOutputError(RuntimeError):
    """The output did not validate against the requested schema."""


@dataclass
class Usage:
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int
    cache_read_input_tokens: int

    @classmethod
    def from_response(cls, u) -> Usage:
        return cls(
            u.input_tokens,
            u.output_tokens,
            u.cache_creation_input_tokens or 0,
            u.cache_read_input_tokens or 0,
        )

    @property
    def total(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_creation_input_tokens
            + self.cache_read_input_tokens
        )


class LLM:
    def __init__(
        self,
        model: str,
        effort: str,
        max_tokens: int,
        log_path: Path,
        client: anthropic.Anthropic | None = None,
    ):
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.log_path = log_path
        self.client = client or anthropic.Anthropic()
        self._log_lock = threading.Lock()  # runners call parse() from several threads

    def parse(
        self, system: str, messages: list[dict], output_format: type[T], tag: dict | None = None
    ) -> tuple[T, Usage, list[dict]]:
        """Run one structured-output request. `tag` (task id, run, condition...) is logged.

        Also returns the response content blocks, to be sent back unchanged as the
        assistant turn in a follow-up request (thinking blocks included).
        """
        started = time.time()
        schema = transform_schema(TypeAdapter(output_format).json_schema())
        response = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=messages,
            output_config={
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": schema},
            },
        )
        usage = Usage.from_response(response.usage)
        content = [b.model_dump(mode="json") for b in response.content]
        self._log(
            {
                "tag": tag or {},
                "model": self.model,
                "effort": self.effort,
                "started": started,
                "seconds": round(time.time() - started, 2),
                "system": system,
                "messages": messages,
                "stop_reason": response.stop_reason,
                "content": content,
                "usage": usage.__dict__,
            }
        )
        if response.stop_reason == "refusal":
            raise RefusalError(str(getattr(response, "stop_details", None)))
        if response.stop_reason == "max_tokens":
            raise IncompleteOutputError(f"stop_reason={response.stop_reason}")
        text = "".join(b.text for b in response.content if b.type == "text")
        try:
            return output_format.model_validate_json(text), usage, content
        except ValidationError as e:
            raise InvalidOutputError(str(e)) from e

    def _log(self, record: dict) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self._log_lock, self.log_path.open("a") as f:
            f.write(json.dumps(record) + "\n")
