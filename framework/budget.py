"""Run limits independent of provider and evaluator reference annotations."""
from dataclasses import dataclass, replace
import copy
import hashlib
import time


class BudgetExceeded(RuntimeError):
    pass


@dataclass(frozen=True)
class Limits:
    calls: int = 5                  # shared Planner + Coder + up to 3 repair calls
    tokens: int = 60000             # input + output, including shared work
    output_tokens: int = 4096
    simulator: int = 400            # all candidate executions, including search/rejections
    rounds: int = 3

    def __post_init__(self):
        if min(self.calls, self.tokens, self.output_tokens, self.simulator) <= 0 or self.rounds < 0:
            raise ValueError("budgets must be positive; rounds must be nonnegative")


class BoundedLLM:
    """Count attempts, disable hidden retries, reserve conservative input space.

    UTF-8 byte length + 256 is a conservative input-token estimate for these text
    prompts, not a provider tokenizer. Actual usage is checked on every response.
    A failed call consumes its full reservation since server usage is unknown.
    """
    def __init__(self, client, limits=Limits(), calls=None, journal=None):
        self.client, self.limits = client, limits
        self.calls = copy.deepcopy(calls or [])
        self.journal = journal

    @property
    def name(self):
        return self.client.name

    @property
    def charged_tokens(self):
        return sum(c["charged_tokens"] for c in self.calls)

    def __call__(self, system, user):
        if len(self.calls) >= self.limits.calls:
            raise BudgetExceeded("llm_call_budget")
        input_reserve = len(system.encode("utf-8")) + len(user.encode("utf-8")) + 256
        remaining = self.limits.tokens - self.charged_tokens
        output_cap = min(self.limits.output_tokens, remaining - input_reserve)
        if output_cap < 256:
            raise BudgetExceeded("llm_token_budget")
        call = {"attempt": len(self.calls) + 1, "prompt_sha256": hashlib.sha256((system+'\0'+user).encode()).hexdigest(),
                "input_reserve": input_reserve, "output_cap": output_cap,
                "charged_tokens": input_reserve + output_cap, "status": "started"}
        self.calls.append(call)
        started = time.monotonic()
        try:
            reply = replace(self.client, max_tokens=output_cap, retries=0)(system, user)
            call.update(status="ok", input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
                        model=reply.model, finish_reason=reply.finish_reason,
                        charged_tokens=reply.input_tokens + reply.output_tokens)
            if reply.input_tokens + reply.output_tokens <= 0:
                call.update(status="missing_usage", charged_tokens=input_reserve + output_cap)
                raise BudgetExceeded("missing_provider_usage")
            if self.charged_tokens > self.limits.tokens or reply.output_tokens > output_cap:
                call["status"] = "provider_budget_overrun"
                raise BudgetExceeded("provider_budget_overrun")
            return reply
        except BudgetExceeded:
            raise
        except Exception as exc:
            # Do not serialize HTTP bodies: they can echo private prompts or credentials.
            call.update(status="api_error", error_type=type(exc).__name__)
            raise BudgetExceeded("api_error:" + type(exc).__name__) from None
        finally:
            call["seconds"] = round(time.monotonic() - started, 3)
            if self.journal:
                self.journal({"call": copy.deepcopy(call), "system": system, "user": user,
                              "reply": reply.text if 'reply' in locals() else None})
