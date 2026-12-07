"""Offline score gates on the observed Qwen edit path and fixed solver requests."""

import argparse
import csv
import hashlib
import json
import sqlite3
import sys
import time
import zlib
from pathlib import Path
from collections import defaultdict
from math import isfinite
from unittest.mock import patch

from evidence_paired_figures import DEFAULT_OUT, REPO, RUN, RUNS, read, records

BASE = RUNS / RUN["Qwen-LoRA"]
OUT = DEFAULT_OUT / "threshold_sweep"
# Integer coordinates preserve the exact decimal grid at both joins.
GATES = [i / 10000 for i in (
    *range(0, 9001, 100), *range(9010, 9901, 10), *range(9905, 10001, 5)
)]
DENSE_OUT = OUT / "dense"


def setup():
    sys.path.insert(0, str(REPO / "base"))
    from source_package import load_checkout

    load_checkout()


def db():
    con = sqlite3.connect(OUT / "paths.sqlite", timeout=60)
    con.execute("pragma journal_mode=WAL")
    con.execute("create table if not exists inputs (id text primary key, content blob, score real)")
    con.execute(
        "create table if not exists paths (q int, req int, domain text, start int, final int, edits text, primary key(q,req))"
    )
    return con


def prepare():
    setup()
    from cs769.models.graph_memory import evidence_v40_policy as base
    from importlib import import_module
    from cs769.tasks.risk_model_training.rollout import encoder, EVIDENCE_POLICIES

    enc = encoder()

    def count(s):
        return len(enc.encode(s, disallowed_special=()))

    rows = [
        r
        for r in csv.DictReader((DEFAULT_OUT / "paired_questions.csv").open())
        if r["model"] == "Qwen-LoRA"
    ]
    con = db()
    for row in rows:
        q, domain = int(row["question"]), row["domain"]
        root = BASE / "domains" / domain
        folder = root / f"evaluations/test/epoch_1/learned_operations/question_{q}"
        config = read(root / "metadata/config.json")
        events = (e for e in records(folder / "driver_events.jsonl") if e["event"] == "request")
        for event, audit in zip(events, records(folder / "graph_operations.jsonl"), strict=True):
            request = event["index"]
            if con.execute("select 1 from paths where q=? and req=?", (q, request)).fetchone():
                continue
            edits = []
            starts = []
            # The original winner is logged. Rebuild only this path; new cutoffs
            # stop at its first rejected operation and never choose an alternative.
            actions = iter(audit["edits"])

            def replay(version, count, options, rejected):
                logged = next(actions)
                assert version["graph_sha256"] == logged["before_hash"]
                chosen = logged["chosen"]
                after = base.operations.apply(version, chosen, count)
                assert after["graph_sha256"] == logged["after_hash"]
                return [(chosen, after)]

            def observe(version, info, pairs, values, action, after, rejected, texts):
                if not starts:
                    starts.append(version["memory_tokens"])
                if action["operation"] == base.STOP:
                    return
                raw = texts[0].encode()
                key = hashlib.sha256(raw).hexdigest()
                con.execute(
                    "insert or ignore into inputs(id,content) values(?,?)",
                    (key, zlib.compress(raw, 1)),
                )
                edits.append((key, after["memory_tokens"]))

            policy = import_module(
                "cs769.models.graph_memory." + EVIDENCE_POLICIES[config["operations"]["version"]]
            )
            with patch.object(base, "enumerate_legal", replay):
                _, final = policy.project_request(
                    event["request"], config, lambda texts: [1.0], count, observe
                )
            assert (
                next(actions, None) is None
                and final["original_graph_sha256"] == audit["original_graph_sha256"]
            )
            assert final["graph"]["memory_tokens"] == audit["graph"]["memory_tokens"]
            con.execute(
                "insert into paths values(?,?,?,?,?,?)",
                (q, request, domain, starts[0], final["graph"]["memory_tokens"], json.dumps(edits)),
            )
        con.commit()
    assert con.execute("select count(*) from paths").fetchone()[0] == 415
    print(
        "prepared:",
        con.execute("select count(*), sum(length(content)) from inputs").fetchone(),
        flush=True,
    )


