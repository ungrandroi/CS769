"""One allowlisted OpenRouter transport with explicit retries and spend accounting."""

from __future__ import annotations

import fcntl
import json
import math
import os
import re
import time
import uuid
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path

from openai import OpenAI

BASE_URL = "https://openrouter.ai/api/v1"
MODELS = {
    "muse": "meta/muse-glimmer-30b",
    "qwen": "qwen/qwen3.8-27b",
    "gemini": "google/gemini-3-flash-preview",
    "claude": "anthropic/claude-sonnet-4.5",
}
PRICES_PER_MILLION = {
    "muse": (0.30, 1.20), "qwen": (0.035, 1.50),
    "gemini": (0.50, 3.00), "claude": (3.00, 15.00),
}
TRANSPORT_OPTIONS = {
    'claude': {'min_interval_seconds': 3.5, 'cache_control': {'type': 'ephemeral'}},
}


class BudgetExceeded(RuntimeError):
    pass


def redact(value):
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if not isinstance(value, str):
        return value
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if key:
        value = value.replace(key, "[REDACTED]")
    return re.sub(r"sk-or-v1-[A-Za-z0-9._-]+", "[REDACTED]", value)


def estimate_cost(alias, input_tokens, output_tokens):
    a, b = PRICES_PER_MILLION[alias]
    return (input_tokens * a + output_tokens * b) / 1_000_000


def input_tokens(messages, tools):
    payload = json.dumps({"messages": messages, "tools": tools or []}, ensure_ascii=False,
                         sort_keys=True, separators=(",", ":"))
    try:
        import tiktoken
        return len(tiktoken.get_encoding("o200k_base").encode(payload)), "o200k_base_proxy"
    except ImportError:
        return len(payload.encode("utf-8")), "utf8_bytes_conservative_proxy"


def pace_request(alias, budget_path, interval):
    if not interval:
        return 0.0
    directory = (Path(budget_path).parent if budget_path else Path(__file__).resolve().parent / 'results') / 'rate_limits'
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / f'{alias}.json'
    with path.with_suffix('.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = json.loads(path.read_text()).get('last_started_at', 0) if path.exists() else 0
        now = time.time()
        scheduled = max(now, previous + interval)
        delay = max(0.0, scheduled - now)
        if delay > 45:
            raise RuntimeError('Request pacing queue exceeds the bounded wait budget')
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'last_started_at': scheduled, 'min_interval_seconds': interval}) + '\n')
        temporary.chmod(0o600)
        temporary.replace(path)
    if delay:
        time.sleep(delay)
    return delay


class SpendBudget:
    """Reserve before sending. Interrupted calls keep their reservation on disk."""

    def __init__(self, path, limit):
        self.path, self.limit = Path(path), float(limit)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    @contextmanager
    def locked(self):
        with self.path.with_suffix(".lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = json.loads(self.path.read_text()) if self.path.exists() else {
                "spent_usd": 0.0, "pending": {}, "completed_attempts": 0, "uncertain_attempts": []}
            yield state
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(state, indent=2) + "\n")
            temporary.chmod(0o600)
            temporary.replace(self.path)

    def reserve(self, amount):
        request_id = uuid.uuid4().hex
        with self.locked() as state:
            committed = state["spent_usd"] + sum(state["pending"].values())
            if committed + amount > self.limit:
                raise BudgetExceeded(f"Spend guard: ${committed:.4f} committed; next reservation "
                                     f"${amount:.4f} exceeds ${self.limit:.2f} limit")
            state["pending"][request_id] = amount
        return request_id

    def settle(self, request_id, actual_cost, uncertain=False):
        with self.locked() as state:
            reserved = state["pending"].pop(request_id)
            state["spent_usd"] += reserved if actual_cost is None else actual_cost
            state["completed_attempts"] += 1
            if uncertain:
                state["uncertain_attempts"].append(request_id)


