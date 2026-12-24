[English](README.md) | [中文](README.zh-CN.md)

# AppWorld phase 1 on 80 shared tasks

Event matched Identity at 37 passes and used 2.92% fewer solver tokens. State used the fewest tokens and passed three fewer tasks than Identity. Evidence V2 led on Normal with 22 passes and fell to 11 on Challenge.

| Method | Normal | Challenge | Passed | Pass rate | Actual online tokens | Savings vs. Identity |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Identity | 20/40 | 17/40 | 37/80 | 46.25% | 6,876,091 | — |
| State | 19/40 | 15/40 | 34/80 | 42.50% | 6,231,466 | 9.37% |
| Event | 20/40 | 17/40 | 37/80 | 46.25% | 6,675,402 | 2.92% |
| Evidence V2 | 22/40 | 11/40 | 33/80 | 41.25% | 6,716,821 | 2.32% |

**Actual online tokens** sum the solver's reported input and output across all tasks, including failures, cached input and reused requests. Local scoring is excluded. Savings use the same 80-task Identity total as the denominator. Each graph generated its own continuation once its input diverged from Identity.

## Token accounting

| Method | Normal online tokens | Challenge online tokens | Online requests | Fixed-path tokens | Fixed-path savings |
| --- | ---: | ---: | ---: | ---: | ---: |
| Identity | 2,658,168 | 4,217,923 | 1,387 | 6,876,091 | — |
| State | 2,723,705 | 3,507,761 | 1,519 | 5,639,569 | 17.98% |
| Event | 2,539,666 | 4,135,736 | 1,577 | 5,717,683 | 16.85% |
| Evidence V2 | 2,565,208 | 4,151,613 | 1,486 | 5,691,117 | 17.23% |

The offline replay keeps each Identity response and changes only the history representation. During online evaluation the solver can change its actions and the number of requests. State saved 16.84% online on Challenge and used 2.47% more tokens on Normal. Event saved 16.85% on fixed paths and 2.92% online.

## Test protocol

- With Python's random seed 42, sample 40 scenario IDs from the sorted IDs in each of `test_normal` and `test_challenge`, in that order. After sampling each split, draw one variant from each selected scenario's sorted variants with the same generator. All 80 scenarios are distinct. The overall score weights the two splits equally. It describes this first sample only.
- Use GPT-4.1-2025-04-14 at temperature 0 and seed 42, with up to 45 requests per task and 4,096 generated tokens per request. Run each method once per task in a separate simulator. Count AppWorld's official success verdict. Keep all failures, including the Evidence V2 request limit on `e70b117_1`.
- Identity uses the full original history. Each graph uses its own [frozen four-domain BFCL risk model](../joint_20261220/README.md) with no AppWorld fine-tuning. All protect dependencies and retain the most recent interaction verbatim. State and Evidence V2 first send a graph on request 3. Event uses its default scope hints and starts on request 2. Evidence V2 uses a reduced candidate set and coverage hints. The policies differ in formatting and timing as well as representation.
- Reuse only the initial sequence of identical requests with settled Identity responses. The 5,969 requests include 400 reuses. Each method counts its full token usage, while the 5,569 newly billed requests count once across methods. The original Identity run is shared by all three comparisons.

## Records and verification

[Per-task results](cases.csv) contain one row per task and method. `passed` is the official verdict. `end` explains why execution stopped. `new_cost_usd` excludes reused calls. [Totals](summary.json) separate input, output and fixed-path tokens. [Protocol](protocol.json) records the solver settings, checkpoints and hashes.

From this directory, run `python3 verify.py` to recompute the tables and check the archive hash with the Python standard library. To inspect the 80 original instructions and per-request counts, use AppWorld 0.1.3.post1 and run the command below with a new local directory outside the checkout.

```bash
python3 verify.py --unpack "$HOME/appworld-phase1-80"
```

The command verifies the encrypted [AppWorld bundle](AppWorld.bundle), checks request totals and costs, and writes `tasks.jsonl`, `requests.csv` and license notices. Join the records by `task_id` and `method` where present. Keep the extracted files private and follow the [AppWorld redistribution terms](../../../data/AppWorld-LICENSE.txt). This export omits raw conversations, simulator credentials and model weights. Both checks run offline.
