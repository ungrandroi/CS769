"""Recompute the transfer tables with Python 3. No model, network or API calls."""

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
METHODS = {"identity": "Identity", "state": "State + Risk",
           "event": "Event + Risk + P0", "evidence": "Evidence + Risk + P0"}


def read(path):
    with (ROOT / path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def sample(name, n):
    rows = read(name + ".csv")
    check(len(rows) == len({r["task_id"] for r in rows}) == n, name)
    for r in rows:
        for key, value in r.items():
            if key.endswith("_pass"):
                subset = name == "train" and key[:3] in ("ev3", "ev4", "ev5", "ev6")
                missing = subset and r["focus"] == "0"
                tokens = r[key[:-4] + "tokens"]
                valid = (value == tokens == "") if missing else (
                    value in ("0", "1") and int(tokens) > 0)
                check(valid, (name, r["task_id"], key))
    return rows


def metrics(rows, method, baseline="identity"):
    passed = sum(int(r[method + "_pass"]) for r in rows)
    tokens = sum(int(r[method + "_tokens"]) for r in rows)
    reference = sum(int(r[baseline + "_tokens"]) for r in rows)
    wins = sum(r[method + "_pass"] > r[baseline + "_pass"] for r in rows)
    losses = sum(r[method + "_pass"] < r[baseline + "_pass"] for r in rows)
    saved = "—" if method == baseline else f"{1 - tokens / reference:.2%}"
    rate = f"{passed / len(rows):.2%} ({passed}/{len(rows)})"
    print(method, rate, tokens, saved, f"+{wins}/-{losses} vs {baseline}")
    return rate, saved


def compare_archive(rows, archive, mapping):
    for row in rows:
        for method, archived in mapping.items():
            ref = archive[row["task_id"], archived]
            if "split" in row:
                check(row["split"] == ref["split"], row["task_id"])
            for field, source in (("_pass", "passed"), ("_tokens", "online_tokens")):
                check(row.setdefault(method + field, ref[source]) == ref[source],
                      (row["task_id"], method, field))


def main():
    train, dev, test = sample("train", 50), sample("dev", 50), sample("test", 80)
    phase, state = [
        {(r["task_id"], r["method"]): r for r in read("../" + folder + "/cases.csv")}
        for folder in ("appworld_phase1_80", "appworld_state_v1")
    ]
    compare_archive(test, phase, {"identity": "identity", "old_state": "state",
                                  "old_event": "event", "old_evidence": "evidence"})
    compare_archive(test, state, {"identity": "identity", "state": "state_v1_risk"})
    compare_archive(train, state, {"identity": "identity", "state": "state_v1_only",
                                   "state_risk": "state_v1_risk"})
    normal, challenge = [[r for r in test if r["split"] == s]
                         for s in ("test_normal", "test_challenge")]
    check(len(normal) == len(challenge) == 40, "Test splits")
    docs = [(ROOT / p).read_text(encoding="utf-8")
            for p in ("README.md", "README.zh-CN.md", "../../../README.md")]
    for method, label in METHODS.items():
        cells = [label]
        for split in (normal, challenge, test):
            cells.extend(metrics(split, method))
        line = "| " + " | ".join(cells) + " |"
        check(all(line in doc.splitlines() for doc in docs), line)
    for cohort, n in (("pilot", 7), ("remaining", 73), ("all", 80)):
        rows = [r for r in test if cohort == "all" or r["cohort"] == cohort]
        check(len(rows) == n, cohort)
        print("Test compared with phase 1", cohort)
        for method in ("state", "event", "evidence"):
            metrics(rows, method, "old_" + method)
    focus = [r for r in train if r["focus"] == "1"]
    check(len(focus) == 20, "Train focus")
    for name, rows in (("Train", train), ("Train focus", focus)):
        print(name)
        for key in rows[0]:
            if key.endswith("_pass") and all(r[key] for r in rows):
                metrics(rows, key[:-5])
    for name, rows in (("Train", train), ("first30", dev), ("extra20", dev),
                       ("Dev", dev), ("Test", test)):
        if name in ("first30", "extra20"):
            rows = [r for r in rows if r["cohort"] == name]
            check(len(rows) == int(name[-2:]), name)
        print(name, "guard active", sum(r["guard_arm"] == "risk" for r in rows))
        for method in ("identity", "guard"):
            metrics(rows, method)


if __name__ == "__main__":
    main()
