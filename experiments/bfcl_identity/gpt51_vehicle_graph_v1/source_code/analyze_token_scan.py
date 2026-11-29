#!/usr/bin/env python3
"""Analyze BFCL vehicle token-scan trajectories and render distributions."""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from scan_common import (
    CATEGORIES,
    EXPECTED_SCENARIO_IDS,
    REPORTS_DIR,
    RUNS_DIR,
    atomic_write_text,
    canonical_json,
    load_json_gz,
)


os.umask(0o077)
MPL_CONFIG = REPORTS_DIR / ".matplotlib"
MPL_CONFIG.mkdir(parents=True, exist_ok=True, mode=0o700)
os.environ.setdefault("MPLCONFIGDIR", str(MPL_CONFIG))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402


PERCENTILES = (0, 25, 50, 75, 90, 95, 100)
SCREENING_THRESHOLDS = (1000, 2000, 4000, 8192)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-name", default="gpt51_vehicle_screening_v1")
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="Produce an explicitly partial report instead of requiring 100 complete trajectories",
    )
    return parser.parse_args()


def finite(values: Iterable[Any]) -> list[float]:
    result: list[float] = []
    for value in values:
        if value is None:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            result.append(number)
    return result


def distribution(values: Iterable[Any]) -> dict[str, float | int | None]:
    numbers = finite(values)
    if not numbers:
        return {"n": 0, "mean": None, **{f"p{p}": None for p in PERCENTILES}}
    array = np.asarray(numbers, dtype=float)
    result: dict[str, float | int | None] = {
        "n": len(numbers),
        "mean": float(array.mean()),
    }
    for percentile in PERCENTILES:
        result[f"p{percentile}"] = float(np.percentile(array, percentile))
    return result


