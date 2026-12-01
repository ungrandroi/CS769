#!/usr/bin/env python3
"""Run the GPT-5.1 BFCL vehicle token-distribution screening trajectories."""

from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
import time
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scan_common import (
    BFCL_SOURCE,
    CATEGORIES,
    EXPECTED_SCENARIO_IDS,
    MAX_TOOL_STEPS_PER_TRAJECTORY,
    ROOT,
    RUNS_DIR,
    SOURCE_COMMIT,
    LocalTokenCounter,
    atomic_write_json_gz,
    compile_tools,
    endpoint_label,
    key_fingerprint,
    load_json_gz,
    load_secret_config,
    redact,
    request_component_metrics,
    sha256_file,
    sha256_json,
)


os.umask(0o077)
os.environ.setdefault("BFCL_PROJECT_ROOT", str(ROOT / "runs" / "bfcl-runtime"))

from bfcl_eval.eval_checker.multi_turn_eval.multi_turn_utils import (  # noqa: E402
    execute_multi_turn_func_call,
)
from bfcl_eval.utils import load_dataset_entry  # noqa: E402
from openai import OpenAI  # noqa: E402


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument(
        "--smoke",
        action="store_true",
        help="Run IDs 50 and 51 in both variants (4 trajectories)",
    )
    scope.add_argument(
        "--all",
        action="store_true",
        help="Run all IDs 50-99 in both variants (100 trajectories)",
    )
    scope.add_argument(
        "--ids",
        help="Comma-separated scenario IDs, each run in both variants",
    )
    parser.add_argument(
        "--run-name", default="gpt51_vehicle_screening_v1", help="Private run directory"
    )
    parser.add_argument(
        "--max-retries", type=int, default=5, help="API attempts per request"
    )
    parser.add_argument(
        "--timeout", type=float, default=180.0, help="API request timeout in seconds"
    )
    return parser.parse_args()


def selected_ids(args: argparse.Namespace) -> list[int]:
    if args.smoke:
        values = [50, 51]
    elif args.all:
        values = list(EXPECTED_SCENARIO_IDS)
    else:
        try:
            values = sorted({int(item.strip()) for item in args.ids.split(",")})
        except (AttributeError, ValueError) as error:
            raise SystemExit("--ids must be a comma-separated integer list") from error
    invalid = [value for value in values if value not in EXPECTED_SCENARIO_IDS]
    if invalid:
        raise SystemExit(f"Vehicle scenario IDs must be in 50-99: {invalid}")
    return values


def source_revision() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=BFCL_SOURCE.parent,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def load_selected_entries(ids: list[int]) -> list[dict[str, Any]]:
    wanted = set(ids)
    entries: list[dict[str, Any]] = []
    for category in CATEGORIES:
        category_entries = load_dataset_entry(category)
        selected = [
            entry
            for entry in category_entries
            if int(entry["id"].rsplit("_", 1)[1]) in wanted
        ]
        selected.sort(key=lambda item: int(item["id"].rsplit("_", 1)[1]))
        if len(selected) != len(ids):
            raise RuntimeError(
                f"Expected {len(ids)} entries for {category}, found {len(selected)}"
            )
        for entry in selected:
            if "VehicleControlAPI" not in entry["involved_classes"]:
                raise RuntimeError(f"Not a vehicle scenario: {entry['id']}")
        entries.extend(selected)
    return entries


def stable_seed(entry_id: str) -> int:
    return int(sha256_json({"entry_id": entry_id, "seed": 20261128})[:8], 16)


def tool_call_to_python(name: str, raw_arguments: str) -> tuple[str | None, str | None]:
    try:
        arguments = json.loads(raw_arguments or "{}")
    except json.JSONDecodeError as error:
        return None, f"Invalid JSON tool arguments: {error}"
    if not isinstance(arguments, dict):
        return None, "Tool arguments must decode to an object"
    rendered = ",".join(f"{key}={value!r}" for key, value in arguments.items())
    return f"{name}({rendered})", None


