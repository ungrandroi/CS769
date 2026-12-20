[English](README.md) | [中文](README.zh-CN.md)

# Four-domain graph risk models

Each graph has its own model trained jointly across filesystem, vehicle, trading and travel. On the same 40 test questions, State passed the most and the updated Evidence policy used the fewest solver tokens among the three learned policies.

| Policy | Passed | Pass rate | Solver tokens | Tokens saved vs. Identity |
| --- | ---: | ---: | ---: | ---: |
| Historical Identity | 25/40 | 62.5% | 2,814,439 | — |
| State | 27/40 | 67.5% | 1,911,515 | 32.08% |
| Event | 25/40 | 62.5% | 1,807,962 | 35.76% |
| Evidence, reduced | 26/40 | 65.0% | 1,660,512 | 41.00% |
| State Restricted Oracle | 30/40 | 75.0% | 1,903,138 | 32.38% |
| Event Restricted Oracle | 28/40 | 70.0% | 1,846,363 | 34.40% |
| Evidence Restricted Oracle | 29/40 | 72.5% | 1,650,666 | 41.35% |

Each Restricted Oracle is the teacher that supplied training labels for the corresponding risk model. It chooses among the graph’s allowed edits. The table reports its results on the same 40 questions.

Each domain contributes ten test questions. GPT-4.1 ran once per question at temperature 0 and seed 42. Graph policies allowed one tool call at a time. Historical Identity allowed parallel calls. Totals include failures and exclude local candidate scoring. Teacher development used validation and test families, so these results are exploratory. The Identity comparison also includes the change in tool policy.

## What changed for Evidence

The new policy filters edits by field and stage, takes forced actions automatically and groups final cleanup into a single finish action. Training decisions fell from 11,239 to 5,898 and candidates from 436,522 to 52,975. Oracle replay reproduced the solver inputs for all 872 historical requests checked.

On the [fixed 38 questions](results/evidence_matched_38_20261220.csv), Evidence went from **22 to 26 passes** (+10.53 percentage points) and from **1,611,599 to 1,540,570 solver tokens** (−4.41%). Questions 15, 39, 65, 96 and 193 improved. Question 34 regressed. With six discordant pairs, the exact two-sided McNemar p-value is 0.219. Training also changed, so we cannot isolate the effect of filtering.

The historical comparison excludes questions 10 and 82. The old run timed out on 10 and finished 82. Both are included in the new full test. The State archive contains the earlier Evidence results for comparison. Use the December 20 Evidence archive for the updated policy.

## Training

| Run and individual outcomes | Families with decisions | Decisions | Candidates | Updates | Training time |
| --- | ---: | ---: | ---: | ---: | ---: |
| [State](results/state_joint_20261206.json) | 119 | 5,301 | 52,324 | 663 | 2h 52m 35s |
| [Event](results/event_joint_20261207.json) | 119 | 4,744 | 118,696 | 593 | 3h 37m 42s |
| [Evidence](results/evidence_joint_20261220.json) | 120 | 5,898 | 52,975 | 738 | 3h 04m 29s |

Each split has 120 training, 40 validation and 40 test families. We used one epoch and fixed the final checkpoint before evaluation. Neither validation nor test outcomes entered the optimizer. The model predicts oracle agreement from visible context and a candidate edit. Inference selects the highest score. The positive example gets half the binary cross-entropy weight and negatives split the rest. A lone positive gets full weight.

Each run started from Qwen2.5-1.5B with seed 20261202, rank-8 Q/V LoRA, alpha 16, dropout 0.05 and a scalar head. AdamW used learning rate 1e-4, weight decay 0.01 and gradient clipping at 1. Four replicas each split the 28 layers across two RTX 2080 Ti GPUs. Candidates share causal prefixes and have isolated suffixes. Each update averages eight decisions across replicas, with the actual count for the final partial update.

## Verification and training

From this directory, run `python3 verify.py` with the standard library to recompute both comparisons. [Run metadata](runs.json) pins the training inputs. The JSON reports include checkpoint hashes.

The [trainer](train.py) and [scorer](scorer.py) consolidate the eight-GPU training logic from the runs. They start at the frozen token cache and save the final trainable weights. The original job supervisor, restart logic and evaluation service are outside this export. The public files omit the caches, model weights and raw solver responses. Replaying training requires local copies of the following inputs.

- A run directory with `token_manifest.json`, `dispatch.json` and `tokens/NNNNN.npz`. Each decision stores a common prefix, flat suffix tokens, suffix lengths and binary labels. The checker verifies the manifests, schedule, each file hash and one positive per decision.
- A local Qwen2.5-1.5B directory with tokenizer and `download_provenance.json` containing `revision` equal to `8faed761d45a263340a0528343f099c05c9a4323`. The runs used PyTorch 2.10.0, Transformers 4.57.3, PEFT 0.18.0 and NumPy.

Run the CPU tests with `python test_training.py`. Set `CACHE` and `MODEL` to those directories and choose `state`, `event` or `evidence` with its own cache. Training needs eight visible GPUs and a new output file. It makes no solver API calls.

```bash
GRAPH=evidence
python train.py "$GRAPH" "$CACHE" --check-only
torchrun --standalone --nproc-per-node=4 train.py "$GRAPH" "$CACHE" --model "$MODEL" --output "$GRAPH.pt"
```
