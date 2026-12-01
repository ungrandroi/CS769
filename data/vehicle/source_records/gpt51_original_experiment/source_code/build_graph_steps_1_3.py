#!/usr/bin/env python3
"""Score Identity runs, freeze compaction points, and build three unedited graphs."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scan_common import (
    BFCL_SOURCE,
    ROOT,
    RUNS_DIR,
    LocalTokenCounter,
    atomic_write_json_gz,
    atomic_write_text,
    canonical_json,
    content_text,
    load_json_gz,
    sha256_file,
    sha256_json,
)
from run_vehicle_token_scan import load_selected_entries

from bfcl_eval.eval_checker.multi_turn_eval.multi_turn_checker import (
    multi_turn_checker,
)
from bfcl_eval.eval_checker.multi_turn_eval.multi_turn_utils import (
    execute_multi_turn_func_call,
)


os.umask(0o077)

EXPERIMENT_NAME = "gpt51_vehicle_graph_v1"
MANIFEST_PATH = ROOT / "experiments" / EXPERIMENT_NAME / "manifest.json"
IDENTITY_DIR = RUNS_DIR / EXPERIMENT_NAME / "identity"
ARTIFACT_DIR = RUNS_DIR / EXPERIMENT_NAME / "steps_1_3"
SUMMARY_DIR = ROOT / "experiments" / EXPERIMENT_NAME / "results"
GRAPH_TYPES = ("state_transition", "event", "evidence")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ids",
        help="Optional comma-separated subset of frozen training scenario IDs",
    )
    return parser.parse_args()


def parse_ids(value: str | None, allowed: list[int]) -> list[int]:
    if not value:
        return list(allowed)
    try:
        values = sorted({int(item.strip()) for item in value.split(",") if item.strip()})
    except ValueError as error:
        raise SystemExit(f"Invalid --ids value: {value!r}") from error
    invalid = sorted(set(values) - set(allowed))
    if invalid:
        raise SystemExit(f"IDs are not in the frozen training split: {invalid}")
    return values


def load_ground_truth(category: str) -> dict[str, list[list[str]]]:
    path = (
        BFCL_SOURCE
        / "bfcl_eval"
        / "data"
        / "possible_answer"
        / f"BFCL_v4_{category}.json"
    )
    result: dict[str, list[list[str]]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            item = json.loads(line)
            result[item["id"]] = item["ground_truth"]
    return result


def identity_decoded_calls(state: dict[str, Any]) -> list[list[list[str]]]:
    turns = [[] for _ in state["source"]["question"]]
    for batch in state["executed_batches"]:
        calls = [
            item["python_call"]
            for item in batch["calls"]
            if item.get("python_call")
        ]
        if calls:
            turns[int(batch["turn_index"])].append(calls)
    return turns


def score_identity(
    state: dict[str, Any], ground_truth: list[list[str]], repetition: int
) -> dict[str, Any]:
    decoded = identity_decoded_calls(state)
    base = {
        "repetition": repetition,
        "trajectory_status": state.get("status"),
        "trajectory_path": str(
            IDENTITY_DIR / state["trajectory_id"] / f"rep_{repetition}.json.gz"
        ),
        "trajectory_sha256": sha256_file(
            IDENTITY_DIR / state["trajectory_id"] / f"rep_{repetition}.json.gz"
        ),
        "decoded_calls_by_turn": decoded,
        "request_count": len(state.get("requests", [])),
        "tool_call_count": sum(len(batch["calls"]) for batch in state["executed_batches"]),
        "provider_input_tokens_max": max(
            [
                request.get("provider_input_tokens") or 0
                for request in state.get("requests", [])
            ]
            or [0]
        ),
        "provider_models": sorted(
            {
                request.get("provider_model")
                for request in state.get("requests", [])
                if request.get("provider_model")
            }
        ),
        "provenance": state.get("provenance"),
    }
    if state.get("status") != "complete":
        return {
            **base,
            "bfcl_official_pass": False,
            "bfcl_checker_result": {
                "valid": False,
                "error_type": "formal_identity:incomplete_trajectory",
                "error_message": state.get("termination_reason"),
            },
        }
    if len(decoded) != len(ground_truth):
        return {
            **base,
            "bfcl_official_pass": False,
            "bfcl_checker_result": {
                "valid": False,
                "error_type": "multi_turn:force_terminated",
                "error_message": "Model result turn count differs from ground truth",
            },
        }
    try:
        checker = multi_turn_checker(
            decoded,
            ground_truth,
            {
                "id": state["trajectory_id"],
                "initial_config": deepcopy(state["source"]["initial_config"]),
                "involved_classes": deepcopy(state["source"]["involved_classes"]),
            },
            state["category"],
            f"{EXPERIMENT_NAME}_official_rep_{repetition}",
        )
    except Exception as error:
        checker = {
            "valid": False,
            "error_type": f"checker_exception:{type(error).__name__}",
            "error_message": str(error),
        }
    return {
        **base,
        "bfcl_official_pass": bool(checker.get("valid")),
        "bfcl_checker_result": checker,
    }


def choose_reference(scores: list[dict[str, Any]]) -> int:
    for score in sorted(scores, key=lambda item: item["repetition"]):
        if score["bfcl_official_pass"]:
            return int(score["repetition"])
    return 0


def choose_compaction_boundary(state: dict[str, Any]) -> dict[str, Any]:
    requests = state.get("requests", [])
    for request in requests:
        provider_tokens = request.get("provider_input_tokens")
        if provider_tokens is not None and provider_tokens > 8192:
            return {
                "eligible": True,
                "method": "before_first_request_over_8192_provider_input_tokens",
                "request_index": int(request["request_index"]),
                "reason": None,
            }

    total_calls = sum(int(request.get("returned_tool_call_count") or 0) for request in requests)
    if total_calls < 3:
        return {
            "eligible": False,
            "method": "none",
            "request_index": None,
            "reason": f"Only {total_calls} tool calls; fewer than three",
        }
    target_ordinal = total_calls - 2
    cumulative = 0
    for request in requests:
        batch_size = int(request.get("returned_tool_call_count") or 0)
        if cumulative + batch_size >= target_ordinal:
            return {
                "eligible": True,
                "method": "before_request_containing_third_last_tool_call",
                "request_index": int(request["request_index"]),
                "reason": None,
                "total_reference_tool_calls": total_calls,
                "third_last_tool_call_ordinal": target_ordinal,
                "boundary_parallel_batch_size": batch_size,
            }
        cumulative += batch_size
    raise AssertionError("Third-last tool call boundary not found")


def json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def snapshot_instances(instances: dict[str, Any]) -> dict[str, Any]:
    return {
        class_name: {
            key: json_safe(value)
            for key, value in vars(instance).items()
            if not key.startswith("_")
        }
        for class_name, instance in sorted(instances.items())
    }


def parse_arguments(raw: str | None) -> Any:
    try:
        return json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {"_raw": raw or ""}


def extract_task_text(
    input_items: list[dict[str, Any]],
    item_meta: list[dict[str, Any]],
    active_turn: int,
) -> list[dict[str, Any]]:
    tasks = []
    for message_index, (item, meta) in enumerate(zip(input_items, item_meta)):
        if meta.get("kind") != "user":
            continue
        turn_index = int(meta.get("turn_index", -1))
        tasks.append(
            {
                "task_id": f"task_turn_{turn_index}",
                "turn_index": turn_index,
                "is_current_request": turn_index == active_turn,
                "text": content_text(item),
                "source_message_index": message_index,
            }
        )
    return tasks


def source_message_indexes(
    input_items: list[dict[str, Any]], item_meta: list[dict[str, Any]]
) -> tuple[dict[str, int], dict[str, int]]:
    calls: dict[str, int] = {}
    outputs: dict[str, int] = {}
    for index, (item, meta) in enumerate(zip(input_items, item_meta)):
        kind = meta.get("kind")
        if kind == "assistant_tool_call" and item.get("type") == "function_call":
            call_id = item.get("call_id") or item.get("id")
            if call_id:
                calls[str(call_id)] = index
        elif kind == "tool_output" and item.get("type") == "function_call_output":
            call_id = item.get("call_id")
            if call_id:
                outputs[str(call_id)] = index
    return calls, outputs


def replay_transitions(
    state: dict[str, Any], boundary_request_index: int, input_items: list[dict[str, Any]], item_meta: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    source = state["source"]
    namespace = (
        f"{EXPERIMENT_NAME}_graphbuild_{state['category']}_{state['scenario_id']}_"
        f"rep_{state['repetition_index']}"
    )
    _, instances = execute_multi_turn_func_call(
        [],
        deepcopy(source["initial_config"]),
        source["involved_classes"],
        namespace,
        state["trajectory_id"],
        long_context=state["category"] == "multi_turn_long_context",
        is_evaL_run=False,
    )
    initial_snapshot = snapshot_instances(instances)
    call_indexes, output_indexes = source_message_indexes(input_items, item_meta)
    transitions: list[dict[str, Any]] = []
    ordinal = 0
    pre_boundary_batches = [
        batch
        for batch in state["executed_batches"]
        if int(batch["request_index"]) < boundary_request_index
    ]
    for batch_number, batch in enumerate(pre_boundary_batches):
        parallel_size = len(batch["calls"])
        for position, call in enumerate(batch["calls"]):
            before = snapshot_instances(instances)
            replayed_result = None
            if call.get("python_call"):
                replayed, instances = execute_multi_turn_func_call(
                    [call["python_call"]],
                    deepcopy(source["initial_config"]),
                    source["involved_classes"],
                    namespace,
                    state["trajectory_id"],
                    long_context=state["category"] == "multi_turn_long_context",
                    is_evaL_run=False,
                )
                replayed_result = replayed[0]
            after = snapshot_instances(instances)
            call_id = str(call.get("id"))
            transitions.append(
                {
                    "ordinal": ordinal,
                    "batch_id": f"batch_{batch_number:03d}",
                    "position_in_batch": position,
                    "parallel_batch_size": parallel_size,
                    "request_index": int(batch["request_index"]),
                    "turn_index": int(batch["turn_index"]),
                    "step_index": int(batch["step_index"]),
                    "call_id": call_id,
                    "function_name": call.get("name"),
                    "arguments": parse_arguments(call.get("arguments")),
                    "raw_arguments": call.get("arguments"),
                    "python_call": call.get("python_call"),
                    "preparation_error": call.get("preparation_error"),
                    "result": call.get("result"),
                    "replayed_result": replayed_result,
                    "replay_matches_recorded_result": replayed_result == call.get("result")
                    if call.get("python_call")
                    else True,
                    "state_before": before,
                    "state_after": after,
                    "source_call_message_index": call_indexes.get(call_id),
                    "source_result_message_index": output_indexes.get(call_id),
                }
            )
            ordinal += 1
    return transitions, {
        "namespace": namespace,
        "initial_public_state": initial_snapshot,
        "boundary_public_state": snapshot_instances(instances),
        "replay_batch_count": len(pre_boundary_batches),
        "replay_call_count": len(transitions),
        "all_replayed_results_match": all(
            item["replay_matches_recorded_result"] for item in transitions
        ),
    }


def tool_history_items(
    input_items: list[dict[str, Any]], item_meta: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    result = []
    for index, (item, meta) in enumerate(zip(input_items, item_meta)):
        if meta.get("kind") in {"assistant_tool_call", "tool_output"}:
            result.append(
                {
                    "source_message_index": index,
                    "meta": deepcopy(meta),
                    "item": deepcopy(item),
                }
            )
    return result


def build_state_transition_graph(
    transitions: list[dict[str, Any]], source_hash: str
) -> dict[str, Any]:
    nodes = []
    if transitions:
        nodes.append(
            {
                "id": "state_000",
                "type": "state",
                "snapshot": transitions[0]["state_before"],
                "source": "initial state replayed through history before first visible tool call",
            }
        )
        for index, transition in enumerate(transitions, 1):
            nodes.append(
                {
                    "id": f"state_{index:03d}",
                    "type": "state",
                    "snapshot": transition["state_after"],
                    "source_transition_ordinal": transition["ordinal"],
                }
            )
    edges = []
    for index, transition in enumerate(transitions):
        edges.append(
            {
                "id": f"transition_{index:03d}",
                "type": "state_transition",
                "source": f"state_{index:03d}",
                "target": f"state_{index + 1:03d}",
                "batch_id": transition["batch_id"],
                "parallel_batch_size": transition["parallel_batch_size"],
                "turn_index": transition["turn_index"],
                "request_index": transition["request_index"],
                "call_id": transition["call_id"],
                "function_name": transition["function_name"],
                "arguments": transition["arguments"],
                "result": transition["result"],
                "source_call_message_index": transition["source_call_message_index"],
                "source_result_message_index": transition["source_result_message_index"],
            }
        )
    return {
        "schema_version": 1,
        "graph_type": "State-Transition Graph",
        "source_tool_history_sha256": source_hash,
        "nodes": nodes,
        "edges": edges,
    }


def build_event_graph(
    transitions: list[dict[str, Any]], source_hash: str
) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    batches: list[str] = []
    for transition in transitions:
        batch_id = transition["batch_id"]
        if batch_id not in batches:
            batches.append(batch_id)
            nodes.append(
                {
                    "id": batch_id,
                    "type": "parallel_tool_batch",
                    "request_index": transition["request_index"],
                    "turn_index": transition["turn_index"],
                    "step_index": transition["step_index"],
                    "batch_size": transition["parallel_batch_size"],
                }
            )
            if len(batches) > 1:
                edges.append(
                    {
                        "id": f"batch_order_{len(batches)-2:03d}",
                        "type": "precedes",
                        "source": batches[-2],
                        "target": batch_id,
                    }
                )
        call_node = f"call_{transition['ordinal']:03d}"
        result_node = f"result_{transition['ordinal']:03d}"
        nodes.extend(
            [
                {
                    "id": call_node,
                    "type": "tool_call_event",
                    "call_id": transition["call_id"],
                    "function_name": transition["function_name"],
                    "arguments": transition["arguments"],
                    "turn_index": transition["turn_index"],
                    "source_message_index": transition["source_call_message_index"],
                },
                {
                    "id": result_node,
                    "type": "tool_result_event",
                    "call_id": transition["call_id"],
                    "output": transition["result"],
                    "turn_index": transition["turn_index"],
                    "source_message_index": transition["source_result_message_index"],
                },
            ]
        )
        edges.extend(
            [
                {
                    "id": f"contains_{transition['ordinal']:03d}",
                    "type": "contains",
                    "source": batch_id,
                    "target": call_node,
                },
                {
                    "id": f"produces_{transition['ordinal']:03d}",
                    "type": "produces",
                    "source": call_node,
                    "target": result_node,
                },
            ]
        )
    return {
        "schema_version": 1,
        "graph_type": "Event Graph",
        "source_tool_history_sha256": source_hash,
        "nodes": nodes,
        "edges": edges,
    }


def flatten_scalars(value: Any, path: str = "$") -> list[tuple[str, Any]]:
    result: list[tuple[str, Any]] = []
    if isinstance(value, dict):
        for key, item in value.items():
            result.extend(flatten_scalars(item, f"{path}.{key}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            result.extend(flatten_scalars(item, f"{path}[{index}]"))
    elif value is not None and not isinstance(value, bool):
        result.append((path, value))
    return result


def parse_result_value(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return value


def meaningful_match(left: Any, right: Any) -> bool:
    if type(left) is not type(right):
        return False
    if isinstance(left, str):
        return len(left.strip()) >= 3 and left.strip() == right.strip()
    if isinstance(left, (int, float)):
        return left not in {0, 1, -1} and left == right
    return False


def build_evidence_graph(
    transitions: list[dict[str, Any]], tasks: list[dict[str, Any]], source_hash: str
) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    for task in tasks:
        nodes.append({"id": task["task_id"], "type": "task", **task})

    prior_evidence: list[tuple[int, list[tuple[str, Any]]]] = []
    for transition in transitions:
        ordinal = transition["ordinal"]
        action_id = f"action_{ordinal:03d}"
        evidence_id = f"evidence_{ordinal:03d}"
        nodes.extend(
            [
                {
                    "id": action_id,
                    "type": "tool_action",
                    "call_id": transition["call_id"],
                    "function_name": transition["function_name"],
                    "arguments": transition["arguments"],
                    "turn_index": transition["turn_index"],
                    "source_message_index": transition["source_call_message_index"],
                },
                {
                    "id": evidence_id,
                    "type": "tool_evidence",
                    "call_id": transition["call_id"],
                    "output": transition["result"],
                    "turn_index": transition["turn_index"],
                    "source_message_index": transition["source_result_message_index"],
                },
            ]
        )
        edges.append(
            {
                "id": f"evidence_link_{ordinal:03d}",
                "type": "produces_evidence",
                "source": action_id,
                "target": evidence_id,
            }
        )
        task_id = f"task_turn_{transition['turn_index']}"
        if any(task["task_id"] == task_id for task in tasks):
            edges.extend(
                [
                    {
                        "id": f"task_action_{ordinal:03d}",
                        "type": "requests_action",
                        "source": task_id,
                        "target": action_id,
                    },
                    {
                        "id": f"task_evidence_{ordinal:03d}",
                        "type": "evidence_for",
                        "source": evidence_id,
                        "target": task_id,
                    },
                ]
            )

        argument_values = flatten_scalars(transition["arguments"])
        for previous_ordinal, evidence_values in prior_evidence:
            matches = []
            for argument_path, argument_value in argument_values:
                for evidence_path, evidence_value in evidence_values:
                    if meaningful_match(argument_value, evidence_value):
                        matches.append(
                            {
                                "argument_path": argument_path,
                                "evidence_path": evidence_path,
                                "value": argument_value,
                            }
                        )
            if matches:
                edges.append(
                    {
                        "id": f"dependency_{previous_ordinal:03d}_{ordinal:03d}",
                        "type": "evidence_used_by",
                        "source": f"evidence_{previous_ordinal:03d}",
                        "target": action_id,
                        "matches": matches,
                    }
                )
        prior_evidence.append(
            (ordinal, flatten_scalars(parse_result_value(transition["result"])))
        )

    return {
        "schema_version": 1,
        "graph_type": "Evidence Graph",
        "source_tool_history_sha256": source_hash,
        "nodes": nodes,
        "edges": edges,
    }


def graph_instructions(graph_key: str) -> list[str]:
    common = [
        "This unedited graph replaces the tool-call and tool-result portion of the prior history at the frozen compaction point.",
        "Treat task_text as the exact ordered user requests visible at this point; is_current_request marks the active request.",
        "Node and edge IDs are stable edit targets. Source message indexes refer to the frozen original request.",
        "Do not infer future user requests, future tool results, or offline answers.",
    ]
    specific = {
        "state_transition": "State nodes are public simulator snapshots; each transition edge stores the exact tool call, arguments, and returned output that changed or inspected state.",
        "event": "Batch nodes preserve parallel tool-call grouping; call and result event nodes are connected by produces edges, and batches are ordered by precedes edges.",
        "evidence": "Task nodes connect to actions and their returned evidence; evidence_used_by edges record exact scalar values reused by later calls.",
    }
    return common + [specific[graph_key]]


def validate_graph(graph_key: str, graph: dict[str, Any], call_count: int) -> None:
    node_ids = [node["id"] for node in graph["nodes"]]
    edge_ids = [edge["id"] for edge in graph["edges"]]
    if len(node_ids) != len(set(node_ids)):
        raise RuntimeError(f"Duplicate node IDs in {graph_key}")
    if len(edge_ids) != len(set(edge_ids)):
        raise RuntimeError(f"Duplicate edge IDs in {graph_key}")
    known = set(node_ids)
    for edge in graph["edges"]:
        if edge["source"] not in known or edge["target"] not in known:
            raise RuntimeError(f"Dangling edge {edge['id']} in {graph_key}")
    expected = {
        "state_transition": len(graph["edges"]),
        "event": sum(node["type"] == "tool_call_event" for node in graph["nodes"]),
        "evidence": sum(node["type"] == "tool_action" for node in graph["nodes"]),
    }[graph_key]
    if expected != call_count:
        raise RuntimeError(
            f"{graph_key} covers {expected} calls, expected {call_count}"
        )


def render_graph_request(
    state: dict[str, Any],
    boundary_request: dict[str, Any],
    graph_key: str,
    graph: dict[str, Any],
    tasks: list[dict[str, Any]],
    counter: LocalTokenCounter,
) -> tuple[dict[str, Any], dict[str, Any]]:
    input_items = boundary_request["input_items"]
    item_meta = boundary_request["input_item_meta"]
    system_items = [
        deepcopy(item)
        for item, meta in zip(input_items, item_meta)
        if meta.get("kind") == "system"
    ]
    payload = {
        "schema_version": 1,
        "graph_type": graph["graph_type"],
        "graph_reading_instructions": graph_instructions(graph_key),
        "task_text": tasks,
        "graph": graph,
    }
    payload_text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    if state["api_style"] == "responses":
        graph_message = {
            "role": "user",
            "content": [{"type": "input_text", "text": payload_text}],
        }
        request = {
            "model": state["model"],
            "input": system_items + [graph_message],
            "tools": deepcopy(state["tools"]),
            "store": False,
        }
    else:
        graph_message = {"role": "user", "content": payload_text}
        request = {
            "model": state["model"],
            "messages": system_items + [graph_message],
            "tools": deepcopy(state["tools"]),
            "store": False,
        }
    metrics = {
        "payload_text_tokens": counter.text(payload_text),
        "graph_json_tokens": counter.json(graph),
        "task_text_json_tokens": counter.json(tasks),
        "graph_instructions_json_tokens": counter.json(graph_instructions(graph_key)),
        "tool_schema_json_tokens": counter.json(state["tools"]),
        "system_content_tokens": sum(counter.text(content_text(item)) for item in system_items),
        "local_full_rendered_request_json_tokens": counter.json(request),
        "local_tokenizer": counter.encoding_name,
        "counting_method": "tiktoken over graph text/canonical JSON; provider framing not invoked in Step 3",
    }
    return request, metrics


def write_json(path: Path, value: Any) -> None:
    atomic_write_text(
        path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n"
    )


def process_use_case(
    entry: dict[str, Any], case_manifest: dict[str, Any], ground_truth: list[list[str]]
) -> dict[str, Any]:
    entry_id = entry["id"]
    case_dir = ARTIFACT_DIR / entry_id
    graph_dir = case_dir / "graphs"
    rendered_dir = case_dir / "rendered_requests"
    for directory in (case_dir, graph_dir, rendered_dir):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(directory, 0o700)

    states: dict[int, dict[str, Any]] = {}
    scores = []
    for repetition in range(3):
        path = IDENTITY_DIR / entry_id / f"rep_{repetition}.json.gz"
        if not path.exists():
            raise FileNotFoundError(f"Missing Identity repetition: {path}")
        state = load_json_gz(path)
        if int(state.get("repetition_index", -1)) != repetition:
            raise RuntimeError(f"Repetition metadata mismatch in {path}")
        if state["trajectory_id"] != entry_id:
            raise RuntimeError(f"Trajectory ID mismatch in {path}")
        states[repetition] = state
        scores.append(score_identity(state, ground_truth, repetition))

    selected_repetition = choose_reference(scores)
    reference = states[selected_repetition]
    score_artifact = case_dir / "identity_scores.json.gz"
    atomic_write_json_gz(
        score_artifact,
        {
            "schema_version": 1,
            "entry_id": entry_id,
            "scores": scores,
            "pass_count": sum(score["bfcl_official_pass"] for score in scores),
            "selected_reference_repetition": selected_repetition,
            "selection_rule": "first BFCL-official passing repetition; if all fail, repetition 0",
        },
    )

    boundary_choice = choose_compaction_boundary(reference)
    result: dict[str, Any] = {
        "schema_version": 1,
        "experiment_name": EXPERIMENT_NAME,
        "generated_at": utc_now(),
        "scenario_id": int(reference["scenario_id"]),
        "entry_id": entry_id,
        "variant": "Long Context" if "long_context" in reference["category"] else "Base",
        "split": case_manifest["split"],
        "source_entry_sha256": reference["source_entry_sha256"],
        "model": reference["model"],
        "api_style": reference["api_style"],
        "bfcl_commit": reference["bfcl_commit"],
        "step_1_identity": {
            "status": "complete",
            "repetitions": 3,
            "bfcl_official_pass_count": sum(
                score["bfcl_official_pass"] for score in scores
            ),
            "selected_reference_repetition": selected_repetition,
            "identity_scores_artifact": str(score_artifact),
            "identity_scores_sha256": sha256_file(score_artifact),
        },
        "step_2_compaction_point": boundary_choice,
        "step_3_unedited_graphs": {"status": "pending", "graphs": {}},
    }
    if not boundary_choice["eligible"]:
        result["status"] = "complete_no_eligible_boundary"
        result["step_3_unedited_graphs"] = {
            "status": "not_applicable",
            "reason": "No eligible compaction point",
            "graphs": {},
        }
        write_json(case_dir / "result.json", result)
        return result

    boundary_index = int(boundary_choice["request_index"])
    boundary_request = next(
        request
        for request in reference["requests"]
        if int(request["request_index"]) == boundary_index
    )
    input_items = boundary_request["input_items"]
    item_meta = boundary_request["input_item_meta"]
    tasks = extract_task_text(input_items, item_meta, int(boundary_request["turn_index"]))
    history = tool_history_items(input_items, item_meta)
    history_hash = sha256_json(history)
    transitions, replay = replay_transitions(
        reference, boundary_index, input_items, item_meta
    )
    if not replay["all_replayed_results_match"]:
        raise RuntimeError(f"Boundary replay diverged for {entry_id}")
    if len(transitions) * 2 != len(history):
        raise RuntimeError(
            f"Tool history item pairing mismatch for {entry_id}: "
            f"{len(transitions)} calls vs {len(history)} call/result items"
        )

    boundary_artifact = case_dir / "boundary.json.gz"
    boundary_payload = {
        "schema_version": 1,
        "entry_id": entry_id,
        "selected_reference_repetition": selected_repetition,
        "selection": boundary_choice,
        "request_index": boundary_index,
        "turn_index": boundary_request["turn_index"],
        "step_index": boundary_request["step_index"],
        "provider_input_tokens": boundary_request.get("provider_input_tokens"),
        "component_metrics": boundary_request.get("component_metrics"),
        "frozen_input_items": input_items,
        "frozen_input_item_meta": item_meta,
        "frozen_tools": reference["tools"],
        "task_text": tasks,
        "tool_history": history,
        "tool_history_sha256": history_hash,
        "environment_replay": {
            "initial_config": reference["source"]["initial_config"],
            "involved_classes": reference["source"]["involved_classes"],
            "pre_boundary_batches": [
                batch
                for batch in reference["executed_batches"]
                if int(batch["request_index"]) < boundary_index
            ],
            **replay,
        },
    }
    atomic_write_json_gz(boundary_artifact, boundary_payload)

    graphs = {
        "state_transition": build_state_transition_graph(transitions, history_hash),
        "event": build_event_graph(transitions, history_hash),
        "evidence": build_evidence_graph(transitions, tasks, history_hash),
    }
    counter = LocalTokenCounter(reference["model"])
    graph_summaries: dict[str, Any] = {}
    for graph_key, graph in graphs.items():
        validate_graph(graph_key, graph, len(transitions))
        graph_artifact = graph_dir / f"{graph_key}_unedited.json.gz"
        atomic_write_json_gz(
            graph_artifact,
            {
                "schema_version": 1,
                "entry_id": entry_id,
                "task_text": tasks,
                "graph": graph,
            },
        )
        rendered, metrics = render_graph_request(
            reference, boundary_request, graph_key, graph, tasks, counter
        )
        rendered_artifact = rendered_dir / f"{graph_key}_unedited_request.json.gz"
        atomic_write_json_gz(
            rendered_artifact,
            {
                "schema_version": 1,
                "entry_id": entry_id,
                "graph_key": graph_key,
                "boundary_request_index": boundary_index,
                "source_tool_history_sha256": history_hash,
                "metrics": metrics,
                "request": rendered,
            },
        )
        graph_summaries[graph_key] = {
            "graph_type": graph["graph_type"],
            "node_count": len(graph["nodes"]),
            "edge_count": len(graph["edges"]),
            "source_tool_call_count": len(transitions),
            "source_tool_history_sha256": history_hash,
            "graph_json_tokens": metrics["graph_json_tokens"],
            "payload_text_tokens": metrics["payload_text_tokens"],
            "local_full_rendered_request_json_tokens": metrics[
                "local_full_rendered_request_json_tokens"
            ],
            "graph_artifact": str(graph_artifact),
            "graph_artifact_sha256": sha256_file(graph_artifact),
            "rendered_request_artifact": str(rendered_artifact),
            "rendered_request_artifact_sha256": sha256_file(rendered_artifact),
        }

    result["status"] = "complete_steps_1_3"
    result["step_2_compaction_point"].update(
        {
            "boundary_artifact": str(boundary_artifact),
            "boundary_artifact_sha256": sha256_file(boundary_artifact),
            "provider_input_tokens": boundary_request.get("provider_input_tokens"),
            "original_tool_history_json_tokens": boundary_request.get(
                "component_metrics", {}
            ).get("tool_history_json_tokens"),
            "original_conversation_history_json_tokens": boundary_request.get(
                "component_metrics", {}
            ).get("conversation_history_json_tokens"),
            "explicit_system_content_tokens": boundary_request.get(
                "component_metrics", {}
            ).get("system_content_tokens"),
            "tool_schema_json_tokens": boundary_request.get(
                "component_metrics", {}
            ).get("tool_schema_json_tokens"),
            "visible_task_count": len(tasks),
            "pre_boundary_tool_call_count": len(transitions),
            "source_tool_history_sha256": history_hash,
            "environment_replay_verified": replay["all_replayed_results_match"],
        }
    )
    result["step_3_unedited_graphs"] = {
        "status": "complete",
        "source_rule": "all three graphs converted from the exact same frozen tool history",
        "source_tool_history_sha256": history_hash,
        "graphs": graph_summaries,
    }
    write_json(case_dir / "result.json", result)
    return result


def build_pair_results(manifest: dict[str, Any]) -> None:
    for case in manifest["cases"]:
        if case["split"] != "training":
            continue
        scenario_id = int(case["scenario_id"])
        base_path = ARTIFACT_DIR / case["base_id"] / "result.json"
        long_path = ARTIFACT_DIR / case["long_context_id"] / "result.json"
        if not base_path.exists() or not long_path.exists():
            continue
        base = json.loads(base_path.read_text(encoding="utf-8"))
        long_context = json.loads(long_path.read_text(encoding="utf-8"))
        pair_dir = SUMMARY_DIR / f"scenario_{scenario_id}"
        pair_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(pair_dir, 0o700)
        write_json(
            pair_dir / "result.json",
            {
                "schema_version": 1,
                "experiment_name": EXPERIMENT_NAME,
                "scenario_id": scenario_id,
                "split": "training",
                "status": (
                    "complete_steps_1_3"
                    if base["status"].startswith("complete")
                    and long_context["status"].startswith("complete")
                    else "incomplete"
                ),
                "base": {
                    "entry_id": case["base_id"],
                    "result_path": str(base_path),
                    "result_sha256": sha256_file(base_path),
                    "status": base["status"],
                },
                "long_context": {
                    "entry_id": case["long_context_id"],
                    "result_path": str(long_path),
                    "result_sha256": sha256_file(long_path),
                    "status": long_context["status"],
                },
            },
        )


def write_progress_summary(manifest: dict[str, Any]) -> None:
    rows = []
    for case in manifest["cases"]:
        if case["split"] != "training":
            continue
        for entry_id, variant in (
            (case["base_id"], "Base"),
            (case["long_context_id"], "Long Context"),
        ):
            path = ARTIFACT_DIR / entry_id / "result.json"
            if not path.exists():
                rows.append(
                    {
                        "scenario_id": case["scenario_id"],
                        "entry_id": entry_id,
                        "variant": variant,
                        "status": "missing",
                    }
                )
                continue
            result = json.loads(path.read_text(encoding="utf-8"))
            boundary = result["step_2_compaction_point"]
            rows.append(
                {
                    "scenario_id": case["scenario_id"],
                    "entry_id": entry_id,
                    "variant": variant,
                    "status": result["status"],
                    "identity_pass_count": result["step_1_identity"][
                        "bfcl_official_pass_count"
                    ],
                    "selected_reference_repetition": result["step_1_identity"][
                        "selected_reference_repetition"
                    ],
                    "boundary_method": boundary.get("method"),
                    "boundary_request_index": boundary.get("request_index"),
                    "boundary_provider_input_tokens": boundary.get(
                        "provider_input_tokens"
                    ),
                    "boundary_tool_history_json_tokens": boundary.get(
                        "original_tool_history_json_tokens"
                    ),
                    "pre_boundary_tool_call_count": boundary.get(
                        "pre_boundary_tool_call_count"
                    ),
                }
            )
    SUMMARY_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(SUMMARY_DIR, 0o700)
    write_json(
        SUMMARY_DIR / "progress_summary.json",
        {
            "schema_version": 1,
            "experiment_name": EXPERIMENT_NAME,
            "generated_at": utc_now(),
            "expected_training_scenario_pairs": 20,
            "expected_training_use_cases": 40,
            "complete_use_cases": sum(
                row["status"].startswith("complete") for row in rows
            ),
            "missing_use_cases": sum(row["status"] == "missing" for row in rows),
            "rows": rows,
        },
    )

    fields = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    from io import StringIO

    buffer = StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    atomic_write_text(SUMMARY_DIR / "progress_summary.csv", buffer.getvalue())


def main() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    training_ids = list(manifest["training_scenario_ids"])
    ids = parse_ids(parse_args().ids, training_ids)
    case_by_id = {int(case["scenario_id"]): case for case in manifest["cases"]}
    entries = load_selected_entries(ids)
    ground_truths = {
        "multi_turn_base": load_ground_truth("multi_turn_base"),
        "multi_turn_long_context": load_ground_truth("multi_turn_long_context"),
    }
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(ARTIFACT_DIR, 0o700)
    for entry in entries:
        scenario_id = int(entry["id"].rsplit("_", 1)[1])
        print(f"BUILD {entry['id']}", flush=True)
        result = process_use_case(
            entry,
            case_by_id[scenario_id],
            ground_truths[entry["id"].rsplit("_", 1)[0]][entry["id"]],
        )
        print(
            f"DONE  {entry['id']} status={result['status']} "
            f"selected_rep={result['step_1_identity']['selected_reference_repetition']}",
            flush=True,
        )
    build_pair_results(manifest)
    write_progress_summary(manifest)
    print(f"Summary: {SUMMARY_DIR / 'progress_summary.json'}", flush=True)


if __name__ == "__main__":
    main()
