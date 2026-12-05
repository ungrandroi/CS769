# State oracle and risk model

[English](README.md) | [中文](../README.zh-CN.md)

This branch adds a constrained state-graph teacher and a learned operation selector to the historical CS769 repository. Start with the [study](experiment/state_risk.md), [setup](environment/README.md), and [source map](code/README.md).

The [four-domain Evidence experiment](experiment/evidence_risk.md) ([中文](experiment/evidence_risk.zh-CN.md)) records the separate 5080 training and its 19-question matched comparison.

| Location | Responsibility |
| --- | --- |
| `base/` | Package loading, configuration, model transport support, and run records |
| `datasets/` | BFCL input loading, family splits, and offline operation labels |
| `models/` | Graph builders, legal operations, checkpoint construction, and risk model |
| `tasks/` | Teacher selection, training, real solver rollouts, and metrics |
| `conf/` | Configuration templates with local resource placeholders |
| `scripts/` | Manual study entry points and the offline test runner |
| `tests/product/` | Operation, state preservation, checkpoint, and replay contracts |
| `experiment/graph_risk/risk_model/risk_model_training/travel_summary/executions/travel_fifty/` | Curated historical results and provenance |
| `vendor/gorilla/` | Existing pinned BFCL submodule |

The original `experiments/`, scripts, and visualization remain the historical research record. The new study uses its own entry points. Model weights, credentials, full solver traces, and generated training labels remain local.

EverResearch maintenance follows the linked skills supplied by `rh projects setup-maintenance . --online`; `.everresearch/` connection files and local resources stay machine-local.
