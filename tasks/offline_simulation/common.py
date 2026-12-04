"""Shared accounting and local-only execution contracts; no model inference."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import sys

PROJECT = Path(__file__).resolve().parents[2]
STUDY = PROJECT / "experiment/function_calling/graph_memory/report/oracle_full_cohort"
RESULTS = PROJECT / "experiment/function_calling/graph_memory/offline_simulation/oracle_comparison/executions"
DESIGN = "receipt_grounded_answers"


def read(path):
    return json.loads(Path(path).read_text())


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def case_output(folder, name):
    """Give each question's registered products a unique, descriptive stem."""
    digits = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
    # Registered product names use alphabetic words; numeric IDs remain in records.
    name = re.sub(r"\d+", lambda match: "_".join(digits[int(d)] for d in match[0]), f"{folder.name}_{name}")
    return folder / name


def disable_network():
    """Fail closed even if an imported dependency tries to fetch a tokenizer."""
    os.environ["CS769_OFFLINE"] = "1"
    os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(PROJECT / ".conda/tiktoken_cache"))
    def audit(event, args):
        if event in {"socket.connect", "socket.connect_ex", "socket.getaddrinfo", "socket.sendto"}:
            raise RuntimeError("offline_simulation forbids network access")
    sys.addaudithook(audit)


def encoder():
    import tiktoken
    return tiktoken.get_encoding("o200k_base")


def content_count(messages, enc):
    """Historical calibrated chat-content estimate, not provider-exact serialization."""
    count = 3
    for message in messages:
        count += 3
        for key, value in message.items():
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            count += len(enc.encode(text, disallowed_special=()))
            if key == "name":
                count += 1
    return count


def usage(records):
    rows = []
    for index, event in enumerate(records):
        u = event.get("raw_response", {}).get("usage") or event["response"]["usage"]
        inp = u.get("prompt_tokens", u.get("input_tokens"))
        out = u.get("completion_tokens", u.get("output_tokens"))
        if not isinstance(inp, int) or not isinstance(out, int) or min(inp, out) < 0:
            raise ValueError("Missing nonnegative input/output usage")
        cached = u.get("prompt_tokens_details", u.get("input_tokens_details", {})).get("cached_tokens", 0)
        if not 0 <= cached <= inp:
            raise ValueError("Cached input must be a subset of input")
        rows.append({"request_index": index, "turn": event["turn"], "input_tokens": inp,
                     "output_tokens": out, "cached_input_tokens": cached, "total_tokens": inp + out})
    return rows


def case_spec(study, number):
    cases = read(study / "metadata/selection.json")
    matches = [c for c in cases if c["number"] == number]
    if len(matches) != 1:
        raise ValueError(f"Question {number} is not in this oracle study's selected cases")
    return matches[0]


def validate_plan(plan, number):
    if plan.get("number") != number or not isinstance(plan.get("turns"), list) or not plan["turns"]:
        raise ValueError("Plan needs matching number and nonempty turns")
    for turn in plan["turns"]:
        if not isinstance(turn, list):
            raise ValueError("Each plan turn must be a list of actions")
        for action in turn:
            if not isinstance(action, dict) or not isinstance(action.get("tool"), str) or not isinstance(action.get("args"), dict):
                raise ValueError("Each action needs a tool name and argument object")


def single_call_projection(outgoing, graph):
    """Split the planned batch; the next request rebinds remaining actions from real results."""
    result, info = deepcopy(outgoing), deepcopy(graph)
    if len(info["ready_ordered_batch"]) > 1:
        info["ready_ordered_batch"] = info["ready_ordered_batch"][:1]
        info["live_control"] = info["live_control"][:1]
        result["input"][-1]["content"] = (
            "ACTION: output ONLY a JSON array with this ONE pending action. No prose. "
            "Do not alter its name or arguments. Await its real result before the next action: "
            + json.dumps(info["live_control"], ensure_ascii=False, separators=(",", ":")))
    return result, info


def output_allowance(baseline_usage, batches, enc, parse_observed):
    original = sum(row["output_tokens"] for row in baseline_usage)
    extra = 0
    for turn in sorted({batch["turn"] for batch in batches}):
        lists = []
        for batch in batches:
            if batch["turn"] != turn:
                continue
            for call, value in zip(batch["calls"], batch["results"]):
                if call.split("(", 1)[0] not in ("get_watchlist", "get_available_stocks"):
                    continue
                value = parse_observed(value)
                if isinstance(value, dict):
                    value = value.get("watchlist", value.get("stock_list"))
                if isinstance(value, list):
                    lists.append(value)
        if lists:
            needed = sum(len(enc.encode(", ".join(x for x in values if isinstance(x, str)), disallowed_special=()))
                         for values in lists) + 128
            old = sum(row["output_tokens"] for row in baseline_usage if row["turn"] == turn)
            extra += max(0, needed - old)
    return original + extra, extra
