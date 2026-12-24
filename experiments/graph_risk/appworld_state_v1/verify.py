"""Recompute the State transfer results using only the Python standard library."""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = "identity"
OLD = "state_original_risk"
ONLY = "state_v1_only"
RISK = "state_v1_risk"
SPLITS = {"train": 50, "test_normal": 40, "test_challenge": 40}
COUNTS = ("passed", "requests", "input_tokens", "output_tokens", "online_tokens")


def load(path, phase1=False):
    data = {}
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            method = row["method"]
            if phase1:
                method = {"identity": BASE, "state": OLD}.get(method)
                if not method:
                    continue
            key = row["split"], row["task_id"], method
            values = {field: int(row[field]) for field in COUNTS}
            if (key in data or values["passed"] not in (0, 1)
                    or not 1 <= values["requests"] <= 45
                    or min(values.values()) < 0
                    or values["online_tokens"] != values["input_tokens"] + values["output_tokens"]):
                raise ValueError(f"Invalid or duplicate record {key}")
            data[key] = values
    return data


def aggregate():
    data = load(HERE / "cases.csv")
    phase1 = load(HERE / "../appworld_phase1_80/cases.csv", phase1=True)
    controls = {k: v for k, v in data.items() if k[0] != "train" and k[2] in (BASE, OLD)}
    if controls != phase1:
        raise ValueError("Test controls differ from phase 1")
    tasks = {}
    for split, n in SPLITS.items():
        tasks[split] = {(s, t) for s, t, m in data if s == split and m == BASE}
        if len(tasks[split]) != n:
            raise ValueError(f"Unexpected task count in {split}")
    if len({t for _, t, _ in data}) != sum(SPLITS.values()):
        raise ValueError("Check the split assignments")
    groups = {}
    expected = set()
    tasks["test_80"] = tasks["test_normal"] | tasks["test_challenge"]
    for split, keys in tasks.items():
        totals = {}
        methods = [BASE, OLD, ONLY, RISK] if split == "train" else [BASE, OLD, RISK]
        for method in methods:
            records = {(s, t, method) for s, t in keys}
            expected.update(records)
            result = {f: sum(data[k][f] for k in records) for f in COUNTS}
            result["pass_pct"] = round(100 * result["passed"] / len(keys), 2)
            if method != BASE:
                ratio = result["online_tokens"] / totals[BASE]["online_tokens"]
                result["savings_pct"] = round(100 * (1 - ratio), 2)
            totals[method] = result
        pairs = {}
        for ref in methods[:-1]:
            paired = [(data[s, t, ref], data[s, t, RISK]) for s, t in keys]
            both = [(a, b) for a, b in paired if a["passed"] and b["passed"]]
            pairs[ref] = dict(
                gained=sum(a["passed"] < b["passed"] for a, b in paired),
                lost=sum(a["passed"] > b["passed"] for a, b in paired),
                both_pass=len(both),
                both_fail=sum(not (a["passed"] or b["passed"]) for a, b in paired),
                both_pass_reference_tokens=sum(a["online_tokens"] for a, _ in both),
                both_pass_v1_risk_tokens=sum(b["online_tokens"] for _, b in both),
            )
        groups[split] = dict(tasks=len(keys), totals=totals, v1_risk_vs=pairs)
    if set(data) != expected:
        raise ValueError("Unexpected records")
    return groups


if __name__ == "__main__":
    results = aggregate()
    if results != json.loads((HERE / "summary.json").read_text(encoding="utf-8")):
        raise SystemExit("Recomputed values differ from summary.json")
    for name, group in results.items():
        for label, stats in group["totals"].items():
            print(name, label, f"{stats['passed']}/{group['tasks']}", stats["online_tokens"])
    print("Verified the paired results and phase 1 controls.")