def verified_scorer():
    setup()
    from cs769.models.graph_memory.operation_space import render_input
    from cs769.models.risk_model.operation_reward import OperationRewardModel

    frozen = read(BASE / "reports/frozen_selection.json")
    cfg = read(BASE / "metadata/config.json")["training"]
    ckpt = Path(frozen["checkpoint"])
    assert hashlib.sha256(ckpt.read_bytes()).hexdigest() == frozen["checkpoint_sha256"]
    model = OperationRewardModel(cfg, ckpt)

    def score(text):
        # Long trading histories vary greatly in length. Release unused blocks
        # between forwards before WSL evicts them to shared host memory.
        if model.torch.cuda.memory_reserved() - model.torch.cuda.memory_allocated() > 2 * 1024**3:
            model.torch.cuda.empty_cache()
        return model.score([text])[0]

    row = next(records(BASE / "data/train.jsonl"))
    probe = render_input(row["information"], row["candidates"][0]["operation"])
    ref = frozen["reload_probe"]
    assert hashlib.sha256(probe.encode()).hexdigest() == ref["input_sha256"]
    value = score(probe)
    assert abs(value - ref["predicted_reward"]) <= 1e-6, (value, ref)
    print("CUDA reload probe", value, ref["predicted_reward"], flush=True)
    return score