def model_dump(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", exclude_none=True)
    if isinstance(value, list):
        return [model_dump(item) for item in value]
    if isinstance(value, dict):
        return {key: model_dump(item) for key, item in value.items()}
    return value


def parse_chat_response(response: Any) -> dict[str, Any]:
    message = response.choices[0].message
    raw_message = model_dump(message)
    history_message: dict[str, Any] = {
        "role": "assistant",
        "content": getattr(message, "content", None),
    }
    tool_calls: list[dict[str, str]] = []
    if getattr(message, "tool_calls", None):
        history_message["tool_calls"] = []
        for call in message.tool_calls:
            call_data = {
                "id": call.id,
                "type": getattr(call, "type", "function"),
                "function": {
                    "name": call.function.name,
                    "arguments": call.function.arguments,
                },
            }
            history_message["tool_calls"].append(call_data)
            tool_calls.append(
                {
                    "id": call.id,
                    "name": call.function.name,
                    "arguments": call.function.arguments,
                }
            )
    usage = getattr(response, "usage", None)
    usage_data = model_dump(usage) if usage is not None else {}
    return {
        "history_items": [history_message],
        "history_kinds": ["assistant_tool_call" if tool_calls else "assistant_text"],
        "tool_calls": tool_calls,
        "provider_input_tokens": usage_data.get("prompt_tokens"),
        "provider_output_tokens": usage_data.get("completion_tokens"),
        "provider_usage": usage_data,
        "raw_message": raw_message,
        "provider_model": getattr(response, "model", None),
        "provider_response_id": getattr(response, "id", None),
    }


def parse_responses_response(response: Any) -> dict[str, Any]:
    output_items = [model_dump(item) for item in response.output]
    kinds: list[str] = []
    tool_calls: list[dict[str, str]] = []
    for item in output_items:
        item_type = item.get("type")
        if item_type == "function_call":
            kinds.append("assistant_tool_call")
            tool_calls.append(
                {
                    "id": item.get("call_id") or item.get("id"),
                    "name": item["name"],
                    "arguments": item.get("arguments", "{}"),
                }
            )
        elif item_type == "reasoning":
            kinds.append("assistant_reasoning")
        else:
            kinds.append("assistant_text")
    usage_data = model_dump(getattr(response, "usage", None)) or {}
    return {
        "history_items": output_items,
        "history_kinds": kinds,
        "tool_calls": tool_calls,
        "provider_input_tokens": usage_data.get("input_tokens"),
        "provider_output_tokens": usage_data.get("output_tokens"),
        "provider_usage": usage_data,
        "raw_message": output_items,
        "provider_model": getattr(response, "model", None),
        "provider_response_id": getattr(response, "id", None),
    }


def response_request(
    client: OpenAI,
    config: dict[str, Any],
    items: list[dict[str, Any]],
    tools: list[dict[str, Any]],
) -> Any:
    if config["api_style"] == "responses":
        kwargs: dict[str, Any] = {
            "model": config["model"],
            "input": items,
            "tools": tools,
            "store": False,
        }
        if "gpt-5" in config["model"].lower():
            kwargs["include"] = ["reasoning.encrypted_content"]
            kwargs["reasoning"] = {"summary": "auto"}
        return client.responses.create(**kwargs)
    return client.chat.completions.create(
        model=config["model"], messages=items, tools=tools, store=False
    )


def retry_after_seconds(error: Exception) -> float | None:
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    value = headers.get("retry-after")
    if value is None:
        return None
    try:
        return max(0.0, min(float(value), 60.0))
    except ValueError:
        return None


def query_with_retry(
    client: OpenAI,
    config: dict[str, Any],
    items: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    max_retries: int,
) -> tuple[Any, float, int]:
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        started = time.perf_counter()
        try:
            response = response_request(client, config, items, tools)
            return response, time.perf_counter() - started, attempt
        except Exception as error:  # SDK subclasses vary across compatible providers.
            last_error = error
            status = getattr(error, "status_code", None)
            if status in {400, 401, 403, 404, 422} or attempt == max_retries:
                raise
            delay = retry_after_seconds(error)
            if delay is None:
                delay = min(2 ** (attempt - 1), 30)
            print(
                f"  transient API error (attempt {attempt}/{max_retries}); "
                f"retrying in {delay:.1f}s",
                flush=True,
            )
            time.sleep(delay)
    raise RuntimeError("API retry loop exhausted") from last_error


def initial_state(
    entry: dict[str, Any],
    config: dict[str, Any],
    tools: list[dict[str, Any]],
    revision: str,
    counter: LocalTokenCounter,
) -> dict[str, Any]:
    category, scenario_text = entry["id"].rsplit("_", 1)
    dataset_path = BFCL_SOURCE / "bfcl_eval" / "data" / f"BFCL_v4_{category}.json"
    return {
        "schema_version": 1,
        "status": "partial",
        "trajectory_id": entry["id"],
        "category": category,
        "scenario_id": int(scenario_text),
        "created_at": utc_now(),
        "updated_at": utc_now(),
        "model": config["model"],
        "api_style": config["api_style"],
        "endpoint": endpoint_label(config["base_url"]),
        "key_fingerprint": key_fingerprint(config["api_key"]),
        "bfcl_commit": revision,
        "expected_bfcl_commit": SOURCE_COMMIT,
        "dataset_file_sha256": sha256_file(dataset_path),
        "source_entry_sha256": sha256_json(entry),
        "local_tokenizer": counter.encoding_name,
        "seed": stable_seed(entry["id"]),
        "source": {
            "question": deepcopy(entry["question"]),
            "initial_config": deepcopy(entry.get("initial_config", {})),
            "path": deepcopy(entry.get("path")),
            "involved_classes": deepcopy(entry["involved_classes"]),
        },
        "tools": tools,
        "messages": [],
        "message_meta": [],
        "requests": [],
        "executed_batches": [],
        "errors": [],
        "next_turn_index": 0,
        "active_turn_index": None,
        "active_step_index": 0,
        "termination_reason": None,
    }


def validate_resume(
    state: dict[str, Any], entry: dict[str, Any], config: dict[str, Any], revision: str
) -> None:
    checks = {
        "trajectory_id": entry["id"],
        "model": config["model"],
        "api_style": config["api_style"],
        "key_fingerprint": key_fingerprint(config["api_key"]),
        "bfcl_commit": revision,
        "source_entry_sha256": sha256_json(entry),
    }
    mismatches = [
        f"{name}: saved={state.get(name)!r}, current={value!r}"
        for name, value in checks.items()
        if state.get(name) != value
    ]
    if mismatches:
        raise RuntimeError("Cannot resume with changed inputs:\n" + "\n".join(mismatches))


def initialize_and_replay(state: dict[str, Any]) -> None:
    random.seed(state["seed"])
    source = state["source"]
    long_context = state["category"] == "multi_turn_long_context"
    instance_model = state.get("simulator_namespace", "private_token_scan")
    execute_multi_turn_func_call(
        [],
        source["initial_config"],
        source["involved_classes"],
        instance_model,
        state["trajectory_id"],
        long_context=long_context,
        is_evaL_run=False,
    )
    for batch in state["executed_batches"]:
        valid_calls = [item["python_call"] for item in batch["calls"] if item["python_call"]]
        if not valid_calls:
            continue
        replayed, _ = execute_multi_turn_func_call(
            valid_calls,
            source["initial_config"],
            source["involved_classes"],
            instance_model,
            state["trajectory_id"],
            long_context=long_context,
            is_evaL_run=False,
        )
        expected = [item["result"] for item in batch["calls"] if item["python_call"]]
        if replayed != expected:
            raise RuntimeError(
                f"Resume replay diverged for {state['trajectory_id']}; refusing to continue"
            )


def execute_calls(
    state: dict[str, Any], tool_calls: list[dict[str, str]]
) -> list[dict[str, Any]]:
    prepared: list[dict[str, Any]] = []
    valid_python_calls: list[str] = []
    valid_positions: list[int] = []
    for call in tool_calls:
        python_call, preparation_error = tool_call_to_python(
            call["name"], call["arguments"]
        )
        prepared.append(
            {
                **call,
                "python_call": python_call,
                "preparation_error": preparation_error,
                "result": None,
            }
        )
        if python_call:
            valid_positions.append(len(prepared) - 1)
            valid_python_calls.append(python_call)
        else:
            prepared[-1]["result"] = f"Error during execution: {preparation_error}"

    if valid_python_calls:
        source = state["source"]
        execution_results, _ = execute_multi_turn_func_call(
            valid_python_calls,
            source["initial_config"],
            source["involved_classes"],
            state.get("simulator_namespace", "private_token_scan"),
            state["trajectory_id"],
            long_context=state["category"] == "multi_turn_long_context",
            is_evaL_run=False,
        )
        for position, result in zip(valid_positions, execution_results):
            prepared[position]["result"] = result
    return prepared


def append_source_turn(state: dict[str, Any], turn_index: int) -> None:
    for item in deepcopy(state["source"]["question"][turn_index]):
        role = item.get("role")
        if role in {"system", "developer"}:
            kind = "system"
        elif role == "user":
            kind = "user"
        else:
            kind = "other"
        state["messages"].append(item)
        state["message_meta"].append(
            {"kind": kind, "turn_index": turn_index, "source": "dataset"}
        )


def append_model_items(
    state: dict[str, Any], parsed: dict[str, Any], turn_index: int
) -> None:
    for item, kind in zip(parsed["history_items"], parsed["history_kinds"]):
        state["messages"].append(item)
        state["message_meta"].append(
            {"kind": kind, "turn_index": turn_index, "source": "model"}
        )


def append_tool_results(
    state: dict[str, Any], executed: list[dict[str, Any]], turn_index: int
) -> None:
    for item in executed:
        if state["api_style"] == "responses":
            message = {
                "type": "function_call_output",
                "call_id": item["id"],
                "output": item["result"],
            }
        else:
            message = {
                "role": "tool",
                "tool_call_id": item["id"],
                "content": item["result"],
            }
        state["messages"].append(message)
        state["message_meta"].append(
            {"kind": "tool_output", "turn_index": turn_index, "source": "simulator"}
        )


def save_state(path: Path, state: dict[str, Any], api_key: str) -> None:
    state["updated_at"] = utc_now()
    atomic_write_json_gz(path, redact(state, [api_key]))


def run_trajectory(
    entry: dict[str, Any],
    path: Path,
    client: OpenAI,
    config: dict[str, Any],
    revision: str,
    counter: LocalTokenCounter,
    max_retries: int,
    state_overrides: dict[str, Any] | None = None,
) -> str:
    tools = compile_tools(entry["function"], config["api_style"])
    if path.exists():
        state = load_json_gz(path)
        validate_resume(state, entry, config, revision)
        if state["status"] in {"complete", "complete_step_limit"}:
            print(f"SKIP {entry['id']} ({state['status']})", flush=True)
            return "skipped"
    else:
        state = initial_state(entry, config, tools, revision, counter)
        if state_overrides:
            state.update(deepcopy(state_overrides))
        save_state(path, state, config["api_key"])

    if state_overrides:
        mismatches = [
            f"{name}: saved={state.get(name)!r}, current={value!r}"
            for name, value in state_overrides.items()
            if state.get(name) != value
        ]
        if mismatches:
            raise RuntimeError(
                "Cannot resume formal repetition with changed inputs:\n"
                + "\n".join(mismatches)
            )

    initialize_and_replay(state)
    number_of_turns = len(state["source"]["question"])
    print(
        f"RUN  {entry['id']} ({number_of_turns} user turns, {len(tools)} tools)",
        flush=True,
    )

    while state["next_turn_index"] < number_of_turns:
        if state["active_turn_index"] is None:
            turn_index = state["next_turn_index"]
            append_source_turn(state, turn_index)
            state["active_turn_index"] = turn_index
            state["active_step_index"] = 0
            save_state(path, state, config["api_key"])
        turn_index = int(state["active_turn_index"])
        step_index = int(state["active_step_index"])

        metrics = request_component_metrics(
            state["messages"],
            state["message_meta"],
            state["tools"],
            counter,
            state["api_style"],
            turn_index,
        )
        request_record: dict[str, Any] = {
            "request_index": len(state["requests"]),
            "turn_index": turn_index,
            "step_index": step_index,
            "requested_at": utc_now(),
            "input_items": deepcopy(state["messages"]),
            "input_item_meta": deepcopy(state["message_meta"]),
            "input_sha256": sha256_json(
                {"items": state["messages"], "tools": state["tools"]}
            ),
            "component_metrics": metrics,
        }
        print(
            f"  request {request_record['request_index']:03d} "
            f"turn={turn_index} step={step_index} "
            f"local_tool_history={metrics['tool_history_json_tokens']} tokens",
            flush=True,
        )

        try:
            response, latency, attempts = query_with_retry(
                client,
                config,
                state["messages"],
                state["tools"],
                max_retries,
            )
        except Exception as error:
            safe_error = redact(
                {
                    "at": utc_now(),
                    "request_index": request_record["request_index"],
                    "type": type(error).__name__,
                    "status_code": getattr(error, "status_code", None),
                    "message": str(error),
                },
                [config["api_key"]],
            )
            state["errors"].append(safe_error)
            state["status"] = "partial"
            save_state(path, state, config["api_key"])
            raise

        parsed = (
            parse_responses_response(response)
            if state["api_style"] == "responses"
            else parse_chat_response(response)
        )
        request_record.update(
            {
                "completed_at": utc_now(),
                "latency_seconds": latency,
                "api_attempts": attempts,
                "provider_input_tokens": parsed["provider_input_tokens"],
                "provider_output_tokens": parsed["provider_output_tokens"],
                "provider_usage": parsed["provider_usage"],
                "provider_model": parsed.get("provider_model"),
                "provider_response_id": parsed.get("provider_response_id"),
                "response": parsed["raw_message"],
                "returned_tool_call_count": len(parsed["tool_calls"]),
            }
        )
        append_model_items(state, parsed, turn_index)

        if parsed["tool_calls"]:
            executed = execute_calls(state, parsed["tool_calls"])
            request_record["tool_calls"] = executed
            state["executed_batches"].append(
                {
                    "request_index": request_record["request_index"],
                    "turn_index": turn_index,
                    "step_index": step_index,
                    "calls": deepcopy(executed),
                }
            )
            append_tool_results(state, executed, turn_index)
            state["active_step_index"] = step_index + 1
            state["requests"].append(request_record)
            if state["active_step_index"] >= MAX_TOOL_STEPS_PER_TRAJECTORY:
                state["status"] = "complete_step_limit"
                state["termination_reason"] = (
                    f"Reached {MAX_TOOL_STEPS_PER_TRAJECTORY} tool-call batches"
                )
                save_state(path, state, config["api_key"])
                print(f"DONE {entry['id']} (step limit)", flush=True)
                return "complete_step_limit"
        else:
            request_record["tool_calls"] = []
            state["requests"].append(request_record)
            state["next_turn_index"] = turn_index + 1
            state["active_turn_index"] = None
            state["active_step_index"] = 0
        save_state(path, state, config["api_key"])

    state["status"] = "complete"
    state["termination_reason"] = "All dataset user turns processed"
    save_state(path, state, config["api_key"])
    print(
        f"DONE {entry['id']} ({len(state['requests'])} requests, "
        f"{sum(len(batch['calls']) for batch in state['executed_batches'])} tool calls)",
        flush=True,
    )
    return "complete"


def main() -> None:
    args = parse_args()
    ids = selected_ids(args)
    config = load_secret_config()
    revision = source_revision()
    if revision != SOURCE_COMMIT:
        raise SystemExit(
            f"BFCL checkout changed: expected {SOURCE_COMMIT}, found {revision}"
        )
    entries = load_selected_entries(ids)
    run_dir = RUNS_DIR / args.run_name / "trajectories"
    run_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(run_dir, 0o700)
    counter = LocalTokenCounter(config["model"])
    client = OpenAI(
        api_key=config["api_key"],
        base_url=config["base_url"],
        timeout=args.timeout,
        max_retries=0,
    )

    print(
        f"Private run: {args.run_name}\n"
        f"Model: {config['model']}\n"
        f"API style: {config['api_style']}\n"
        f"Endpoint: {endpoint_label(config['base_url'])}\n"
        f"Key: {key_fingerprint(config['api_key'])}\n"
        f"Scope: {len(ids)} IDs x 2 variants = {len(entries)} trajectories",
        flush=True,
    )
    for entry in entries:
        path = run_dir / f"{entry['id']}.json.gz"
        try:
            run_trajectory(
                entry,
                path,
                client,
                config,
                revision,
                counter,
                args.max_retries,
            )
        except Exception as error:
            safe_message = redact(str(error), [config["api_key"]])
            print(
                f"ABORT {entry['id']}: {type(error).__name__}: {safe_message}",
                file=sys.stderr,
                flush=True,
            )
            raise SystemExit(2) from error


if __name__ == "__main__":
    main()
