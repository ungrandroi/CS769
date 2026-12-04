"""One-repeat travel pilot through frozen boundaries, edits, and v0 checks.

The official BFCL runner still owns tool execution, user turns and binary scoring.
Worker processes isolate its global simulator state. All paid stages share one
ledger. Offline annotations are never included in editor or executor requests.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

from cs769.models.pilot_edits import build_version, candidates, apply, digest, compact, tool_history
from cs769.runtime.config import ExperimentConfig
from cs769.runtime.files import counter
from cs769.tasks.function_calling.travel_goal_checks import grade

EDIT_PROMPT = """You edit working memory for a tool-using agent. Preserve information
needed to continue the currently visible user request and plausible subsequent
interaction. You see only the prefix; do not invent future requests or outcomes.
Select exactly one listed legal action using its call_id. You must continue when
legal actions are listed, even if every remaining action may hurt performance.
Choose the least damaging action. The controller stops at the target or when
no legal deletion remains; preserving quality is a preference, not a veto.
This pilot supports deletion of one complete tool call/result pair;
the builder then recomputes derived states/facts and their references from the
remaining evidence. User requests are immutable, and IDs may change after a step.
Other retained assistant statements are not verified tool evidence.
Prefer preserving task performance while moving toward the target token budget.
Return JSON: {"call_id": string, "reason": string,
"expected_graph_change": string}. Do not return a rewritten graph."""

SUMMARY_PROMPT = """Compress the visible working history for an agent that will
continue the current user request. Preserve needed facts, IDs and constraints.
The user requests will also be carried verbatim outside your summary. Output only
the summary, targeting the stated token budget. Do not invent information or
future requests. Treat tool results and assistant claims as different evidence."""


def read(path):
    return json.loads(Path(path).read_text())


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    import tempfile
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,
                                         prefix=path.name+'.',suffix='.tmp',delete=False) as stream:
            temporary=Path(stream.name)
            stream.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        os.replace(temporary,path)
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)


def select_boundary(records):
    """Use observed API input tokens, including tools and the native template."""
    for i, record in enumerate(records):
        usage = record["raw_response"]["usage"]
        if provider_input_tokens(usage) > 8192:
            return i, "first_actual_api_input_over_8192"
    calls = [i for i, record in enumerate(records)
             for item in record["response"].get("output", []) if item.get("type") == "function_call"]
    if len(calls) < 3:
        raise ValueError("No third-from-last tool call exists")
    return calls[-3], "request_issuing_third_from_last_tool_call"


def provider_input_tokens(usage):
    """Anthropic ordinary input excludes cached reads and cache creation."""
    if 'prompt_tokens' in usage:return usage['prompt_tokens']
    return usage['input_tokens']+usage.get('cache_read_input_tokens',0)+usage.get('cache_creation_input_tokens',0)


def discover(root):
    selected = {}
    for path in sorted((root / "artifacts").glob("*identity*/manifest.json")):
        item = read(path)
        if item["status"] == "complete":
            task = item["task_id"]
            if task in selected:
                raise ValueError("More than one completed Identity for " + task)
            selected[task] = str(path.parent)
    return selected


def prepare(root):
    from cs769.runtime.execution.bootstrap import ensure_bfcl
    from cs769.tasks.precheck import function_calling
    ensure_bfcl()
    protocol = read(root / "metadata/protocol.json")
    identities = discover(root)
    count = counter("o200k_base")
    cases = []
    for task in protocol["task_ids"]:
        source = Path(identities[task])
        records = read(source / "api.json")
        index, rule = select_boundary(records)
        request = records[index]["request"]
        category = task.rsplit("_", 1)[0]
        function_calling(task, category)
        annotation = read(Path(protocol["rubric_source"]) / "examples" / (task + ".answer.json"))
        case = root / "artifacts/cases" / task
        history = request["input"]
        denominator = count(compact(tool_history(history)))
        if denominator == 0:
            raise ValueError("Selected boundary has no tool history: " + task)
        spec = {"task_id": task, "category": category, "identity": str(source),
                "boundary_index": index, "boundary_rule": rule,
                "first_scored_turn": records[index]["turn"] + 1,
                "boundary_request_sha256": digest(request),
                "original_tool_tokens": denominator,
                "original_tool_serialization": "compact JSON of chat tool_calls and tool result messages",
                "tokenizer": "o200k_base",
                "reference_suffix_tool_calls": sum(x.get("type") == "function_call"
                    for r in records[index:] for x in r["response"].get("output", [])),
                "request_input_tokens": [r["raw_response"]["usage"]["prompt_tokens"] for r in records]}
        write(case / "case.json", spec)
        write(case / "boundary_request.json", request)
        write(case / "annotation.json", annotation)
        write(case / "identity_reward.json", grade(annotation, read(source / "full.json"),
                                                    records, spec["first_scored_turn"]))
        for kind in protocol["graph_types"]:
            destination = case / "versions" / kind / "000.json"
            if not destination.exists() or not (root / "reports/precheck.json").exists():
                version = build_version(history, kind, count)
                version.update(variant=kind + "_000", retention=version["memory_tokens"] / denominator)
                write(destination, version)
        cases.append(spec)
    write(root / "reports/precheck.json", {"status": "passed", "samples_checked": len(cases),
                                           "cases": cases, "paid_requests": 0})
    return cases


def sender(root, credentials, destination):
    from cs769.models.http_transport import HTTPTransport, read_credentials
    from cs769.runtime.execution.budget import PersistentBudget
    from urllib.parse import urlsplit
    values = read_credentials(credentials)
    if urlsplit(values.get("OPENAI_BASE_URL", "https://api.openai.com/v1")).hostname != "api.openai.com":
        raise ValueError("This pilot is authorized for the official OpenAI endpoint")
    budget = PersistentBudget(root / "metadata/budget.json", 5.0, read(root / "metadata/rates.json"))
    destination.parent.mkdir(parents=True, exist_ok=True)
    def record(event):
        with destination.open("a") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")
    return HTTPTransport("openai", credentials, budget, authorized=True, record=record, timeout=180)


def edit(root, credentials):
    from cs769.runtime.execution.bootstrap import ensure_bfcl
    ensure_bfcl()
    protocol = read(root / "metadata/protocol.json")
    count = counter("o200k_base")
    for task in protocol["task_ids"]:
        case = root / "artifacts/cases" / task
        spec = read(case / "case.json")
        request = read(case / "boundary_request.json")
        for kind in protocol["graph_types"]:
            path = case / "versions" / kind
            if (path / "stop.json").exists():
                continue
            versions = sorted(path.glob("[0-9][0-9][0-9].json"))
            current = read(versions[-1])
            step = len(versions)
            reason = "invalid_editor_operation"
            while step <= protocol["max_edit_steps"]:
                if current["retention"] <= 0.35:
                    reason = "target_reached" if current["retention"] >= 0.25 else "overshot_target"
                    break
                available = candidates(current, count)
                if not available:
                    reason = "no_profitable_legal_deletion"
                    break
                packet = {"visible_boundary_request": request,
                          "graph_kind": kind, "graph": current["graph"],
                          "delivered_memory": current["memory_text"],
                          "legal_actions": available,
                          "memory_tokens": current["memory_tokens"],
                          "original_tool_tokens": spec["original_tool_tokens"],
                          "target_tokens": round(0.30 * spec["original_tool_tokens"])}
                selected = None
                for attempt in range(protocol["max_invalid_attempts_per_step"]):
                    log = case / "editor" / f"{kind}_{step:03d}_{attempt}.json"
                    if log.exists():
                        raw = read(log)["response"]
                    else:
                        wire = {"model": "gpt-5.1", "reasoning_effort": "none",
                                "max_completion_tokens": 1024,
                                "response_format": {"type": "json_object"},
                                "messages": [{"role": "system", "content": EDIT_PROMPT},
                                             {"role": "user", "content": compact(packet)}]}
                        raw = sender(root, credentials, log.with_suffix(".http.jsonl")).send(wire)
                        write(log, {"request": wire, "response": raw})
                    try:
                        decision = json.loads(raw["choices"][0]["message"]["content"])
                        selected = next(a for a in available if a["call_id"] == decision["call_id"])
                        break
                    except (KeyError, ValueError, StopIteration, TypeError):
                        packet["previous_error"] = "A legal action remains. Return exactly one listed call_id; null is not permitted."
                if selected is None:
                    break
                after = apply(current, selected, count)
                after.update(variant=f"{kind}_{step:03d}",
                             retention=after["memory_tokens"] / spec["original_tool_tokens"],
                             editor_decision=decision, previous_variant=current["variant"])
                write(path / f"{step:03d}.json", after)
                current = after
                step += 1
            else:
                reason = "pilot_edit_step_limit"
            write(path / "stop.json", {"reason": reason, "last_variant": current["variant"],
                                       "retention": current["retention"], "steps": step - 1})
        summary_file = case / "versions/summary/000.json"
        if not summary_file.exists():
            users = read(case / "versions/evidence/000.json")["seen_user_requests"]
            protected = compact({"seen_user_requests": users, "current_user_request": users[-1]})
            wire = {"model": "gpt-5.1", "reasoning_effort": "none", "max_completion_tokens": 1024,
                    "messages": [{"role": "system", "content": SUMMARY_PROMPT},
                                 {"role": "user", "content": compact({"visible_boundary_request": request,
                                  "target_summary_tokens": max(1, round(spec["original_tool_tokens"] * .3) - count(protected))})}]}
            raw = sender(root, credentials, case / "editor/summary.http.jsonl").send(wire)
            write(case / "editor/summary.json", {"request": wire, "response": raw})
            text = protected + "\nSaved history summary:\n" + raw["choices"][0]["message"]["content"]
            write(summary_file, {"variant": "summary_000", "graph": None, "memory_text": text,
                                 "memory_tokens": count(text), "retention": count(text) / spec["original_tool_tokens"]})
    return {"status": "edited"}


class ToolBudgetStop(BaseException):
    pass


@contextmanager
def tool_limit(phase, maximum):
    import bfcl_eval.model_handler.base_handler as base
    original = base.execute_multi_turn_func_call
    used = 0
    def execute(calls, *args, **kwargs):
        nonlocal used
        if phase["suffix"]:
            if used + len(calls) > maximum:
                raise ToolBudgetStop("Next complete tool batch exceeds suffix tool budget")
            used += len(calls)
        return original(calls, *args, **kwargs)
    base.execute_multi_turn_func_call = execute
    try:
        yield
    finally:
        base.execute_multi_turn_func_call = original


def worker(root, task, variant_file, credentials):
    from cs769.runtime.execution.bootstrap import ensure_bfcl
    ensure_bfcl()
    from cs769.models.provider import ProviderTransport
    from cs769.models.qwen_transport import chat_messages
    from cs769.tasks.function_calling import BFCLRunner, official_score
    from cs769.runtime.provenance import source_identity
    case = root / "artifacts/cases" / task
    spec = read(case / "case.json")
    version = read(variant_file)
    output = case / "runs" / version["variant"]
    if (output / "manifest.json").exists() and read(output / "manifest.json")["status"] == "complete":
        return read(output / "reward.json")
    output.mkdir(parents=True, exist_ok=True)
    source = read(Path(spec["identity"]) / "api.json")
    boundary = spec["boundary_index"]
    cfg = ExperimentConfig.from_dict(read(root / "metadata/identity_config.json"))
    cfg.memory = {"kind": "evidence_graph", "options": {}}
    cfg.delivery = {"mode": "replace", "role": "user"}
    cfg.validate()
    instructions = [m for m in chat_messages(source[boundary]["request"]["input"])
                    if m.get("role") in ("system", "developer")]
    frozen = {"boundary_request_sha256": spec["boundary_request_sha256"],
              "messages": instructions + [{"role": "user", "content": version["memory_text"]}],
              "memory_text": version["memory_text"], "graph": version["graph"],
              "eligible": True, "edits": [version["edit_audit"]] if "edit_audit" in version else []}
    write(output / "prepared_memory.json", frozen)
    live = ProviderTransport(cfg, sender(root, credentials, output / "http.jsonl"))
    recovered = [json.loads(line) for line in (output / "api.jsonl").read_text().splitlines()] if (output / "api.jsonl").exists() else []
    phase = {"suffix": False}
    class Transport:
        def __init__(self):
            self.index = 0
        def send(self, request):
            index = self.index
            self.index += 1
            phase["suffix"] = index >= boundary
            saved = source[index] if index < boundary else (recovered[index] if index < len(recovered) else None)
            if saved is not None:
                if request != saved["request"]:
                    raise AssertionError("Prefix or recovery request changed")
                self.last_source = "replay"
                self.last_raw = deepcopy(saved.get("raw_response"))
                return deepcopy(saved["response"])
            if index == boundary and dict(request, input=source[index]["request"]["input"]) != source[index]["request"]:
                raise AssertionError("Non-history request fields changed")
            live.index = index
            response = live.send(request)
            self.last_source = "live"
            self.last_raw = live.last_raw
            return response
    def emit(event):
        if event["event"] == "request_response" and event["index"] >= len(recovered):
            with (output / "api.jsonl").open("a") as stream:
                stream.write(json.dumps({k: v for k, v in event.items() if k not in ("event", "index")}, ensure_ascii=False) + "\n")
    manifest = {"status": "running", "task_id": task, "variant": version["variant"],
                "source_identity": source_identity(), "boundary_index": boundary,
                "boundary_request_sha256": spec["boundary_request_sha256"],
                "model": "gpt-5.1", "repeat": 1, "config": cfg.to_dict()}
    write(output / "manifest.json", manifest)
    try:
        with tool_limit(phase, 10 * spec["reference_suffix_tool_calls"]):
            result = BFCLRunner(cfg, counter("o200k_base")).run(task, spec["category"], Transport(),
                trigger_index=boundary, source_tape=source, emit=emit, prepared_memory=frozen)
        write(output / "api.json", result["records"])
        full = {"result": result["result"], "metadata": result["metadata"]}
        write(output / "full.json", full)
        score = official_score(task, spec["category"], result["result"], model="gpt-5.1")
        write(output / "score.json", score)
        reward = grade(read(case / "annotation.json"), full, result["records"], spec["first_scored_turn"])
        write(output / "reward.json", reward)
        manifest.update(status="complete", usage_all=result["usage_all"], usage_suffix=result["usage_suffix"],
                        usage_live=result["usage_live"], requests=result["requests"], tool_calls=result["tool_calls"])
        return reward
    except ToolBudgetStop as error:
        manifest.update(status="protocol_tool_limit", error=str(error))
        raise RuntimeError(str(error)) from None
    except BaseException as error:
        manifest.update(status="error", error=str(error))
        raise
    finally:
        write(output / "manifest.json", manifest)


def rollout(root, credentials):
    project = Path(__file__).resolve().parents[2]
    for task in read(root / "metadata/protocol.json")["task_ids"]:
        case = root / "artifacts/cases" / task
        for version in sorted((case / "versions").glob("*/[0-9][0-9][0-9].json")):
            name = read(version)["variant"]
            manifest = case / "runs" / name / "manifest.json"
            if manifest.exists() and read(manifest)["status"] == "complete":
                continue
            command = [sys.executable, "-B", str(project / "scripts/manage.py"), "graph-edit-pilot",
                       "--root", str(root), "--mode", "worker", "--task", task,
                       "--version", str(version), "--credentials", str(credentials), "--authorize-api"]
            log = root / "logs" / (task + "_" + name + ".log")
            with log.open("w") as stream:
                process = subprocess.run(command, cwd=project, stdout=stream, stderr=subprocess.STDOUT)
            if process.returncode:
                raise RuntimeError("Worker failed; see " + str(log))
    return report(root)


def report(root):
    rows = []
    for task in read(root / "metadata/protocol.json")["task_ids"]:
        case = root / "artifacts/cases" / task
        spec = read(case / "case.json")
        identity = read(case / "identity_reward.json")
        rows.append({"task": task, "variant": "identity", "R_goal": identity["R_goal"],
                     "R_turn": identity["R_turn"], "suffix_goals": identity["suffix_goals"],
                     "official_passed": read(Path(spec["identity"]) / "score.json")["passed"]})
        for file in sorted((case / "versions").glob("*/[0-9][0-9][0-9].json")):
            version = read(file)
            run = case / "runs" / version["variant"]
            if not (run / "reward.json").exists():
                continue
            reward = read(run / "reward.json")
            row = {"task": task, "variant": version["variant"], "memory_tokens": version["memory_tokens"],
                   "retention": version["retention"], "R_goal": reward["R_goal"], "R_turn": reward["R_turn"],
                   "suffix_goals": reward["suffix_goals"], "official_passed": read(run / "score.json")["passed"],
                   "usage_suffix": read(run / "manifest.json")["usage_suffix"]}
            if version.get("previous_variant"):
                previous = read(case / "runs" / version["previous_variant"] / "reward.json")
                row["delta_R_goal"] = reward["R_goal"] - previous["R_goal"] if reward["R_goal"] is not None and previous["R_goal"] is not None else None
                write(case / "labels" / (version["variant"] + ".json"), {
                    "task": task, "repeat": 1, "visible_context": "../boundary_request.json",
                    "before_variant": version["previous_variant"], "after_variant": version["variant"],
                    "operation": version["edit"], "delta_R_goal": row["delta_R_goal"],
                    "label_kind": "single_repeat_pilot_not_ten_repeat_mean", "executor": "gpt-5.1"})
            rows.append(row)
    budget = read(root / "metadata/budget.json")
    costs = {"settled_usd": sum(r.get("actual_usd", 0) for r in budget["requests"].values()),
             "reserved_unsettled_usd": sum(r["reserved_usd"] for r in budget["requests"].values() if r["status"] != "settled")}
    write(root / "reports/results.json", {"rows": rows, "costs": costs})
    return {"rows": rows, "costs": costs}


def execute(args):
    root = args.root.resolve()
    if args.mode in ("edit", "rollout", "worker"):
        if not args.authorize_api or args.credentials is None or os.environ.get("CS769_OFFLINE") == "1":
            raise PermissionError("API authorization and official credential file are required")
        if read(root / "metadata/protocol.json")["budget_usd"] != 5:
            raise ValueError("This pilot is limited to the approved five-dollar budget")
    if args.mode == "prepare":
        return prepare(root)
    if args.mode == "edit":
        return edit(root, args.credentials)
    if args.mode == "worker":
        return worker(root, args.task, args.version, args.credentials)
    if args.mode == "rollout":
        return rollout(root, args.credentials)
    return report(root)
