"""Observed-content proposals and risk selection; no oracle plan enters this module."""
from copy import deepcopy
import ast
import json

from cs769.models.pilot_edits import as_chat, build_version, compact, digest
from cs769.tasks.offline_simulation.common import content_count

INSTRUCTION = "Call at most ONE tool per response. Use the retained observed memory and current tool results. Do not claim an operation succeeded without its real result."


def response_items(messages):
    """Convert normalized chat back to the runner's Responses input protocol."""
    result = []
    for message in messages:
        if message.get("role") == "tool":
            result.append({"type": "function_call_output", "call_id": message["tool_call_id"], "output": message["content"]})
        elif message.get("tool_calls"):
            if message.get("content"):
                result.append({"role": "assistant", "content": message["content"]})
            for call in message["tool_calls"]:
                result.append({"type": "function_call", "call_id": call["id"], "name": call["function"]["name"],
                               "arguments": call["function"]["arguments"]})
        else:
            result.append(deepcopy(message))
    return result


def decoded(text):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        try:
            return ast.literal_eval(text)
        except (ValueError, SyntaxError, TypeError):
            return text


def scalar_fields(value):
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if isinstance(item, list):
                continue
            result[key] = scalar_fields(item)
        return result
    return value


def proposed_histories(history):
    """Keep all user requests, call arguments and real values; propose no future facts."""
    no_prose = []
    for source in history:
        message = deepcopy(source)
        if message.get("role") == "assistant":
            message["content"] = ""
            if not message.get("tool_calls"):
                continue
        no_prose.append(message)
    yield "tool_records", no_prose
    scalar_records = deepcopy(no_prose)
    for message in scalar_records:
        if message.get("role") == "tool":
            value = decoded(message["content"])
            if isinstance(value, dict):
                message["content"] = compact(scalar_fields(value))
    yield "scalar_records", scalar_records
    for name, scalars in [("observed_facts", False), ("scalar_facts", True)]:
        candidate, calls, observations = [], {}, []
        def flush():
            if observations:
                candidate.append({"role": "assistant", "content": "Recorded tool observations: " + compact(observations)})
                observations.clear()
        for message in history:
            role = message.get("role")
            if role == "user":
                flush()
                candidate.append(deepcopy(message))
            elif role == "assistant":
                for call in message.get("tool_calls", []):
                    calls[call["id"]] = call["function"]
            elif role == "tool":
                call = calls[message["tool_call_id"]]
                value = decoded(message["content"])
                observations.append({"tool": call["name"], "args": decoded(call["arguments"]),
                                     "observed": scalar_fields(value) if scalars else value})
        flush()
        yield name, candidate


class RiskGraph:
    def __init__(self, scorer, enc, audit):
        self.scorer, self.enc, self.audit = scorer, enc, audit
        self.cache, self.boundaries = {}, []

    def project(self, request):
        chat = as_chat(request["input"])
        user_indices = [i for i, m in enumerate(chat) if m.get("role") == "user"]
        if not user_indices:
            raise ValueError("No current user request")
        boundary = user_indices[-1]
        prefix, tail = chat[:boundary + 1], chat[boundary + 1:]
        instructions = [deepcopy(m) for m in prefix if m.get("role") in ("system", "developer")]
        visible = [deepcopy(m) for m in prefix if m.get("role") not in ("system", "developer")]
        key = digest(visible)
        if key not in self.cache:
            choice = {"name": "native", "memory_text": None, "risk": None}
            candidates = []
            if len(user_indices) > 1:
                count = lambda text: len(self.enc.encode(text, disallowed_special=()))
                original = build_version(visible, "evidence", count, user_layout="single_copy_v1")
                native_cost = content_count(visible, self.enc)
                seen = set()
                for name, history in proposed_histories(visible):
                    version = build_version(history, "evidence", count, user_layout="single_copy_v1")
                    if version["graph_sha256"] in seen:
                        continue
                    seen.add(version["graph_sha256"])
                    cost = content_count([{"role": "user", "content": version["memory_text"]}], self.enc)
                    score, text = self.scorer.candidate(original, version)
                    item = {"name": name, "input_tokens": cost, "native_input_tokens": native_cost,
                            **score, "version": version, "risk_input": text}
                    item["eligible"] = score["risk"] is not None and cost < native_cost
                    candidates.append(item)
                eligible = [c for c in candidates if c["eligible"]]
                if eligible:
                    best = min(eligible, key=lambda c: (c["risk"], c["input_tokens"], c["name"]))
                    choice = {"name": best["name"], "risk": best["risk"], "memory_text": best["version"]["memory_text"]}
            receipt = {"turn": len(user_indices), "prefix_sha256": key, "selected": choice["name"],
                       "selected_risk": choice["risk"], "selection_rule": "minimum_risk_among_shorter_candidates",
                       "candidates": candidates, "model_calls": self.scorer.calls}
            self.audit(receipt)
            self.boundaries.append({k: v for k, v in receipt.items() if k != "candidates"})
            self.cache[key] = choice
        selected = self.cache[key]
        if selected["memory_text"]:
            messages = instructions + [{"role": "user", "content": selected["memory_text"]}] + tail
        else:
            messages = deepcopy(chat)
        messages.append({"role": "developer", "content": INSTRUCTION})
        outgoing = deepcopy(request)
        outgoing["input"] = response_items(messages)
        return outgoing
