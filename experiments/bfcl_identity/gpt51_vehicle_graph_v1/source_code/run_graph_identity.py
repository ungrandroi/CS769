#!/usr/bin/env python3
"""Run the two additional Identity repetitions for the frozen training split."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from scan_common import (
    ROOT,
    RUNS_DIR,
    SOURCE_COMMIT,
    LocalTokenCounter,
    load_json_gz,
    load_secret_config,
    sha256_json,
)
from run_vehicle_token_scan import (
    OpenAI,
    endpoint_label,
    key_fingerprint,
    load_selected_entries,
    run_trajectory,
    save_state,
    source_revision,
)


os.umask(0o077)

EXPERIMENT_NAME = "gpt51_vehicle_graph_v1"
MANIFEST_PATH = ROOT / "experiments" / EXPERIMENT_NAME / "manifest.json"
SCREENING_DIR = RUNS_DIR / "gpt51_vehicle_screening_v1" / "trajectories"
IDENTITY_DIR = RUNS_DIR / EXPERIMENT_NAME / "identity"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ids",
        help="Optional comma-separated subset of frozen training scenario IDs",
    )
    parser.add_argument(
        "--repetitions",
        default="1,2",
        help="Comma-separated new repetitions to run; repetition 0 is imported",
    )
    parser.add_argument("--max-retries", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=180.0)
    return parser.parse_args()


def parse_ints(value: str) -> list[int]:
    try:
        return sorted({int(item.strip()) for item in value.split(",") if item.strip()})
    except ValueError as error:
        raise SystemExit(f"Invalid integer list: {value!r}") from error


def import_screening_repetition(
    entry_id: str, destination: Path, config: dict, revision: str
) -> None:
    if destination.exists():
        state = load_json_gz(destination)
        if state.get("repetition_index") != 0:
            raise RuntimeError(f"Unexpected repetition metadata in {destination}")
        return
    source = SCREENING_DIR / f"{entry_id}.json.gz"
    if not source.exists():
        raise FileNotFoundError(f"Missing screening Identity: {source}")
    state = load_json_gz(source)
    checks = {
        "status": "complete",
        "model": config["model"],
        "api_style": config["api_style"],
        "endpoint": endpoint_label(config["base_url"]),
        "key_fingerprint": key_fingerprint(config["api_key"]),
        "bfcl_commit": revision,
    }
    mismatches = [
        f"{name}: screening={state.get(name)!r}, current={value!r}"
        for name, value in checks.items()
        if state.get(name) != value
    ]
    if mismatches:
        raise RuntimeError(
            f"Cannot reuse screening Identity for {entry_id}:\n" + "\n".join(mismatches)
        )
    state.update(
        {
            "formal_experiment": EXPERIMENT_NAME,
            "repetition_index": 0,
            "repetition_order": 0,
            "identity_mode": "full_original_history",
            "provenance": {
                "kind": "reused_screening_identity",
                "source_path": str(source),
                "reason": "same model, API style, endpoint, BFCL revision, dataset entry, and full-history protocol",
            },
        }
    )
    save_state(destination, state, config["api_key"])


def main() -> None:
    args = parse_args()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    training_ids = list(manifest["training_scenario_ids"])
    ids = parse_ints(args.ids) if args.ids else training_ids
    invalid = sorted(set(ids) - set(training_ids))
    if invalid:
        raise SystemExit(f"IDs are not in the frozen training split: {invalid}")
    repetitions = parse_ints(args.repetitions)
    if any(rep not in {1, 2} for rep in repetitions):
        raise SystemExit("Only new repetitions 1 and 2 may be run")

    config = load_secret_config()
    revision = source_revision()
    if revision != SOURCE_COMMIT:
        raise SystemExit(
            f"BFCL checkout changed: expected {SOURCE_COMMIT}, found {revision}"
        )
    entries = load_selected_entries(ids)
    IDENTITY_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(IDENTITY_DIR, 0o700)
    counter = LocalTokenCounter(config["model"])
    client = OpenAI(
        api_key=config["api_key"],
        base_url=config["base_url"],
        timeout=args.timeout,
        max_retries=0,
    )

    print(
        f"Formal experiment: {EXPERIMENT_NAME}\n"
        f"Model: {config['model']}\n"
        f"API style: {config['api_style']}\n"
        f"Scope: {len(ids)} scenario pairs x 2 variants x "
        f"{len(repetitions)} new repetitions",
        flush=True,
    )
    for entry in entries:
        case_dir = IDENTITY_DIR / entry["id"]
        case_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(case_dir, 0o700)
        rep0_path = case_dir / "rep_0.json.gz"
        import_screening_repetition(entry["id"], rep0_path, config, revision)
        for repetition in repetitions:
            path = case_dir / f"rep_{repetition}.json.gz"
            seed = int(
                sha256_json(
                    {
                        "experiment": EXPERIMENT_NAME,
                        "entry_id": entry["id"],
                        "repetition": repetition,
                        "seed": 20261128,
                    }
                )[:8],
                16,
            )
            overrides = {
                "formal_experiment": EXPERIMENT_NAME,
                "repetition_index": repetition,
                "repetition_order": repetition,
                "identity_mode": "full_original_history",
                "simulator_namespace": f"{EXPERIMENT_NAME}_rep_{repetition}",
                "seed": seed,
                "provenance": {
                    "kind": "formal_identity_run",
                    "source_path": None,
                },
            }
            run_trajectory(
                entry,
                path,
                client,
                config,
                revision,
                counter,
                args.max_retries,
                state_overrides=overrides,
            )


if __name__ == "__main__":
    main()