def flatten_request(state: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    metrics = request.get("component_metrics", {})
    provider_input = request.get("provider_input_tokens")
    tool_history = metrics.get("tool_history_json_tokens")
    conversation_history = metrics.get("conversation_history_json_tokens")
    return {
        "trajectory_id": state["trajectory_id"],
        "category": state["category"],
        "variant": "Long Context" if "long_context" in state["category"] else "Base",
        "scenario_id": state["scenario_id"],
        "trajectory_status": state["status"],
        "request_index": request["request_index"],
        "turn_index": request["turn_index"],
        "step_index": request["step_index"],
        "provider_input_tokens": provider_input,
        "provider_output_tokens": request.get("provider_output_tokens"),
        "system_content_tokens": metrics.get("system_content_tokens"),
        "system_json_tokens": metrics.get("system_json_tokens"),
        "system_message_count": metrics.get("system_message_count"),
        "tool_schema_json_tokens": metrics.get("tool_schema_json_tokens"),
        "task_text_json_tokens": metrics.get("task_text_json_tokens"),
        "current_user_json_tokens": metrics.get("current_user_json_tokens"),
        "prior_user_json_tokens": metrics.get("prior_user_json_tokens"),
        "assistant_tool_call_json_tokens": metrics.get(
            "assistant_tool_call_json_tokens"
        ),
        "tool_output_json_tokens": metrics.get("tool_output_json_tokens"),
        "assistant_text_json_tokens": metrics.get("assistant_text_json_tokens"),
        "assistant_reasoning_json_tokens": metrics.get(
            "assistant_reasoning_json_tokens"
        ),
        "tool_history_json_tokens": tool_history,
        "conversation_history_json_tokens": conversation_history,
        "local_full_payload_json_tokens": metrics.get(
            "local_full_payload_json_tokens"
        ),
        "returned_tool_call_count": request.get("returned_tool_call_count", 0),
        "latency_seconds": request.get("latency_seconds"),
        "history_share_of_provider_input": (
            tool_history / provider_input
            if provider_input and tool_history is not None
            else None
        ),
        "crosses_8192_provider_tokens": (
            provider_input > 8192 if provider_input is not None else None
        ),
        "local_tokenizer": metrics.get("local_tokenizer"),
        "component_counting_method": metrics.get("component_counting_method"),
    }


def choose_boundary(request_rows: list[dict[str, Any]]) -> dict[str, Any]:
    for row in request_rows:
        if (
            row.get("provider_input_tokens") is not None
            and row["provider_input_tokens"] > 8192
        ):
            return {
                "boundary_method": "first_request_over_8192",
                "boundary_request_index": row["request_index"],
                "boundary_reason": None,
            }

    total_calls = sum(int(row.get("returned_tool_call_count") or 0) for row in request_rows)
    if total_calls < 3:
        return {
            "boundary_method": "none",
            "boundary_request_index": None,
            "boundary_reason": f"Only {total_calls} tool calls; fewer than 3",
        }

    third_last_ordinal = total_calls - 2
    cumulative = 0
    for row in request_rows:
        cumulative += int(row.get("returned_tool_call_count") or 0)
        if cumulative >= third_last_ordinal:
            return {
                "boundary_method": "request_before_third_last_tool_call",
                "boundary_request_index": row["request_index"],
                "boundary_reason": None,
            }
    raise AssertionError("Third-last tool call boundary was not found")


def trajectory_row(
    state: dict[str, Any], request_rows: list[dict[str, Any]]
) -> dict[str, Any]:
    boundary = choose_boundary(request_rows) if request_rows else {
        "boundary_method": "none",
        "boundary_request_index": None,
        "boundary_reason": "No successful API requests",
    }
    by_index = {row["request_index"]: row for row in request_rows}
    boundary_row = by_index.get(boundary["boundary_request_index"])
    provider_inputs = finite(row["provider_input_tokens"] for row in request_rows)
    tool_histories = finite(row["tool_history_json_tokens"] for row in request_rows)
    conversation_histories = finite(
        row["conversation_history_json_tokens"] for row in request_rows
    )
    system_tokens = finite(row["system_content_tokens"] for row in request_rows)
    tool_schema_tokens = finite(row["tool_schema_json_tokens"] for row in request_rows)
    total_calls = sum(int(row.get("returned_tool_call_count") or 0) for row in request_rows)
    involved_classes = state.get("source", {}).get("involved_classes", [])

    result: dict[str, Any] = {
        "trajectory_id": state["trajectory_id"],
        "category": state["category"],
        "variant": "Long Context" if "long_context" in state["category"] else "Base",
        "scenario_id": state["scenario_id"],
        "status": state["status"],
        "termination_reason": state.get("termination_reason"),
        "model": state.get("model"),
        "api_style": state.get("api_style"),
        "bfcl_commit": state.get("bfcl_commit"),
        "local_tokenizer": state.get("local_tokenizer"),
        "involved_classes": ";".join(involved_classes),
        "tool_count": len(state.get("tools", [])),
        "request_count": len(request_rows),
        "tool_call_count": total_calls,
        "max_provider_input_tokens": max(provider_inputs) if provider_inputs else None,
        "final_provider_input_tokens": provider_inputs[-1] if provider_inputs else None,
        "max_tool_history_json_tokens": max(tool_histories) if tool_histories else None,
        "final_tool_history_json_tokens": tool_histories[-1] if tool_histories else None,
        "max_conversation_history_json_tokens": (
            max(conversation_histories) if conversation_histories else None
        ),
        "max_system_content_tokens": max(system_tokens) if system_tokens else None,
        "tool_schema_json_tokens": tool_schema_tokens[0] if tool_schema_tokens else None,
        **boundary,
        "boundary_provider_input_tokens": (
            boundary_row["provider_input_tokens"] if boundary_row else None
        ),
        "boundary_system_content_tokens": (
            boundary_row["system_content_tokens"] if boundary_row else None
        ),
        "boundary_tool_schema_json_tokens": (
            boundary_row["tool_schema_json_tokens"] if boundary_row else None
        ),
        "boundary_task_text_json_tokens": (
            boundary_row["task_text_json_tokens"] if boundary_row else None
        ),
        "boundary_tool_history_json_tokens": (
            boundary_row["tool_history_json_tokens"] if boundary_row else None
        ),
        "boundary_conversation_history_json_tokens": (
            boundary_row["conversation_history_json_tokens"] if boundary_row else None
        ),
    }
    for threshold in SCREENING_THRESHOLDS:
        result[f"max_tool_history_ge_{threshold}"] = (
            result["max_tool_history_json_tokens"] >= threshold
            if result["max_tool_history_json_tokens"] is not None
            else None
        )
        result[f"boundary_tool_history_ge_{threshold}"] = (
            result["boundary_tool_history_json_tokens"] >= threshold
            if result["boundary_tool_history_json_tokens"] is not None
            else None
        )
    return result


def build_scenario_ranking(
    trajectories: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Rank the 50 scenario families while keeping Base and Long Context separate."""
    grouped: dict[int, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in trajectories:
        grouped[int(row["scenario_id"])][row["variant"]] = row

    ranking: list[dict[str, Any]] = []
    for scenario_id, variants in grouped.items():
        base = variants.get("Base", {})
        long_context = variants.get("Long Context", {})
        base_history = base.get("max_tool_history_json_tokens")
        long_history = long_context.get("max_tool_history_json_tokens")
        family_values = finite([base_history, long_history])
        ranking.append(
            {
                "scenario_id": scenario_id,
                "involved_classes": (
                    long_context.get("involved_classes")
                    or base.get("involved_classes")
                ),
                "tool_count": long_context.get("tool_count") or base.get("tool_count"),
                "base_status": base.get("status"),
                "long_context_status": long_context.get("status"),
                "base_max_tool_history_json_tokens": base_history,
                "long_context_max_tool_history_json_tokens": long_history,
                "family_max_tool_history_json_tokens": (
                    max(family_values) if family_values else None
                ),
                "base_max_provider_input_tokens": base.get(
                    "max_provider_input_tokens"
                ),
                "long_context_max_provider_input_tokens": long_context.get(
                    "max_provider_input_tokens"
                ),
                "max_explicit_system_content_tokens": max(
                    finite(
                        [
                            base.get("max_system_content_tokens"),
                            long_context.get("max_system_content_tokens"),
                        ]
                    )
                    or [0]
                ),
            }
        )

    ranking.sort(
        key=lambda row: (
            row["family_max_tool_history_json_tokens"]
            if row["family_max_tool_history_json_tokens"] is not None
            else -1,
            row["long_context_max_tool_history_json_tokens"]
            if row["long_context_max_tool_history_json_tokens"] is not None
            else -1,
            -row["scenario_id"],
        ),
        reverse=True,
    )
    for rank, row in enumerate(ranking, 1):
        row["history_rank"] = rank
        row["top20_by_history"] = rank <= 20
    return ranking


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        atomic_write_text(path, "")
        return
    fieldnames: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                fieldnames.append(key)
                seen.add(key)
    from io import StringIO

    buffer = StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    atomic_write_text(path, buffer.getvalue())


def grouped_distributions(
    rows: list[dict[str, Any]], metrics: list[str]
) -> dict[str, Any]:
    output: dict[str, Any] = {}
    groups = {
        "all": rows,
        "base": [row for row in rows if row["variant"] == "Base"],
        "long_context": [row for row in rows if row["variant"] == "Long Context"],
    }
    for group_name, group_rows in groups.items():
        output[group_name] = {
            metric: distribution(row.get(metric) for row in group_rows)
            for metric in metrics
        }
    return output


def format_number(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    number = float(value)
    if number.is_integer():
        return f"{int(number):,}"
    return f"{number:,.1f}"


def markdown_table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    lines.extend(
        "| " + " | ".join(format_number(value) if not isinstance(value, str) else value for value in row) + " |"
        for row in rows
    )
    return "\n".join(lines)


def render_chart(report_dir: Path, rows: list[dict[str, Any]]) -> None:
    complete = [
        row
        for row in rows
        if row["status"] in {"complete", "complete_step_limit"}
        and row.get("max_tool_history_json_tokens") is not None
    ]
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2), constrained_layout=True)
    colors = {"Base": "#3B6FB6", "Long Context": "#D97732"}

    all_values = [row["max_tool_history_json_tokens"] for row in complete]
    if all_values:
        upper = max(all_values)
        bins = np.linspace(0, upper if upper > 0 else 1, 18)
        for variant in ("Base", "Long Context"):
            values = [
                row["max_tool_history_json_tokens"]
                for row in complete
                if row["variant"] == variant
            ]
            axes[0].hist(
                values,
                bins=bins,
                alpha=0.58,
                color=colors[variant],
                label=f"{variant} (n={len(values)})",
            )
        axes[0].set_xlabel("Maximum visible tool-history tokens per trajectory (local)")
        axes[0].set_ylabel("Trajectories")
        axes[0].set_title("Distribution")
        axes[0].legend()

        for variant in ("Base", "Long Context"):
            values = sorted(
                row["max_tool_history_json_tokens"]
                for row in complete
                if row["variant"] == variant
            )
            if values:
                y = np.arange(1, len(values) + 1) / len(values)
                axes[1].step(
                    values,
                    y,
                    where="post",
                    color=colors[variant],
                    linewidth=2,
                    label=variant,
                )
        for threshold in SCREENING_THRESHOLDS:
            axes[1].axvline(threshold, color="#777777", alpha=0.25, linewidth=1)
        axes[1].set_xlabel("Maximum visible tool-history tokens per trajectory (local)")
        axes[1].set_ylabel("Cumulative share")
        axes[1].set_ylim(0, 1.02)
        axes[1].set_title("Empirical CDF")
        axes[1].legend()
    else:
        for axis in axes:
            axis.text(0.5, 0.5, "No complete trajectories", ha="center", va="center")
            axis.set_axis_off()

    fig.suptitle("BFCL Vehicle Control — GPT-5.1 history-token screening")
    output = report_dir / "tool_history_distribution.png"
    fig.savefig(output, dpi=180)
    plt.close(fig)
    os.chmod(output, 0o600)


def make_report(
    trajectories: list[dict[str, Any]],
    request_rows: list[dict[str, Any]],
    summary: dict[str, Any],
    scenario_ranking: list[dict[str, Any]],
) -> str:
    complete = [
        row for row in trajectories if row["status"] in {"complete", "complete_step_limit"}
    ]
    status_counts = Counter(row["status"] for row in trajectories)
    lines = [
        "# GPT-5.1 车辆控制题 history token 初筛",
        "",
        f"覆盖：{len(trajectories)}/100 条轨迹文件；完整或达到预设步数上限：{len(complete)}/100。",
        "",
        "## 口径",
        "",
        "- `provider_input_tokens` 是 API usage 返回的完整输入 token，作为完整请求的权威计数。",
        "- `system_content_tokens` 只统计客户端实际发送、可见的 system/developer 文本；服务商内部隐藏提示不可观测，不能反推到 system prompt。",
        "- `tool_schema_json_tokens`、`tool_history_json_tokens` 等为本地 tokenizer 对规范化 JSON 的分项计数，用于比较分布；它们不等于服务端模板化后的精确分项。",
        "- `tool_history` 仅指要被转图/压缩的工具调用与工具返回；用户任务文本另计，不混入这个分母。",
        "",
        "## 运行状态",
        "",
        markdown_table(
            ["状态", "轨迹数"],
            [[status, count] for status, count in sorted(status_counts.items())],
        ),
        "",
    ]

    metrics = summary["trajectory_distributions"]
    lines.extend(["## 每条轨迹的最大 tool history", ""])
    table_rows: list[list[Any]] = []
    for group_name, label in (("all", "全部"), ("base", "Base"), ("long_context", "Long Context")):
        item = metrics[group_name]["max_tool_history_json_tokens"]
        table_rows.append(
            [
                label,
                item["n"],
                item["p25"],
                item["p50"],
                item["p75"],
                item["p90"],
                item["p95"],
                item["p100"],
            ]
        )
    lines.extend(
        [
            markdown_table(
                ["分组", "n", "P25", "P50", "P75", "P90", "P95", "Max"],
                table_rows,
            ),
            "",
            "## 固定输入与显式 system prompt",
            "",
        ]
    )
    fixed_rows: list[list[Any]] = []
    for group_name, label in (("all", "全部"), ("base", "Base"), ("long_context", "Long Context")):
        system = metrics[group_name]["max_system_content_tokens"]
        tools = metrics[group_name]["tool_schema_json_tokens"]
        full = metrics[group_name]["max_provider_input_tokens"]
        fixed_rows.append(
            [label, system["p50"], system["p100"], tools["p50"], tools["p95"], full["p50"], full["p95"]]
        )
    lines.extend(
        [
            markdown_table(
                [
                    "分组",
                    "System P50",
                    "System Max",
                    "Tools P50",
                    "Tools P95",
                    "完整输入 P50",
                    "完整输入 P95",
                ],
                fixed_rows,
            ),
            "",
            "## 候选筛选阈值（未替你做最终删选）",
            "",
        ]
    )
    threshold_rows: list[list[Any]] = []
    for threshold in SCREENING_THRESHOLDS:
        eligible = sum(
            row.get(f"max_tool_history_ge_{threshold}") is True for row in complete
        )
        boundary_eligible = sum(
            row.get(f"boundary_tool_history_ge_{threshold}") is True for row in complete
        )
        boundary_defined = sum(
            row.get("boundary_tool_history_json_tokens") is not None for row in complete
        )
        threshold_rows.append(
            [f">= {threshold:,}", eligible, len(complete), boundary_eligible, boundary_defined]
        )
    lines.extend(
        [
            markdown_table(
                ["Tool history 阈值", "按轨迹最大值满足", "完整轨迹", "按协议边界满足", "有边界轨迹"],
                threshold_rows,
            ),
            "",
            "这里同时给出 1k/2k/4k/8k，避免在看分布前暗自决定“太少”的阈值。正式入选应使用 `tool_history`，而不是被固定 tools schema 撑大的完整输入。",
            "",
            "## 20 个 scenario family 的长度候选",
            "",
            "下面只按 Base/Long Context 两种形式中的最大 `tool_history` 排名，适合用来做第一轮候选；它不是最终质量筛选，后续仍应检查图转换和答案正确性。",
            "",
            markdown_table(
                ["Rank", "ID", "API classes", "Tools", "Base max", "Long max", "Long full input max"],
                [
                    [
                        row["history_rank"],
                        row["scenario_id"],
                        row["involved_classes"],
                        row["tool_count"],
                        row["base_max_tool_history_json_tokens"],
                        row["long_context_max_tool_history_json_tokens"],
                        row["long_context_max_provider_input_tokens"],
                    ]
                    for row in scenario_ranking[:20]
                ],
            ),
            "",
            "![tool history 分布](tool_history_distribution.png)",
            "",
            "## 文件",
            "",
            "- `requests.csv`：逐请求计数。",
            "- `trajectories.csv`：逐轨迹最大值、终值与协议边界。",
            "- `scenario_ranking.csv`：50 个 scenario family 的 Base/Long Context 对照、API class mix 与长度排名。",
            "- `summary.json`：机器可读汇总。",
            "- `tool_history_distribution.png`：Base/Long Context 的直方图与 ECDF。",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    args = parse_args()
    trajectory_dir = RUNS_DIR / args.run_name / "trajectories"
    paths = sorted(trajectory_dir.glob("*.json.gz"))
    if not paths:
        raise SystemExit(f"No trajectories found in {trajectory_dir}")

    expected_ids = {
        f"{category}_{scenario_id}"
        for category in CATEGORIES
        for scenario_id in EXPECTED_SCENARIO_IDS
    }
    states = [load_json_gz(path) for path in paths]
    actual_ids = {state["trajectory_id"] for state in states}
    duplicate_ids = [
        trajectory_id
        for trajectory_id, count in Counter(state["trajectory_id"] for state in states).items()
        if count > 1
    ]
    if duplicate_ids:
        raise SystemExit(f"Duplicate trajectories: {duplicate_ids}")

    request_rows: list[dict[str, Any]] = []
    trajectories: list[dict[str, Any]] = []
    for state in sorted(states, key=lambda item: (item["scenario_id"], item["category"])):
        rows = [flatten_request(state, request) for request in state.get("requests", [])]
        request_rows.extend(rows)
        trajectories.append(trajectory_row(state, rows))
    scenario_ranking = build_scenario_ranking(trajectories)

    complete_count = sum(
        row["status"] in {"complete", "complete_step_limit"} for row in trajectories
    )
    missing_ids = sorted(expected_ids - actual_ids)
    unexpected_ids = sorted(actual_ids - expected_ids)
    if not args.allow_partial and (missing_ids or unexpected_ids or complete_count != 100):
        raise SystemExit(
            "Full report requires exactly 100 complete trajectories. "
            f"found={len(trajectories)}, complete={complete_count}, "
            f"missing={len(missing_ids)}, unexpected={len(unexpected_ids)}. "
            "Use --allow-partial only for smoke-test diagnostics."
        )

    trajectory_metrics = [
        "max_tool_history_json_tokens",
        "boundary_tool_history_json_tokens",
        "max_conversation_history_json_tokens",
        "max_system_content_tokens",
        "tool_schema_json_tokens",
        "max_provider_input_tokens",
        "boundary_provider_input_tokens",
    ]
    request_metrics = [
        "provider_input_tokens",
        "system_content_tokens",
        "tool_schema_json_tokens",
        "tool_history_json_tokens",
        "conversation_history_json_tokens",
    ]
    summary = {
        "schema_version": 1,
        "run_name": args.run_name,
        "coverage": {
            "expected": 100,
            "trajectory_files": len(trajectories),
            "complete_or_step_limit": complete_count,
            "missing_ids": missing_ids,
            "unexpected_ids": unexpected_ids,
            "status_counts": dict(Counter(row["status"] for row in trajectories)),
        },
        "counting_notes": {
            "provider": "API usage full-input count; authoritative for total request size",
            "components": "tiktoken over canonical compact JSON; comparative, not exact provider framing",
            "system": "client-visible system/developer content only; provider-hidden prompt is unobservable",
            "tool_history": "assistant tool-call objects plus tool-result objects only",
        },
        "trajectory_distributions": grouped_distributions(
            trajectories, trajectory_metrics
        ),
        "request_distributions": grouped_distributions(request_rows, request_metrics),
        "scenario_ranking": {
            "method": "descending max tool-history tokens across Base and Long Context",
            "top20_ids": [row["scenario_id"] for row in scenario_ranking[:20]],
            "top20_cutoff_tokens": (
                scenario_ranking[19]["family_max_tool_history_json_tokens"]
                if len(scenario_ranking) >= 20
                else None
            ),
        },
    }

    report_dir = REPORTS_DIR / args.run_name
    report_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(report_dir, 0o700)
    write_csv(report_dir / "requests.csv", request_rows)
    write_csv(report_dir / "trajectories.csv", trajectories)
    write_csv(report_dir / "scenario_ranking.csv", scenario_ranking)
    atomic_write_text(
        report_dir / "summary.json",
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    render_chart(report_dir, trajectories)
    report = make_report(trajectories, request_rows, summary, scenario_ranking)
    atomic_write_text(report_dir / "summary.md", report)
    print(f"Report written to {report_dir}")
    print(
        canonical_json(
            {
                "trajectory_files": len(trajectories),
                "complete_or_step_limit": complete_count,
                "missing": len(missing_ids),
                "report": str(report_dir / "summary.md"),
            }
        )
    )


if __name__ == "__main__":
    main()
