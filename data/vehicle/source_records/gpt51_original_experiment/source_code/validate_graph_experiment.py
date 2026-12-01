#!/usr/bin/env python3
"""Independent integrity audit for the frozen GPT-5.1 graph experiment."""

from __future__ import annotations

import csv
import gzip
import json
import os
import random
import stat
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scan_common import (
    BFCL_SOURCE,
    ROOT,
    RUNS_DIR,
    LocalTokenCounter,
    atomic_write_text,
    load_json_gz,
    load_secret_config,
    sha256_file,
    sha256_json,
)
from bfcl_eval.eval_checker.multi_turn_eval.multi_turn_checker import multi_turn_checker
from bfcl_eval.eval_checker.multi_turn_eval.multi_turn_utils import execute_multi_turn_func_call


os.umask(0o077)

EXPERIMENT_NAME = "gpt51_vehicle_graph_v1"
MANIFEST_PATH = ROOT / "experiments" / EXPERIMENT_NAME / "manifest.json"
RANKING_PATH = ROOT / "reports" / "gpt51_vehicle_screening_v1" / "scenario_ranking.csv"
IDENTITY_DIR = RUNS_DIR / EXPERIMENT_NAME / "identity"
ARTIFACT_DIR = RUNS_DIR / EXPERIMENT_NAME / "steps_1_3"
SUMMARY_DIR = ROOT / "experiments" / EXPERIMENT_NAME / "results"
VALIDATION_PATH = SUMMARY_DIR / "validation.json"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def require(condition: bool, message: str, errors: list[str]) -> None:
    if not condition:
        errors.append(message)


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def ground_truths(category: str) -> dict[str, list[list[str]]]:
    path = BFCL_SOURCE / "bfcl_eval" / "data" / "possible_answer" / f"BFCL_v4_{category}.json"
    result = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            item = json.loads(line)
            result[item["id"]] = item["ground_truth"]
    return result


def decoded_calls(state: dict[str, Any]) -> list[list[list[str]]]:
    turns = [[] for _ in state["source"]["question"]]
    for batch in state["executed_batches"]:
        calls = [call["python_call"] for call in batch["calls"] if call.get("python_call")]
        if calls:
            turns[int(batch["turn_index"])].append(calls)
    return turns


def rescore(state: dict[str, Any], truth: list[list[str]], repetition: int) -> bool:
    if state.get("status") != "complete":
        return False
    try:
        result = multi_turn_checker(
            decoded_calls(state),
            truth,
            {
                "id": state["trajectory_id"],
                "initial_config": deepcopy(state["source"]["initial_config"]),
                "involved_classes": deepcopy(state["source"]["involved_classes"]),
            },
            state["category"],
            f"{EXPERIMENT_NAME}_validation_rep_{repetition}",
        )
        return bool(result.get("valid"))
    except Exception:
        return False


def recompute_boundary(state: dict[str, Any]) -> tuple[str, int | None]:
    requests = state["requests"]
    for request in requests:
        value = request.get("provider_input_tokens")
        if value is not None and value > 8192:
            return "before_first_request_over_8192_provider_input_tokens", int(request["request_index"])
    total = sum(int(request.get("returned_tool_call_count") or 0) for request in requests)
    if total < 3:
        return "none", None
    ordinal = total - 2
    seen = 0
    for request in requests:
        count = int(request.get("returned_tool_call_count") or 0)
        if seen + count >= ordinal:
            return "before_request_containing_third_last_tool_call", int(request["request_index"])
        seen += count
    raise AssertionError("Boundary not found")


def graph_payload_from_request(rendered: dict[str, Any]) -> dict[str, Any]:
    request = rendered["request"]
    if "input" in request:
        text = request["input"][-1]["content"][0]["text"]
    else:
        text = request["messages"][-1]["content"]
    return json.loads(text)


