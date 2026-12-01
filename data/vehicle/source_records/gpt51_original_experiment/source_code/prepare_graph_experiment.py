#!/usr/bin/env python3
"""Freeze the GPT-5.1 vehicle graph-experiment selection manifest."""

from __future__ import annotations

import csv
import json
import os
import random
from datetime import datetime, timezone
from pathlib import Path

from scan_common import ROOT, atomic_write_text, sha256_file


os.umask(0o077)

EXPERIMENT_NAME = "gpt51_vehicle_graph_v1"
SELECTION_SEED = 20261128
TOP_K = 25
TRAIN_K = 20
RANKING_PATH = (
    ROOT
    / "reports"
    / "gpt51_vehicle_screening_v1"
    / "scenario_ranking.csv"
)
PLANNED_CSV = Path(
    "/home/sliang85/.codex/attachments/6c142067-3497-43f8-b41e-52de3120823f/"
    "bfcl-v4-planned-400.csv"
)
EXPERIMENT_DIR = ROOT / "experiments" / EXPERIMENT_NAME
MANIFEST_PATH = EXPERIMENT_DIR / "manifest.json"
SELECTION_CSV_PATH = EXPERIMENT_DIR / "selection.csv"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_rows() -> list[dict[str, str]]:
    with RANKING_PATH.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != 50:
        raise RuntimeError(f"Expected 50 vehicle scenario rows, found {len(rows)}")
    ids = [int(row["scenario_id"]) for row in rows]
    if len(set(ids)) != 50 or set(ids) != set(range(50, 100)):
        raise RuntimeError("Screening ranking does not contain unique IDs 50-99")
    for row in rows:
        if row["base_status"] != "complete" or row["long_context_status"] != "complete":
            raise RuntimeError(f"Incomplete screening pair for scenario {row['scenario_id']}")
        if "VehicleControlAPI" not in row["involved_classes"]:
            raise RuntimeError(f"Non-vehicle row in ranking: {row['scenario_id']}")
    return rows


def planned_lookup() -> dict[int, dict[str, str]]:
    with PLANNED_CSV.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    result: dict[int, dict[str, str]] = {}
    for row in rows:
        scenario_id = int(row["场景编号"])
        if 50 <= scenario_id <= 99:
            if row["主领域"] != "车辆控制":
                raise RuntimeError(
                    f"Scenario {scenario_id} is not marked 车辆控制 in planned CSV"
                )
            result[scenario_id] = row
    if set(result) != set(range(50, 100)):
        raise RuntimeError("Planned CSV vehicle section does not contain IDs 50-99")
    return result


def build_manifest() -> dict:
    rows = read_rows()
    planned = planned_lookup()
    ranked = sorted(
        rows,
        key=lambda row: (
            -float(row["long_context_max_tool_history_json_tokens"]),
            int(row["scenario_id"]),
        ),
    )
    top = ranked[:TOP_K]
    top_ids = [int(row["scenario_id"]) for row in top]
    training_ids = sorted(random.Random(SELECTION_SEED).sample(top_ids, TRAIN_K))
    heldout_ids = sorted(set(top_ids) - set(training_ids))

    cases = []
    for history_rank, row in enumerate(top, 1):
        scenario_id = int(row["scenario_id"])
        mapping = planned[scenario_id]
        split = "training" if scenario_id in training_ids else "heldout_final"
        cases.append(
            {
                "scenario_id": scenario_id,
                "split": split,
                "selection_rank_by_long_context_history": history_rank,
                "base_id": mapping["Multi-turn Base 题目 ID"],
                "long_context_id": mapping["Multi-turn + Long Context 题目 ID"],
                "base_user_turns": int(mapping["Base 用户轮数"]),
                "long_context_user_turns": int(mapping["Long Context 用户轮数"]),
                "involved_classes": row["involved_classes"].split(";"),
                "screening_base_max_tool_history_json_tokens": int(
                    float(row["base_max_tool_history_json_tokens"])
                ),
                "screening_long_context_max_tool_history_json_tokens": int(
                    float(row["long_context_max_tool_history_json_tokens"])
                ),
                "screening_base_max_provider_input_tokens": int(
                    float(row["base_max_provider_input_tokens"])
                ),
                "screening_long_context_max_provider_input_tokens": int(
                    float(row["long_context_max_provider_input_tokens"])
                ),
            }
        )

    return {
        "schema_version": 1,
        "experiment_name": EXPERIMENT_NAME,
        "created_at": utc_now(),
        "domain": "Vehicle Control",
        "selection_metric": "screening Long Context maximum visible tool-history JSON tokens",
        "selection_count": TOP_K,
        "training_count": TRAIN_K,
        "heldout_final_count": TOP_K - TRAIN_K,
        "split_method": "fixed-seed simple random sample of 20 scenario families from selected top 25",
        "split_seed": SELECTION_SEED,
        "pairing_rule": "Base and Long Context versions of one scenario always share a split",
        "identity_repetitions_per_use_case": 3,
        "screening_identity_reused_as_repetition": 0,
        "new_identity_repetitions": [1, 2],
        "training_scenario_ids": training_ids,
        "heldout_final_scenario_ids": heldout_ids,
        "source_files": {
            "screening_ranking": str(RANKING_PATH),
            "screening_ranking_sha256": sha256_file(RANKING_PATH),
            "planned_csv": str(PLANNED_CSV),
            "planned_csv_sha256": sha256_file(PLANNED_CSV),
        },
        "cases": cases,
    }


def comparable(manifest: dict) -> dict:
    ignored = {"created_at"}
    return {key: value for key, value in manifest.items() if key not in ignored}


def write_selection_csv(manifest: dict) -> None:
    fields = [
        "scenario_id",
        "split",
        "selection_rank_by_long_context_history",
        "base_id",
        "long_context_id",
        "base_user_turns",
        "long_context_user_turns",
        "screening_base_max_tool_history_json_tokens",
        "screening_long_context_max_tool_history_json_tokens",
        "screening_base_max_provider_input_tokens",
        "screening_long_context_max_provider_input_tokens",
        "involved_classes",
    ]
    from io import StringIO

    buffer = StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    for case in manifest["cases"]:
        row = dict(case)
        row["involved_classes"] = ";".join(row["involved_classes"])
        writer.writerow({key: row[key] for key in fields})
    atomic_write_text(SELECTION_CSV_PATH, buffer.getvalue())


def main() -> None:
    EXPERIMENT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(EXPERIMENT_DIR, 0o700)
    proposed = build_manifest()
    if MANIFEST_PATH.exists():
        existing = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        if comparable(existing) != comparable(proposed):
            raise SystemExit(
                "Refusing to change the already-frozen experiment manifest"
            )
        manifest = existing
        print(f"Manifest already frozen: {MANIFEST_PATH}")
    else:
        atomic_write_text(
            MANIFEST_PATH,
            json.dumps(proposed, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        )
        manifest = proposed
        print(f"Frozen manifest: {MANIFEST_PATH}")
    write_selection_csv(manifest)
    print(f"Training IDs: {manifest['training_scenario_ids']}")
    print(f"Held-out IDs: {manifest['heldout_final_scenario_ids']}")


if __name__ == "__main__":
    main()
