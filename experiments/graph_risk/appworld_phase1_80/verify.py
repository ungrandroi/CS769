"""Recompute the phase 1 tables offline and optionally check the AppWorld bundle."""
import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
PROTOCOL = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))
METHODS = ("identity", "state", "event", "evidence")
SPLITS = ("test_normal", "test_challenge")
FIELDS = ("passed", "requests", "reused_requests", "input_tokens", "output_tokens",
          "online_tokens", "fixed_tokens", "scored_candidates")


def check(condition, detail):
    if not condition:
        raise ValueError(detail)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as file:
        yield from csv.DictReader(file)


def load_cases():
    rows, tasks = {}, {}
    for row in read_csv(ROOT / "cases.csv"):
        task, method, split = row["task_id"], row["method"], row["split"]
        key = (task, method)
        check(method in METHODS and split in SPLITS and key not in rows, key)
        check(tasks.setdefault(task, split) == split, task)
        for name in FIELDS:
            row[name] = int(row[name])
            check(row[name] >= 0, (key, name))
        check(row["passed"] in (0, 1), key)
        check(row["input_tokens"] + row["output_tokens"] == row["online_tokens"], key)
        check(0 <= row["reused_requests"] <= row["requests"] <= PROTOCOL["solver"]["max_requests"], key)
        row["new_cost_usd"] = Decimal(row["new_cost_usd"])
        rows[key] = row
    check(Counter(tasks.values()) == {"test_normal": 40, "test_challenge": 40}, "Split sizes")
    check(len({t.rsplit("_", 1)[0] for t in tasks}) == 80, "Repeated scenario")
    check(len(rows) == 320, "Expected four methods per task")
    return rows, tasks


def summarize(rows):
    expected = json.loads((ROOT / "summary.json").read_text(encoding="utf-8"), parse_float=Decimal)
    for split in ("all", *SPLITS):
        totals = {}
        for method in METHODS:
            group = [r for r in rows.values()
                     if r["method"] == method and (split == "all" or r["split"] == split)]
            totals[method] = {name: sum(r[name] for r in group) for name in (*FIELDS, "new_cost_usd")}
            totals[method]["tasks"] = len(group)
        check(totals == expected[split], f"Summary mismatch in {split}")
        base = totals["identity"]["online_tokens"]
        print(split)
        for method, result in totals.items():
            n, passes, tokens = result["tasks"], result["passed"], result["online_tokens"]
            print(f"  {method:9} {passes}/{n} {passes/n:7.2%}  {tokens:9,} tokens  "
                  f"online savings {1-tokens/base:7.2%}  fixed savings {1-result['fixed_tokens']/base:7.2%}")


def verify_details(directory, rows, tasks):
    for name, value in PROTOCOL["bundle_files"].items():
        check(digest(directory / name) == value, name)
    instructions = [json.loads(line) for line in
                    (directory / "tasks.jsonl").read_text(encoding="utf-8").splitlines()]
    check(len(instructions) == 80 and {r["task_id"]: r["split"] for r in instructions} == tasks,
          "Task list mismatch")
    count = defaultdict(Counter)
    rates = PROTOCOL["solver"]["rates"]
    for r in read_csv(directory / "requests.csv"):
        key = (r["task_id"], r["method"])
        check(key in rows, key)
        c = count[key]
        c["requests"] += 1
        check(int(r["request"]) == c["requests"], key)
        reused = int(r["reused"])
        check(reused == int(c["requests"] <= rows[key]["reused_requests"]), key)
        inp, out, cached = (int(r[k]) for k in ("input_tokens", "output_tokens", "cached_input_tokens"))
        check(0 <= cached <= inp and out >= 0, key)
        c["input_tokens"] += inp
        c["output_tokens"] += out
        c["scored_candidates"] += int(r["scored_candidates"])
        if not reused:
            c["micro_usd"] += ((inp - cached) * rates["input"] + out * rates["output"]
                               + cached * Decimal(str(rates["cached_input"])))
    for key, row in rows.items():
        for field in ("requests", "input_tokens", "output_tokens", "scored_candidates"):
            check(row[field] == count[key][field], (key, field))
        check(row["new_cost_usd"] * 1000000 == count[key]["micro_usd"], (key, "cost"))
    print(f"Checked {len(instructions)} tasks and {sum(c['requests'] for c in count.values())} requests.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unpack", type=Path, help="New local directory for protected test material")
    args = parser.parse_args()
    rows, tasks = load_cases()
    summarize(rows)
    bundle = ROOT / "AppWorld.bundle"
    check(digest(bundle) == PROTOCOL["bundle_sha256"], "Bundle checksum")
    if args.unpack is not None:
        from appworld.common.constants import PASSWORD, SALT
        from appworld.common.utils import unpack_bundle

        if args.unpack.exists():
            parser.error("Choose a new directory to avoid overwriting files")
        with TemporaryDirectory() as tmp:
            unpack_bundle(str(bundle), tmp, PASSWORD, SALT)
            directory = Path(tmp) / "AppWorld"
            verify_details(directory, rows, tasks)
            args.unpack.mkdir(mode=0o700, parents=True)
            for name in ("tasks.jsonl", "requests.csv", "README_BEFORE_SHARING.md", "LICENSE"):
                (args.unpack / name).write_bytes((directory / name).read_bytes())


if __name__ == "__main__":
    main()
