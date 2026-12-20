"""Train one graph from frozen decisions. Run --check-only before allocating GPUs."""
import argparse
from datetime import timedelta
import hashlib
import io
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNS = json.loads((ROOT / "runs.json").read_text())
REVISION = "8faed761d45a263340a0528343f099c05c9a4323"
SEED = 20261202


def verified(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected SHA-256 for {path.name}")
    return data


def schedule(cache, graph):
    run = RUNS[graph]
    report = json.loads((ROOT / "results" / run["report"]).read_text())
    training = report["training"]
    manifest = json.loads(verified(cache / "token_manifest.json", run["token_manifest_sha256"]))
    rows = manifest["rows"]
    batches = json.loads(verified(cache / "dispatch.json", run["dispatch_sha256"]))["batches"]
    if (manifest["source_sha256"] != run["training_data_sha256"]
            or len(rows) != training["decisions_done"]
            or sum(r["candidates"] for r in rows) != training["candidates_done"]
            or len(batches) != training["optimizer_steps"]
            or len({r["family"] for r in rows}) != run["families_with_decisions"]):
        raise ValueError("Cache disagrees with published training totals")
    indices = []
    for lanes in batches:
        if len(lanes) != 4 or sum(map(len, lanes)) != min(8, len(rows) - len(indices)):
            raise ValueError("Expected four lanes and a global batch of up to eight")
        indices.extend(i for lane in lanes for i in lane)
    if sorted(indices) != list(range(len(rows))):
        raise ValueError("Expected exactly one visit per decision")
    return rows, batches


def decision(cache, index, row):
    import numpy as np

    data = verified(cache / "tokens" / f"{index:05d}.npz", row["sha256"])
    with np.load(io.BytesIO(data), allow_pickle=False) as arrays:
        prefix, flat, lengths, labels = (
            arrays[key].tolist() for key in ("prefix", "suffix", "lengths", "labels")
        )
    if (row["index"] != index or len(labels) != row["candidates"]
            or len(lengths) != len(labels) or min(lengths) < 0
            or sum(lengths) != len(flat) or len(prefix) + max(lengths) != row["max_length"]
            or row["max_length"] > 131072 or labels.count(1) != 1 or set(labels) - {0, 1}):
        raise ValueError(f"Invalid decision {index}")
    return prefix, flat, lengths, labels


def expand(prefix, flat, lengths):
    sequences = []
    start = 0
    for length in lengths:
        sequences.append(prefix + flat[start:start + length])
        start += length
    return sequences


def sum_gradients(params):
    import torch
    import torch.distributed as dist

    # A partial final update can have empty lanes. Every worker still participates.
    flat = torch.cat([p.grad.detach().float().cpu().flatten() if p.grad is not None
                      else torch.zeros(p.numel()) for p in params])
    dist.all_reduce(flat, op=dist.ReduceOp.SUM)
    for p, grad in zip(params, flat.split([p.numel() for p in params])):
        p.grad = grad.view_as(p).to(p.device)


def train(args, rows, batches):
    import torch
    import torch.distributed as dist
    from scorer import PairModel, backward

    rank = int(os.environ["RANK"])
    if int(os.environ["WORLD_SIZE"]) != 4 or torch.cuda.device_count() != 8:
        raise ValueError("Use four workers on one node with eight visible GPUs")
    torch.cuda.set_device(2 * rank)
    torch.use_deterministic_algorithms(True)
    torch.set_num_threads(4)
    torch.manual_seed(SEED)
    dist.init_process_group("gloo", timeout=timedelta(minutes=40))
    try:
        model = PairModel(args.model, 2 * rank, args.graph)
        params = [p for p in model.model.parameters() if p.requires_grad]
        if sum(p.numel() for p in params) != 1091072:
            raise ValueError("Unexpected number of trainable parameters")
        optimizer = torch.optim.AdamW(params, lr=1e-4, weight_decay=0.01)
        scaler = torch.amp.GradScaler("cuda", init_scale=128.0)
        torch.manual_seed(SEED + rank)
        for step, lanes in enumerate(batches, 1):
            optimizer.zero_grad(set_to_none=True)
            for i in lanes[rank]:
                prefix, flat, lengths, labels = decision(args.cache, i, rows[i])
                if rows[i]["max_length"] > 16384:
                    torch.cuda.empty_cache()
                backward(model, expand(prefix, flat, lengths), labels, scaler, sum(map(len, lanes)))
            sum_gradients(params)
            scaler.unscale_(optimizer)
            norm = torch.nn.utils.clip_grad_norm_(params, 1.0, error_if_nonfinite=True)
            scaler.step(optimizer)
            scaler.update()
            if rank == 0:
                print(f"{step}/{len(batches)} gradient norm {float(norm):.5f}", flush=True)
        if rank == 0:
            weights = {k: p.detach().cpu() for k, p in model.model.named_parameters() if p.requires_grad}
            with args.output.open("xb") as f:
                torch.save(weights, f)
    finally:
        dist.destroy_process_group()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("graph", choices=RUNS)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    rows, batches = schedule(args.cache, args.graph)
    if args.check_only:
        for i, row in enumerate(rows):
            decision(args.cache, i, row)
        print(args.graph, len(rows), "decisions,", sum(r["candidates"] for r in rows),
              "candidates,", len(batches), "updates")
        return
    if not args.model or not args.output:
        parser.error("Training requires --model and --output")
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Choose an unused output filename in an existing directory")
    if json.loads((args.model / "download_provenance.json").read_text())["revision"] != REVISION:
        parser.error("Expected Qwen2.5-1.5B at revision " + REVISION)
    os.environ["CUBLAS_WORKSPACE_CONFIG"] = ":4096:8"
    train(args, rows, batches)


if __name__ == "__main__":
    main()
