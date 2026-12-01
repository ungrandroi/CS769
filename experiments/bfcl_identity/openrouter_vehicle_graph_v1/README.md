# Four-model OpenRouter vehicle results (steps 1–3)

Four specified OpenRouter models completed the same **40 frozen vehicle inputs
× 3 repetitions** as the [existing GPT-5.1 experiment](../gpt51_vehicle_graph_v1/README.md).
This produced 480 new Identity trajectories, 160 compaction boundaries, 480
unedited graphs and 480 rendered graph requests. No new GPT/OpenAI inference
was made; the five held-out scenario families remain unused.

This publication contains reports, tables, figures, source snapshots and
checksums. **Complete trajectories, graph payloads and API logs are now at
[main/data/vehicle](https://github.com/ungrandroi/CS769/tree/main/data/vehicle).** See [DATA.md](DATA.md).

## Official Identity results

| Model | Base | Long Context | Total | Formal HTTP attempts | Given-rate estimate | API-reported expense |
|---|---:|---:|---:|---:|---:|---:|
| GPT-5.1, existing | 28/60 | 19/60 | 47/120 | 0 new | — | — |
| muse | 40/60 | 36/60 | 76/120 | 1,897 | $5.279287 | $1.627362 |
| qwen | 32/60 | 25/60 | 57/120 | 1,620 | $0.984928 | $1.396116 |
| gemini | 43/60 | 45/60 | 88/120 | 1,426 | $3.753226 | $2.147318 |
| claude | 37/60 | 43/60 | 80/120 | 1,501 | $40.238862 | $9.039849 |

Formal attempts and costs include retries, superseded responses and corrective
suffixes. Eight greeting/pilot calls add $0.02149943. **All 6,452 HTTP attempts
cost $14.232144282**, reconciled to provider key usage within $0.000001 and
below the authorized $50 cap. Estimates use the supplied input/output rates
per million: muse $0.30/$1.20; qwen $0.035/$1.50; gemini $0.50/$3; claude $3/$15.
Actual usage.cost reflects service prices and caching; Qwen's observed fees
exceed its supplied-rate estimate.

| Alias | Exact requested OpenRouter ID |
|---|---|
| muse | meta/muse-glimmer-30b |
| qwen | qwen/qwen3.8-27b |
| gemini | google/gemini-3-flash-preview |
| claude | anthropic/claude-sonnet-4.5 |

No ID was replaced. Sonnet remains the Claude model; Haiku was not used.

![Official passes and unedited graph sizes](comparison.png)

For every model, each unedited graph type has a median rendered/original full
request token ratio above 1. Counts use the same o200k_base local JSON proxy
as GPT, not provider billing tokenizers. No graph-history continuations or
post-compaction retention scores have been evaluated. Steps 4–7 remain unrun.

## History-token distributions

These figures use the supplied GPT chart's rule: per-trajectory maximum recorded
tool-history JSON tokens; 17 histogram bins; empirical CDF; complete or
step-limit trajectories only. The cohort is **20 selected training families
× 3 repetitions**, whereas the GPT screening figure used 50 families × 1.
Muse, Gemini and Sonnet include 60 Base and 60 Long Context trajectories.
Qwen includes 55 Base and 53 Long Context trajectories, excluding 12 model
failures from the distribution while retaining them in the official score
above. No task-score filter is applied.

![Muse distribution and empirical CDF](history_tokens/muse_tool_history_distribution.png)
![Qwen distribution and empirical CDF](history_tokens/qwen_tool_history_distribution.png)
![Gemini distribution and empirical CDF](history_tokens/gemini_tool_history_distribution.png)
![Sonnet distribution and empirical CDF](history_tokens/claude_tool_history_distribution.png)

[Four-page PDF](history_tokens/four_models_history_token_distributions.pdf) ·
[PNG/PDF/SVG, CSV and plotting source ZIP](history_tokens/four_models_history_token_plots.zip) ·
[Percentiles and sample counts](history_tokens/distribution_summary.csv) ·
[All 480 trajectory measurements](history_tokens/trajectory_token_maxima.csv).
All 480 maximum-request counts were independently retokenized and their source
hashes checked unchanged. Each model uses bins spanning its own maximum; bin
widths and x ranges therefore differ between figures.

## Matched protocol and limits

- The same 20 training families, paired context forms, questions, initial
  configurations, tools, three repetitions and official BFCL checker are used.
  Source hashes and split: [manifest.json](manifest.json). BFCL commit:
  6ea57973c7a6097fd7c5915698c54c17c5b1b6c8.
- Each model generates its own history. The first passing repetition is the
  reference, or repetition 0 if all fail. Later requests differ with its actions.
- Boundaries precede the first request over 8,192 provider input tokens, or
  the batch containing the third-last tool call. Parallel batches stay intact.
  Three graph types share the same history at each boundary.
- OpenRouter uses Chat Completions, requested temperature 0 and output cap
  4,096; greeting/pilot caps were 64. Two Muse HTTP 503 retries omitted
  temperature under the requested fallback. Historical GPT used Responses and
  unspecified temperature/output cap. These differences limit comparisons.
- Sonnet uses pacing and prompt caching. Formal inputs range from 3,626 to
  23,292 tokens, median 6,796. See [request_usage.csv](request_usage.csv).
- Repetitions and context forms are correlated. These 20 selected training
  families do not establish a general ranking or held-out performance.

## Failures and correction

Qwen retains 12 model-failure trajectories: 11 hit the output limit and one
returned no text/tool calls. Muse's two HTTP 503 attempts recovered. Sonnet
received four HTTP 429 rejections in one exhausted retry group; its checkpoint
was preserved and resumed with pacing. All attempts remain in local logs and
accounting.

Final replay found shared mutable defaults in BFCL Twitter optional lists.
A runtime-only isolation fix prevents mentions leaking between tweets and
trajectories. Another adaptation restores frozen initial dictionary order lost
in sorted JSON. Vendor and frozen GPT files were not modified.

Twenty-eight affected traces (Qwen 7, Gemini 21) reuse genuine API replies only
through the first wrong tool result; later replies were obtained afresh from
the same model with corrected feedback. The other 452 final traces match their
originals byte for byte. The 41 correction attempts cost $0.096343086, already
included above. Final Qwen is 57/120; superseded Qwen was 58/120. Original and
unfavorable results remain preserved.

The passing [audit.json](audit.json) covers 480 new trajectories, 600 complete
tool-trace replays including existing GPT, 120 offline GPT rescoring checks,
160 boundary replays, 480 graphs, frozen inputs/sources, held-out exclusion,
credentials and budget. Seventeen implementation checks also passed.
[original_run/audit.json](original_run/audit.json) is the superseded failed
audit, retained for diagnosis. These conclusions were produced against the
full local data, now published at the destination in [DATA.md](DATA.md).

## Tables, sources and verification

- [Model comparison](comparison.csv), [40-input comparison](per_question_comparison.csv),
  [600 per-run scores](per_run_results.csv), [complete summary](final_summary.json).
- [Request usage/costs](request_usage.csv), [graph measurements](graph_metrics.csv),
  [graph-size summary](graph_size_summary.csv), [PDF comparison](comparison.pdf),
  [downloadable HTML report](report.html).
- [Correction provenance](correction_manifest.json), [final frozen source](source_code/final/),
  [earlier source versions](original_run/source_code/).
- [Data availability](DATA.md), [data checksums](data_manifest.json),
  [publication checksums](publication_manifest.json), [publication verification](publication_validation.json).

From the repository root, verify the reports with Python 3.10+ and no API calls:

    python3 experiments/bfcl_identity/openrouter_vehicle_graph_v1/publication/verify_publication.py

The standard-library verifier checks publication/source hashes and score,
coverage, cost and plot-table consistency. It does not rerun BFCL or inference.
After obtaining source_records/raw_export from the destination in DATA.md,
add --data-root /path/to/data to verify its checksums. Frozen files preserve
original-machine paths as provenance. Full simulation replay requires the
original runtime and separately hosted data, not just summary tables.
