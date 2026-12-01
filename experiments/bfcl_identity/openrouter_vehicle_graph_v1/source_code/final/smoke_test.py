"""Sequential greeting test using the shared OpenRouter transport."""

import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from openrouter_client import MODELS, BASE_URL, call_model, estimate_cost

PROMPT = "Say hi in one short sentence."


def main():
    if not os.environ.get("OPENROUTER_API_KEY"):
        print('export OPENROUTER_API_KEY="sk-or-v1-..."', flush=True)
        return 1
    forecast = sum(estimate_cost(alias, 100, 64) for alias in MODELS)
    print(json.dumps({"forecast_usd": forecast, "assumption": "100 input and 64 output tokens per model; no retries"}), flush=True)
    stamp = datetime.now(ZoneInfo("America/Chicago")).strftime("%Y%m%dT%H%M%S%z")
    output_dir = Path(__file__).resolve().parent / "results" / ("smoke_" + stamp)
    output_dir.mkdir(parents=True, exist_ok=False)
    results = []
    stop_status = None
    for alias, model_id in MODELS.items():
        if stop_status:
            result = {"model": model_id, "input": PROMPT, "output": None, "usage": None,
                      "alias": alias, "success": False, "api_calls": 0,
                      "error": f"Not attempted after HTTP {stop_status}", "estimated_cost_usd": None}
        else:
            result = call_model(alias, PROMPT)
        # Store only the requested content, usage and sanitized audit metadata.
        (output_dir / f"{alias}.jsonl").write_text(json.dumps(result, ensure_ascii=False) + "\n")
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if result.get("http_status") in (401, 402):
            stop_status = result["http_status"]
    summary = {
        "prompt": PROMPT,
        "base_url": BASE_URL,
        "results": results,
        "total_api_calls": sum(item["api_calls"] for item in results),
        "usage_based_cost_usd": sum(item.get("estimated_cost_usd") or 0 for item in results),
        "failed_models": [item["model"] for item in results if not item["success"]],
        "cost_note": "User-provided rates; failed requests without usage have unknown cost, not assumed zero.",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"summary_file": str(output_dir / "summary.json"), "total_api_calls": summary["total_api_calls"], "usage_based_cost_usd": summary["usage_based_cost_usd"]}), flush=True)
    return 1 if stop_status else 0


if __name__ == "__main__":
    raise SystemExit(main())
