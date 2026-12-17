"""A stand-in LLM for tests and offline development. Never calls the network."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel


@dataclass
class FakeLLM:
    """Returns `reply` (or `reply(system, user)`) and records every call."""

    reply: BaseModel | Callable[[str, str], BaseModel] | Exception
    name: str = "fake"
    calls: list[dict[str, Any]] = field(default_factory=list)

    def structured(self, *, system: str, user: str, output: type[BaseModel]) -> Any:
        self.calls.append({"system": system, "user": user, "output": output})
        if isinstance(self.reply, Exception):
            raise self.reply
        result = self.reply(system, user) if callable(self.reply) else self.reply
        assert isinstance(result, output), f"fake reply is {type(result)}, wanted {output}"
        return result
