"""LLM provider interface (#6).

The rest of the code depends only on `LLM.structured`: give it instructions, an input and a
Pydantic model, get back a validated instance of that model. Tests use a fake; the real
implementation calls Claude through the official Anthropic SDK with structured outputs, so
the answer always parses into the model or the call fails loudly.

Credentials: the SDK finds them itself (ANTHROPIC_API_KEY, or an `ant auth login` profile).
For local dev, a key in backend/.env (gitignored) is also read, on every call, so it can be
added without restarting the server.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol, TypeVar

import anthropic
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

MODEL = "claude-opus-5-5"

# One call may take up to about a minute (analysis 20-31 s, draft 11-19 s on the gold set).
# The timeout stops a stuck call well before Cloud Run's 300 s request limit, and the SDK
# retries 429, 5xx and dropped connections with exponential backoff before giving up.
TIMEOUT_S = 150.0
MAX_RETRIES = 2

# List prices, USD per million tokens (input, output, cache read).
PRICE = {"claude-opus-5-5": (4.0, 20.0, 0.4)}


def cost_usd(usage: list[dict]) -> float:
    """Estimated cost of these calls at list price (no content is involved)."""
    total = 0.0
    for u in usage:
        pin, pout, pcache = PRICE.get(u.get("model", MODEL), PRICE[MODEL])
        total += (u["input"] * pin + u["output"] * pout
                  + u.get("cache_read", 0) * pcache) / 1e6
    return round(total, 4)
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"  # backend/.env

SETUP_HELP = (
    "The AI is not set up on this computer yet. Either sign in with `ant auth login`, "
    "or put ANTHROPIC_API_KEY=<your key> in backend/.env (that file is never committed). "
    "No restart needed."
)


class LLMError(RuntimeError):
    code = "llm_error"


class LLMNotConfigured(LLMError):
    code = "not_configured"


class LLMRefused(LLMError):
    code = "refused"


class LLM(Protocol):
    name: str

    def structured(self, *, system: str, user: str, output: type[T]) -> T: ...


def _load_env_file(path: Path = ENV_FILE) -> None:
    """Read ANTHROPIC_* lines from backend/.env into the environment, without overriding."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key.startswith("ANTHROPIC_") and key not in os.environ:
            os.environ[key] = value.strip().strip('"').strip("'")


def _profile_dirs() -> list[Path]:
    dirs = [Path.home() / ".config" / "anthropic"]
    if os.environ.get("APPDATA"):
        dirs.append(Path(os.environ["APPDATA"]) / "Anthropic")
    return dirs


def ai_configured() -> bool:
    """Best guess, without a network call or reading any secret, whether credentials exist."""
    _load_env_file()
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return any((d / "credentials").exists() for d in _profile_dirs())


class ClaudeLLM:
    """Claude Opus 5.5 with structured outputs.

    - effort: "medium" by default. On the synthetic FIR, medium gave the same points and
      section verdicts as high in 28 s instead of 37 s (one sample each; re-check on the gold
      set, #14). Callers can pass effort="high".
    - Server-side fallback ("default"): if a request is declined by a safety classifier
      (possible with crime narratives), the API reruns it on a fallback model in the same call.
    """

    name = MODEL

    def __init__(self, client: anthropic.Anthropic | None = None, effort: str = "medium"):
        self._client = client
        self.effort = effort
        self.usage: list[dict] = []  # one entry per call: model and token counts (no content)

    def structured(self, *, system: str, user: str, output: type[T]) -> T:
        _load_env_file()
        try:
            client = self._client or anthropic.Anthropic(timeout=TIMEOUT_S,
                                                         max_retries=MAX_RETRIES)
            response = client.beta.messages.parse(
                model=MODEL,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                output_config={"effort": self.effort},
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=output,
            )
        except TypeError as e:  # raised before any request when no credentials are found
            if "authentication" in str(e).lower():
                raise LLMNotConfigured(SETUP_HELP) from e
            raise
        except anthropic.AuthenticationError as e:
            raise LLMNotConfigured("The API key was rejected. " + SETUP_HELP) from e
        except anthropic.PermissionDeniedError as e:
            raise LLMError("The API key does not have access to this model.") from e
        except anthropic.RateLimitError as e:
            raise LLMError("The AI service is busy. Please try again in a minute.") from e
        except anthropic.APITimeoutError as e:  # a subclass of APIConnectionError: first
            raise LLMError("The AI took too long to answer. Please try again.") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Could not reach the AI service. Check the internet connection.") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"The AI service returned an error ({e.status_code}).") from e

        u = response.usage
        self.usage.append({
            "model": getattr(response, "model", MODEL),
            "input": u.input_tokens,
            "output": u.output_tokens,
            "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
        })
        if response.stop_reason == "refusal":
            raise LLMRefused("The AI declined to analyse this document.")
        if response.stop_reason == "max_tokens":
            raise LLMError("The AI's answer was cut off. Please try again.")
        if response.parsed_output is None:
            raise LLMError("The AI's answer could not be read.")
        return response.parsed_output