def run_scores():
    con = db()
    if not con.execute("select count(*) from inputs where score is null").fetchone()[0]:
        return
    score = verified_scorer()
    items = list(con.execute("select q, req, edits from paths order by q, req"))
    groups = defaultdict(list)
    for q, req, sequence in items:
        groups[q].append((req, json.loads(sequence)))
    # Get a complete mid-rollout sample for each question before the rest.
    ordered = [(q, *g[(len(g) - 1) // 2]) for q, g in groups.items()]
    ordered.extend(
        (q, req, seq) for q, g in groups.items() for req, seq in g if req != g[(len(g) - 1) // 2][0]
    )
    start = time.monotonic()
    n = 0
    for q, req, sequence in ordered:
        for key, _ in sequence:
            raw, value = con.execute(
                "select content,score from inputs where id=?", (key,)
            ).fetchone()
            if value is None:
                value = score(zlib.decompress(raw).decode())
                con.execute("update inputs set score=? where id=?", (value, key))
                con.commit()
                n += 1
        print(
            "completed request",
            q,
            req + 1,
            "new scores",
            n,
            "seconds",
            round(time.monotonic() - start, 1),
            flush=True,
        )


def check_candidate_batch_scores():
    """Check regenerated single-action scores against the original all-candidate scoring path."""
    setup()
    from importlib import import_module
    from cs769.tasks.risk_model_training.rollout import encoder, EVIDENCE_POLICIES
    from cs769.models.risk_model.operation_reward import OperationRewardModel

    frozen = read(BASE / "reports/frozen_selection.json")
    model = OperationRewardModel(
        read(BASE / "metadata/config.json")["training"], Path(frozen["checkpoint"])
    )
    enc = encoder()

    def count(s):
        return len(enc.encode(s, disallowed_special=()))

    class FirstDecisionChecked(Exception):
        pass

    con = db()
    checks = []
    for domain in ("filesystem", "vehicle", "trading", "travel"):
        # Pick the first nontrivial observed request in each domain by question and request ID.
        q, req, edits = con.execute(
            "select q,req,edits from paths where domain=? and json_array_length(edits)>=3 order by q,req limit 1",
            (domain,),
        ).fetchone()
        root = BASE / "domains" / domain
        folder = root / f"evaluations/test/epoch_1/learned_operations/question_{q}"
        archived = next(
            a for i, a in enumerate(records(folder / "graph_operations.jsonl")) if i == req
        )
        request = next(
            e["request"]
            for e in records(folder / "driver_events.jsonl")
            if e["event"] == "request" and e["index"] == req
        )
        config = read(root / "metadata/config.json")
        key = json.loads(edits)[0][0]
        single = con.execute("select score from inputs where id=?", (key,)).fetchone()[0]
        policy = import_module(
            "cs769.models.graph_memory." + EVIDENCE_POLICIES[config["operations"]["version"]]
        )

        def inspect(version, info, pairs, values, chosen, after, rejected, texts):
            logged = archived["edits"][0]
            assert (
                version["graph_sha256"] == logged["before_hash"]
                and len(pairs) == logged["candidate_count"]
            )
            assert chosen == logged["chosen"]
            i = next(i for i, (action, _) in enumerate(pairs) if action == chosen)
            assert hashlib.sha256(texts[i].encode()).hexdigest() == key
            checks.append(
                dict(
                    domain=domain,
                    question=q,
                    request=req + 1,
                    candidates=len(pairs),
                    single_score=single,
                    batch_score=values[i],
                    absolute_difference=abs(single - values[i]),
                )
            )
            raise FirstDecisionChecked

        try:
            policy.project_request(request, config, model.score, count, inspect)
        except FirstDecisionChecked:
            continue
        raise ValueError("No decision reached during batch audit")
    write_csv(OUT / "score_checks.csv", checks)
    print(checks)


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def summarize():
    """Compute every observed jump and independently replay the named score gates."""
    con = db()
    scores = dict(con.execute("select id,score from inputs"))
    if not scores or any(v is None or not isfinite(v) or not 0 <= v <= 1 for v in scores.values()):
        raise ValueError("The replay needs a finite frozen-model score for every logged edit")
    questions = {
        int(r["question"]): r
        for r in csv.DictReader((DEFAULT_OUT / "paired_questions.csv").open())
        if r["model"] == "Qwen-LoRA"
    }
    by_gate = defaultdict(lambda: defaultdict(lambda: [0, 0, 0, 0]))
    jumps = defaultdict(int)
    for q, req, domain, start, final, sequence in con.execute("select * from paths"):
        edits = [(scores[key], after) for key, after in json.loads(sequence)]
        size = start
        minimum = 1.0
        for score, after in edits:
            minimum = min(minimum, score)
            jumps[minimum] += size - after
            size = after
        assert size == final
        for gate in GATES:
            kept, n = start, 0
            for score, after in edits:
                if score < gate:
                    break
                kept, n = after, n + 1
            stats = by_gate[gate][q]
            for i, value in enumerate((start, kept, 1, n)):
                stats[i] += value
    DENSE_OUT.mkdir(exist_ok=True)
    rows, per_question = [], []
    for gate, group in sorted(by_gate.items()):
        assert group.keys() == questions.keys()
        for q, (start, end, calls, edits) in sorted(group.items()):
            source = questions[q]
            assert start == int(source["before_tokens"]) and calls == int(source["requests"])
            if gate == 0:
                assert end == int(source["after_tokens"])
            per_question.append(
                dict(
                    threshold=gate,
                    question=q,
                    domain=source["domain"],
                    requests=calls,
                    original_tokens=start,
                    retained_tokens=end,
                    accepted_edits=edits,
                    compaction_rate=1 - end / start,
                )
            )
        start, end, calls, edits = map(sum, zip(*group.values()))
        assert calls == 415 and len(group) == 38
        assert start - end == sum(delta for score, delta in jumps.items() if score >= gate)
        if gate == 0:
            assert edits == sum(
                int(source["edits_before_checkpoint"]) + int(source["requests"])
                for source in questions.values()
            )
        rows.append(
            dict(
                threshold=gate,
                questions=len(group),
                requests=calls,
                original_graph_tokens=start,
                retained_graph_tokens=end,
                accepted_edits=edits,
                compaction_rate=1 - end / start,
            )
        )
    write_csv(DENSE_OUT / "thresholds.csv", rows)
    write_csv(DENSE_OUT / "questions.csv", per_question)
    total = rows[0]["original_graph_tokens"]
    removed = total - rows[0]["retained_graph_tokens"]
    steps = []
    for score, delta in sorted(jumps.items()):
        if delta:
            steps.append(
                dict(
                    breakpoint=score,
                    compaction_at=removed / total,
                    compaction_immediately_above=(removed - delta) / total,
                )
            )
        removed -= delta
    assert removed == 0
    write_csv(DENSE_OUT / "breakpoints.csv", steps)
    return rows, steps


def plot():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.ticker import PercentFormatter
    import numpy as np

    rows, steps = summarize()
    for f in Path("/mnt/c/Windows/Fonts").glob("times*.ttf"):
        font_manager.fontManager.addfont(f)
    plt.rcParams.update(
        {
            "font.family": "serif",
            "font.serif": ["Times New Roman", "Nimbus Roman", "STIXGeneral"],
            "font.size": 9,
            "axes.labelsize": 9,
            "axes.titlesize": 9,
            "xtick.labelsize": 9,
            "ytick.labelsize": 9,
            "axes.linewidth": 0.6,
            "lines.linewidth": 1.2,
            "xtick.major.width": 0.6,
            "ytick.major.width": 0.6,
            "xtick.direction": "in",
            "ytick.direction": "in",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.axisbelow": True,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "mathtext.fontset": "stix",
            "figure.constrained_layout.use": True,
            "axes.titlepad": 4,
            "savefig.pad_inches": 0.02,
        }
    )
    # Duplicate each breakpoint to draw the true staircase, including upward
    # jumps when an otherwise accepted operation expanded the serialized graph.
    xs, ys = [0.0], [rows[0]["compaction_rate"]]
    for s in steps:
        xs.extend([s["breakpoint"]] * 2)
        ys.extend([s["compaction_at"], s["compaction_immediately_above"]])
    xs.append(1)
    ys.append(rows[-1]["compaction_rate"])
    fig, ax = plt.subplots(figsize=(5.5, 2.78))
    blue = "#4477AA"
    values = {r["threshold"]: r["compaction_rate"] for r in rows}
    ax.plot(xs, ys, color=blue, linewidth=1.15, zorder=2)
    ax.scatter(list(values), list(values.values()), s=4.5, facecolor=blue,
               edgecolors="none", zorder=3)
    ax.set(xlim=(-.008, 1.013), ylim=(-.015, 1.01),
           xlabel="Minimum edit score", ylabel="Graph tokens removed (%)")
    ax.set_xticks(np.linspace(0, 1, 6))
    ax.set_yticks(np.linspace(0, 1, 6))
    ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
    ax.grid(axis="y", linewidth=.5, color="#d5d9dc", alpha=.8)
    for gate, dx, dy in [(0, 4, 8), (.50, 0, 8), (.90, -13, -10),
                         (.980, -13, 0), (.990, -13, 0), (.995, -13, 0)]:
        rate = values[gate]
        ax.plot(gate, rate, marker="o", markerfacecolor="white", markeredgecolor=blue,
                markersize=4, markeredgewidth=.8, linestyle="none", zorder=4)
        ax.annotate(f"{gate:g}  ·  {rate:.1%}", (gate, rate), xytext=(dx, dy),
                    textcoords="offset points", color="#24374a", va="center",
                    ha="right" if dx < 0 else "center" if dx == 0 else "left",
                    arrowprops=dict(arrowstyle="-", linewidth=.55, color="#697782",
                                    shrinkA=1, shrinkB=3) if dx < 0 else None)
    for fmt in ("png", "pdf"):
        fig.savefig(DENSE_OUT / f"qwen_thresholds_single_axis.{fmt}", dpi=300, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["prepare", "cuda", "audit", "plot"])
    stage = parser.parse_args().stage
    OUT.mkdir(parents=True, exist_ok=True)
    {"prepare": prepare, "cuda": run_scores, "audit": check_candidate_batch_scores, "plot": plot}[
        stage
    ]()