def boundary_call_result_maps(boundary: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    calls: dict[str, Any] = {}
    outputs: dict[str, Any] = {}
    for record in boundary["tool_history"]:
        item = record["item"]
        if record["meta"]["kind"] == "assistant_tool_call":
            call_id = str(item.get("call_id") or item.get("id"))
            calls[call_id] = item
        elif record["meta"]["kind"] == "tool_output":
            outputs[str(item["call_id"])] = item.get("output")
    return calls, outputs


def replay_boundary(entry_id: str, repetition: int, boundary: dict[str, Any]) -> bool:
    replay = boundary["environment_replay"]
    long_context = "long_context" in entry_id
    namespace = f"{EXPERIMENT_NAME}_validation_replay_{entry_id}_rep_{repetition}"
    execute_multi_turn_func_call(
        [],
        deepcopy(replay["initial_config"]),
        replay["involved_classes"],
        namespace,
        entry_id,
        long_context=long_context,
        is_evaL_run=False,
    )
    for batch in replay["pre_boundary_batches"]:
        for call in batch["calls"]:
            if not call.get("python_call"):
                continue
            values, _ = execute_multi_turn_func_call(
                [call["python_call"]],
                deepcopy(replay["initial_config"]),
                replay["involved_classes"],
                namespace,
                entry_id,
                long_context=long_context,
                is_evaL_run=False,
            )
            if values[0] != call.get("result"):
                return False
    return True


def scan_secret(secret: str, roots: list[Path]) -> list[str]:
    hits = []
    for root in roots:
        for path in root.rglob("*"):
            if not path.is_file() or path == ROOT / "secrets" / "api.json":
                continue
            try:
                if path.suffix == ".gz":
                    with gzip.open(path, "rt", encoding="utf-8", errors="ignore") as handle:
                        text = handle.read()
                else:
                    text = path.read_text(encoding="utf-8", errors="ignore")
            except (OSError, UnicodeError):
                continue
            if secret and secret in text:
                hits.append(str(path))
    return hits


def main() -> None:
    errors: list[str] = []
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    cases = manifest["cases"]
    selected_ids = [int(case["scenario_id"]) for case in cases]
    training_ids = list(manifest["training_scenario_ids"])
    heldout_ids = list(manifest["heldout_final_scenario_ids"])

    with RANKING_PATH.open(newline="", encoding="utf-8") as handle:
        ranking = list(csv.DictReader(handle))
    expected_top25 = [
        int(row["scenario_id"])
        for row in sorted(
            ranking,
            key=lambda row: (-float(row["long_context_max_tool_history_json_tokens"]), int(row["scenario_id"])),
        )[:25]
    ]
    require(selected_ids == expected_top25, "Manifest is not the exact top 25 by Long Context history", errors)
    require(len(set(selected_ids)) == 25, "Selected scenario IDs are not unique", errors)
    require(len(training_ids) == 20 and len(heldout_ids) == 5, "Split is not 20/5", errors)
    require(not (set(training_ids) & set(heldout_ids)), "Training and heldout overlap", errors)
    require(set(training_ids) | set(heldout_ids) == set(selected_ids), "Split does not cover selected 25", errors)
    expected_train = sorted(random.Random(20261128).sample(expected_top25, 20))
    require(training_ids == expected_train, "Fixed-seed training split is not reproducible", errors)

    truth = {
        "multi_turn_base": ground_truths("multi_turn_base"),
        "multi_turn_long_context": ground_truths("multi_turn_long_context"),
    }
    use_case_results = []
    identity_count = 0
    graph_count = 0
    rendered_count = 0
    provider_request_count = 0
    provider_usage_missing = 0
    boundary_replay_count = 0
    official_pass_by_variant = Counter()
    selected_rep_counts = Counter()
    boundary_methods = Counter()

    case_by_id = {int(case["scenario_id"]): case for case in cases}
    for scenario_id in training_ids:
        case = case_by_id[scenario_id]
        for entry_id, variant in ((case["base_id"], "Base"), (case["long_context_id"], "Long Context")):
            states = {}
            rescored = []
            for repetition in range(3):
                path = IDENTITY_DIR / entry_id / f"rep_{repetition}.json.gz"
                require(path.exists(), f"Missing Identity file {path}", errors)
                if not path.exists():
                    continue
                require(mode(path) == 0o600, f"Identity permissions are not 600: {path}", errors)
                state = load_json_gz(path)
                states[repetition] = state
                identity_count += 1
                require(state.get("status") == "complete", f"Identity not complete: {entry_id} rep {repetition}", errors)
                require(int(state.get("repetition_index", -1)) == repetition, f"Identity repetition mismatch: {entry_id} rep {repetition}", errors)
                require(state.get("model") == "gpt-5.1", f"Unexpected model in {entry_id} rep {repetition}", errors)
                for request in state.get("requests", []):
                    provider_request_count += 1
                    if request.get("provider_input_tokens") is None:
                        provider_usage_missing += 1
                rescored.append(rescore(state, truth[state["category"]][entry_id], repetition))

            result_path = ARTIFACT_DIR / entry_id / "result.json"
            require(result_path.exists(), f"Missing use-case result {result_path}", errors)
            if not result_path.exists() or len(states) != 3:
                continue
            require(mode(result_path) == 0o600, f"Result permissions are not 600: {result_path}", errors)
            result = json.loads(result_path.read_text(encoding="utf-8"))
            require(result["status"] == "complete_steps_1_3", f"Use case not complete: {entry_id}", errors)
            score_path = Path(result["step_1_identity"]["identity_scores_artifact"])
            scores = load_json_gz(score_path)
            stored_passes = [bool(item["bfcl_official_pass"]) for item in scores["scores"]]
            require(stored_passes == rescored, f"Official score does not reproduce: {entry_id}", errors)
            official_pass_by_variant[variant] += sum(rescored)
            expected_reference = next((i for i, passed in enumerate(rescored) if passed), 0)
            selected = int(result["step_1_identity"]["selected_reference_repetition"])
            require(selected == expected_reference, f"Reference selection rule violated: {entry_id}", errors)
            selected_rep_counts[selected] += 1

            reference = states[selected]
            expected_method, expected_index = recompute_boundary(reference)
            boundary_result = result["step_2_compaction_point"]
            require(boundary_result["method"] == expected_method, f"Boundary method mismatch: {entry_id}", errors)
            require(boundary_result["request_index"] == expected_index, f"Boundary index mismatch: {entry_id}", errors)
            boundary_methods[expected_method] += 1
            boundary_path = Path(boundary_result["boundary_artifact"])
            require(boundary_path.exists(), f"Missing boundary artifact: {entry_id}", errors)
            boundary = load_json_gz(boundary_path)
            history_hash = sha256_json(boundary["tool_history"])
            require(history_hash == boundary["tool_history_sha256"], f"Boundary history hash mismatch: {entry_id}", errors)
            require(history_hash == boundary_result["source_tool_history_sha256"], f"Result history hash mismatch: {entry_id}", errors)
            replay_ok = replay_boundary(entry_id, selected, boundary)
            require(replay_ok, f"Independent boundary replay diverged: {entry_id}", errors)
            boundary_replay_count += int(replay_ok)
            call_map, output_map = boundary_call_result_maps(boundary)
            require(set(call_map) == set(output_map), f"Boundary call/result IDs do not pair: {entry_id}", errors)

            counter = LocalTokenCounter(reference["model"])
            graph_summaries = result["step_3_unedited_graphs"]["graphs"]
            require(set(graph_summaries) == {"state_transition", "event", "evidence"}, f"Missing graph type: {entry_id}", errors)
            for graph_key, graph_summary in graph_summaries.items():
                graph_path = Path(graph_summary["graph_artifact"])
                rendered_path = Path(graph_summary["rendered_request_artifact"])
                require(graph_path.exists(), f"Missing graph artifact: {entry_id} {graph_key}", errors)
                require(rendered_path.exists(), f"Missing rendered request: {entry_id} {graph_key}", errors)
                if not graph_path.exists() or not rendered_path.exists():
                    continue
                require(mode(graph_path) == 0o600 and mode(rendered_path) == 0o600, f"Graph permissions are not 600: {entry_id} {graph_key}", errors)
                graph_bundle = load_json_gz(graph_path)
                graph = graph_bundle["graph"]
                rendered = load_json_gz(rendered_path)
                payload = graph_payload_from_request(rendered)
                graph_count += 1
                rendered_count += 1
                require(graph["source_tool_history_sha256"] == history_hash, f"Graph source hash mismatch: {entry_id} {graph_key}", errors)
                require(payload["graph"] == graph, f"Rendered graph differs from saved graph: {entry_id} {graph_key}", errors)
                require(payload["task_text"] == boundary["task_text"], f"Rendered task text mismatch: {entry_id} {graph_key}", errors)
                require(rendered["request"]["tools"] == boundary["frozen_tools"], f"Rendered tools mismatch: {entry_id} {graph_key}", errors)
                require(counter.json(graph) == rendered["metrics"]["graph_json_tokens"], f"Graph token count mismatch: {entry_id} {graph_key}", errors)
                node_ids = [node["id"] for node in graph["nodes"]]
                edge_ids = [edge["id"] for edge in graph["edges"]]
                require(len(node_ids) == len(set(node_ids)), f"Duplicate graph nodes: {entry_id} {graph_key}", errors)
                require(len(edge_ids) == len(set(edge_ids)), f"Duplicate graph edges: {entry_id} {graph_key}", errors)
                known = set(node_ids)
                require(all(edge["source"] in known and edge["target"] in known for edge in graph["edges"]), f"Dangling graph edge: {entry_id} {graph_key}", errors)

                if graph_key == "state_transition":
                    ids = {edge["call_id"] for edge in graph["edges"]}
                    outputs = {edge["call_id"]: edge["result"] for edge in graph["edges"]}
                elif graph_key == "event":
                    ids = {node["call_id"] for node in graph["nodes"] if node["type"] == "tool_call_event"}
                    outputs = {node["call_id"]: node["output"] for node in graph["nodes"] if node["type"] == "tool_result_event"}
                else:
                    ids = {node["call_id"] for node in graph["nodes"] if node["type"] == "tool_action"}
                    outputs = {node["call_id"]: node["output"] for node in graph["nodes"] if node["type"] == "tool_evidence"}
                require(ids == set(call_map), f"Graph call coverage mismatch: {entry_id} {graph_key}", errors)
                require(outputs == output_map, f"Graph result coverage mismatch: {entry_id} {graph_key}", errors)

            use_case_results.append({
                "scenario_id": scenario_id,
                "entry_id": entry_id,
                "variant": variant,
                "official_passes_out_of_3": sum(rescored),
                "selected_reference_repetition": selected,
                "boundary_method": expected_method,
                "boundary_request_index": expected_index,
                "boundary_provider_input_tokens": boundary_result["provider_input_tokens"],
                "boundary_tool_history_json_tokens": boundary_result["original_tool_history_json_tokens"],
            })

        pair_path = SUMMARY_DIR / f"scenario_{scenario_id}" / "result.json"
        require(pair_path.exists(), f"Missing per-scenario pair result: {scenario_id}", errors)
        if pair_path.exists():
            pair = json.loads(pair_path.read_text(encoding="utf-8"))
            require(pair["status"] == "complete_steps_1_3", f"Pair result incomplete: {scenario_id}", errors)

    for scenario_id in heldout_ids:
        case = case_by_id[scenario_id]
        for entry_id in (case["base_id"], case["long_context_id"]):
            require(not (IDENTITY_DIR / entry_id).exists(), f"Heldout Identity was run: {entry_id}", errors)
            require(not (ARTIFACT_DIR / entry_id).exists(), f"Heldout graph artifact exists: {entry_id}", errors)

    require(identity_count == 120, f"Identity file count is {identity_count}, expected 120", errors)
    require(len(use_case_results) == 40, f"Use-case result count is {len(use_case_results)}, expected 40", errors)
    require(graph_count == 120, f"Graph count is {graph_count}, expected 120", errors)
    require(rendered_count == 120, f"Rendered request count is {rendered_count}, expected 120", errors)
    require(provider_usage_missing == 0, f"{provider_usage_missing} requests lack provider input usage", errors)
    require(boundary_replay_count == 40, f"Only {boundary_replay_count}/40 boundaries replayed", errors)

    config = load_secret_config()
    secret_hits = scan_secret(config["api_key"], [RUNS_DIR / EXPERIMENT_NAME, ROOT / "experiments" / EXPERIMENT_NAME])
    require(not secret_hits, f"API secret found outside secrets directory: {secret_hits}", errors)
    require(mode(ROOT / "secrets" / "api.json") == 0o600, "API config permissions are not 600", errors)

    validation = {
        "schema_version": 1,
        "experiment_name": EXPERIMENT_NAME,
        "validated_at": utc_now(),
        "status": "ready_within_reviewed_scope" if not errors else "needs_revision",
        "errors": errors,
        "checks": {
            "selected_scenario_families": 25,
            "training_scenario_families": 20,
            "heldout_scenario_families": 5,
            "training_use_cases": len(use_case_results),
            "identity_trajectories": identity_count,
            "provider_requests": provider_request_count,
            "provider_usage_missing": provider_usage_missing,
            "unedited_graphs": graph_count,
            "rendered_graph_requests": rendered_count,
            "independent_boundary_replays_passed": boundary_replay_count,
            "secret_hits_outside_secret_file": len(secret_hits),
            "boundary_methods": dict(boundary_methods),
            "selected_reference_repetition_counts": {str(k): v for k, v in sorted(selected_rep_counts.items())},
            "official_identity_passes_by_variant": dict(official_pass_by_variant),
        },
        "use_cases": use_case_results,
    }
    atomic_write_text(VALIDATION_PATH, json.dumps(validation, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    print(json.dumps(validation["checks"], ensure_ascii=False, indent=2, sort_keys=True))
    if errors:
        print("ERRORS")
        for error in errors:
            print(f"- {error}")
        raise SystemExit(2)
    print(f"VALID: {VALIDATION_PATH}")


if __name__ == "__main__":
    main()
