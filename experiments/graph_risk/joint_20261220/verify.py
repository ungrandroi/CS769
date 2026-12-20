"""Recompute the published comparisons from individual outcomes, using Python 3."""
import csv
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def totals(rows):
    return sum(passed for passed, _ in rows), sum(tokens for _, tokens in rows)


def outcomes(rows, key):
    values = {}
    for row in rows:
        result = row[key]
        check(result["status"] == "complete", f"Incomplete {key}")
        values[row["number"]] = (result["passed"], result["total_tokens"])
    return values


def cohort(rows, key):
    domains = {r[key]: r["domain"] for r in rows}
    check(len(domains) == len(rows) == 40, "Expected 40 distinct questions")
    check(Counter(domains.values()) == dict.fromkeys(
        ["filesystem", "vehicle", "trading", "travel"], 10), "Unbalanced test set")
    return domains


def main():
    runs = json.loads((ROOT / "runs.json").read_text())
    reports = {name: json.loads((RESULTS / run["report"]).read_text())
               for name, run in runs.items()}
    state = reports["state"]["questions"]
    domains = cohort(state, "number")
    identity = outcomes(state, "identity")
    methods = {"Identity": identity}
    for name in ("state", "event"):
        rows = reports[name]["questions"]
        check(cohort(rows, "number") == domains, f"{name} question mismatch")
        check(outcomes(rows, "identity") == identity, "Identity mismatch")
        methods[name + " oracle"] = outcomes(rows, name + "_oracle")
        methods[name] = outcomes(rows, name + "_graph_risk")

    evidence = reports["evidence"]
    rows = evidence["test"]["outcomes"]
    check(cohort(rows, "question") == domains, "Evidence question mismatch")
    for prefix in ("oracle_", ""):
        name = "evidence oracle" if prefix else "evidence"
        methods[name] = {r["question"]: (r[prefix + "passed"], r[prefix + "solver_tokens"])
                         for r in rows}
    expected = {"Identity": (25, 2814439), "state oracle": (30, 1903138),
                "state": (27, 1911515), "event oracle": (28, 1846363),
                "event": (25, 1807962), "evidence oracle": (29, 1650666),
                "evidence": (26, 1660512)}
    for name, scores in methods.items():
        passes, tokens = totals(scores.values())
        check((passes, tokens) == expected[name], f"{name} total mismatch")
        print(f"{name:16s} {passes}/40  {tokens:,} solver tokens")
    for name, report in reports.items():
        test = report["test"].get("metrics", report["test"])
        check((test["passed"], test.get("actual_total_tokens", test.get("solver_tokens")))
              == expected[name], f"{name} summary mismatch")

    with (RESULTS / "evidence_matched_38_20261220.csv").open(newline="") as f:
        pairs = list(csv.DictReader(f))
    check(len(pairs) == 38 and {int(r["question"]) for r in pairs} == domains.keys() - {10, 82},
          "Unexpected paired cohort")
    old = outcomes([r for r in state if r["number"] not in (10, 82)], "evidence_graph_risk")
    summary = evidence["matched_38"]
    for r in pairs:
        q = int(r["question"])
        check(domains[q] == r["domain"], f"Wrong domain for {q}")
        for label, scores in [("previous", old), ("reduced", methods["evidence"])]:
            check(scores[q] == (int(r[label + "_passed"]), int(r[label + "_solver_tokens"])),
                  f"Evidence mismatch at {q}")
    new = {i: methods["evidence"][i] for i in old}
    for label, scores in [("previous", old), ("reduced", new)]:
        passes, tokens = totals(scores.values())
        check(summary[label] == dict(questions=38, passed=passes, solver_tokens=tokens),
              f"Paired {label} totals disagree")
        print(f"{label:16s} {passes}/38  {tokens:,} solver tokens")
    changes = {i: int(new[i][0]) - int(old[i][0]) for i in old}
    for label, change in [("wins", 1), ("losses", -1)]:
        check(sorted(i for i in changes if changes[i] == change) == summary[label], label)


if __name__ == "__main__":
    main()