def call_model(alias, prompt, **kwargs):
    """prompt is text or an ordered message list; never route to other model IDs.

    Optional local controls: _budget_path, _budget_usd, _max_input_tokens.
    All network credentials are read exclusively from OPENROUTER_API_KEY.
    """
    if alias not in MODELS:
        raise ValueError("Unknown model alias")
    if not os.environ.get("OPENROUTER_API_KEY"):
        raise RuntimeError('export OPENROUTER_API_KEY="sk-or-v1-..."')
    budget_path = kwargs.pop("_budget_path", None)
    budget_usd = kwargs.pop("_budget_usd", 50)
    max_input = kwargs.pop("_max_input_tokens", 50000)
    allowed = {"max_tokens", "temperature", "tools", "tool_choice", "seed", "parallel_tool_calls"}
    if set(kwargs) - allowed:
        raise ValueError("Unsupported request parameters: " + ", ".join(sorted(set(kwargs) - allowed)))
    params = {"max_tokens": 64, "temperature": 0, **kwargs}
    transport_options = deepcopy(TRANSPORT_OPTIONS.get(alias, {}))
    cache_control = transport_options.get('cache_control')
    request_options = {'extra_body': {'cache_control': cache_control}} if cache_control else {}
    if not isinstance(params["max_tokens"], int) or params["max_tokens"] < 1:
        raise ValueError("max_tokens must be a positive integer")
    messages = [{"role": "user", "content": prompt}] if isinstance(prompt, str) else deepcopy(prompt)
    count, counting_method = input_tokens(messages, params.get("tools"))
    if count > max_input:
        raise ValueError(f"Input proxy {count} exceeds {max_input}; preprocess explicitly before sending")
    budget = SpendBudget(budget_path, budget_usd) if budget_path else None
    # Conservative reservation also covers the observed Qwen price discrepancy.
    reservation = estimate_cost(alias, math.ceil(count * 4 + 512), params["max_tokens"] * 2)
    result = {"model": MODELS[alias], "alias": alias, "input": deepcopy(prompt),
              "tools": deepcopy(params.get("tools", [])), "output": None, "usage": None,
              "success": False, "api_calls": 0, "attempts": [], "http_status": None,
              "error": None, "estimated_input_tokens": count, "input_counting_method": counting_method,
              "estimated_cost_usd": None, "api_reported_cost_usd": None,
              "transport_options": transport_options,
              "generation_parameters": {k: v for k, v in params.items() if k != "tools"}}
    rate_retries = 0
    with OpenAI(api_key=os.environ["OPENROUTER_API_KEY"], base_url=BASE_URL,
                max_retries=0, timeout=45) as client:
        while True:
            paced_wait = pace_request(alias, budget_path, transport_options.get('min_interval_seconds', 0))
            reservation_id = budget.reserve(reservation) if budget else None
            result["api_calls"] += 1
            attempt = {"number": result["api_calls"], "temperature": params.get("temperature")}
            if transport_options:
                attempt.update(paced_wait_seconds=paced_wait, cache_control=deepcopy(cache_control))
            result["attempts"].append(attempt)
            try:
                response = client.chat.completions.create(model=MODELS[alias], messages=messages, **params, **request_options)
            except Exception as exc:
                status = getattr(exc, "status_code", None)
                message = redact(str(exc))
                # Validation/auth failures have no generation usage. Other failed calls
                # keep their conservative cost until provider evidence can settle it.
                known_rejection = status in (400, 401, 402, 403, 404, 422, 429)
                if budget:
                    budget.settle(reservation_id, 0.0 if known_rejection else None,
                                  uncertain=not known_rejection)
                attempt.update(http_status=status, error=message)
                result.update(http_status=status, error=message)
                if status in (401, 402, 403, 404):
                    return redact(result)
                if status == 429:
                    if rate_retries >= 3:
                        return redact(result)
                    delay = 2 ** rate_retries
                    headers = getattr(getattr(exc, "response", None), "headers", {})
                    try:
                        delay = max(delay, float(headers.get("retry-after", "0")))
                    except (TypeError, ValueError):
                        pass
                    if delay > 45:
                        result["error"] += " (Retry-After exceeds test wait budget.)"
                        return redact(result)
                    rate_retries += 1
                    attempt["retry_after_seconds"] = delay
                    time.sleep(delay)
                    continue
                if "temperature" in params:
                    params.pop("temperature")
                    attempt["retry_without_temperature"] = True
                    continue
                return redact(result)
            payload = response.model_dump(mode="json", exclude_none=True)
            usage = payload.get("usage") or {}
            estimated = estimate_cost(alias, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)) if usage else None
            reported = usage.get("cost")
            actual = max(estimated or 0, reported or 0) if usage else None
            if budget:
                budget.settle(reservation_id, actual, uncertain=actual is None)
            result.update(usage=usage or None, estimated_cost_usd=estimated,
                          api_reported_cost_usd=reported, raw_response=payload,
                          returned_model=payload.get("model"), http_status=200)
            attempt.update(http_status=200, usage=usage, estimated_cost_usd=estimated,
                           api_reported_cost_usd=reported)
            choices = payload.get("choices") or []
            error = payload.get("error") or (choices[0].get("error") if choices else None)
            if error or not choices:
                result["error"] = redact(error or "No choices returned")
                return redact(result)
            message = choices[0].get("message") or {}
            finish_reason = choices[0].get("finish_reason")
            result.update(message=message, output=message if params.get("tools") else message.get("content"),
                          finish_reason=finish_reason)
            result["success"] = bool(message.get("tool_calls") or message.get("content")) and finish_reason != "length"
            result["error"] = ("Output reached max_tokens" if finish_reason == "length" else
                               None if result["success"] else "Empty textual response and no tool calls")
            return redact(result)
