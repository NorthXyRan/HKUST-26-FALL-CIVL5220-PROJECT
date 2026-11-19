"""LLM access: one tiny interface, two HTTP providers, and a ledger of every call.

    llm = make_llm("openai:gpt-4.1")          # or "anthropic:claude-sonnet-5-5"
    reply = llm("system prompt", "user message")

No SDKs: plain HTTPS via urllib (same approach as pipeline/pdf2json.py). Keys come from
OPENAI_API_KEY / ANTHROPIC_API_KEY (put them in .env, which git ignores).
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass
class Reply:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    finish_reason: str = ""


@dataclass
class Ledger:
    """Successful LLM replies by role; BoundedLLM separately accounts for all attempts."""
    calls: list[dict] = field(default_factory=list)

    def add(self, role: str, reply: Reply) -> None:
        self.calls.append({"role": role, "model": reply.model, "in": reply.input_tokens,
                           "out": reply.output_tokens, "s": round(reply.seconds, 2)})

    @property
    def n(self) -> int:
        return len(self.calls)

    @property
    def tokens(self) -> int:
        return sum(c["in"] + c["out"] for c in self.calls)

    def summary(self) -> dict:
        roles: dict[str, int] = {}
        for c in self.calls:
            roles[c["role"]] = roles.get(c["role"], 0) + 1
        return {"llm_calls": self.n, "tokens": self.tokens, "by_role": roles,
                "seconds": round(sum(c["s"] for c in self.calls), 1)}


class LLM(Protocol):
    name: str

    def __call__(self, system: str, user: str) -> Reply: ...


def load_dotenv(path: str | Path = ".env") -> None:
    """Minimal .env loader (KEY=VALUE lines); existing environment variables win."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def _post(url: str, headers: dict, payload: dict, timeout: float, retries: int) -> dict:
    data = json.dumps(payload).encode()
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers={**headers, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")[:500]
            if exc.code in (408, 409, 429, 500, 502, 503, 504, 529) and attempt < retries:
                time.sleep(min(30, 2 ** (attempt + 1)))
                continue
            raise RuntimeError(f"HTTP {exc.code} from {url}: {body}") from None
        except (urllib.error.URLError, TimeoutError):
            if attempt == retries:
                raise
            time.sleep(min(30, 2 ** (attempt + 1)))
    raise RuntimeError("unreachable")


@dataclass
class OpenAIChat:
    model: str = "gpt-4.1"
    temperature: float = 0.0
    max_tokens: int = 4096
    timeout: float = 180
    retries: int = 3
    api_url: str = "https://api.openai.com/v1/chat/completions"
    key_env: str = "OPENAI_API_KEY"
    provider: str = "openai"
    extra_body: dict = field(default_factory=dict)

    @property
    def name(self) -> str:
        return f"{self.provider}:{self.model}"

    def __call__(self, system: str, user: str) -> Reply:
        key = os.environ.get(self.key_env) or _missing(self.key_env)
        t = time.time()
        out = _post(self.api_url, {"Authorization": f"Bearer {key}"},
                    {"model": self.model, "temperature": self.temperature, "max_tokens": self.max_tokens,
                     "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}], **self.extra_body},
                    self.timeout, self.retries)
        usage = out.get("usage", {})
        return Reply(out["choices"][0]["message"]["content"] or "", f"{self.provider}:{out.get('model', self.model)}",
                     usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), time.time() - t,
                     out["choices"][0].get("finish_reason", ""))


@dataclass
class AnthropicMessages:
    model: str = "claude-sonnet-5-5"
    temperature: float = 0.0
    max_tokens: int = 4096
    timeout: float = 180
    retries: int = 3

    @property
    def name(self) -> str:
        return f"anthropic:{self.model}"

    def __call__(self, system: str, user: str) -> Reply:
        key = os.environ.get("ANTHROPIC_API_KEY") or _missing("ANTHROPIC_API_KEY")
        t = time.time()
        out = _post("https://api.anthropic.com/v1/messages",
                    {"x-api-key": key, "anthropic-version": "2023-06-01"},
                    {"model": self.model, "max_tokens": self.max_tokens, "temperature": self.temperature,
                     "system": system, "messages": [{"role": "user", "content": user}]},
                    self.timeout, self.retries)
        text = "".join(b.get("text", "") for b in out.get("content", []) if b.get("type") == "text")
        usage = out.get("usage", {})
        return Reply(text, self.name, usage.get("input_tokens", 0), usage.get("output_tokens", 0), time.time() - t,
                     out.get("stop_reason", ""))


def _missing(var: str):
    raise RuntimeError(f"{var} is not set. Put it in .env (git-ignored) or export it.")


def make_llm(spec: str) -> LLM:
    """"openai:gpt-4.1", "anthropic:claude-sonnet-5-5", or a bare model name (provider guessed)."""
    provider, _, model = spec.partition(":")
    if not model:
        provider, model = ("anthropic" if spec.startswith("claude") else "openai"), spec
    if provider not in ("openai", "anthropic", "deepseek"):
        raise ValueError(f"unknown provider {provider!r}")
    key = {"openai":"OPENAI_API_KEY", "anthropic":"ANTHROPIC_API_KEY", "deepseek":"DEEPSEEK_API_KEY"}[provider]
    if not os.environ.get(key):
        _missing(key)                     # fail fast, before any record is processed
    if provider == "deepseek":
        return OpenAIChat(model, api_url="https://api.deepseek.com/chat/completions", key_env=key,
                          provider=provider, extra_body={"thinking":{"type":"disabled"}})
    return OpenAIChat(model) if provider == "openai" else AnthropicMessages(model)
