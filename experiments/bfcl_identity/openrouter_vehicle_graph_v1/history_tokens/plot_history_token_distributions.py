"""Plot the four existing Identity cohorts with the frozen GPT chart's rules.

Reads existing files only. No API client, credentials or model inference.
The original GPT chart uses completed trajectories, per-trajectory maxima of
recorded request tool-history metrics, 17 equal-width bins and an empirical CDF.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import importlib.metadata
import io
import json
import os
import shutil
from collections import Counter
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

BASE = Path(__file__).resolve().parent
os.environ.setdefault('MPLCONFIGDIR', str(BASE / '.matplotlib'))

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np
import tiktoken

MODELS = {
    'muse': ('meta/muse-glimmer-30b', 'Muse'),
    'qwen': ('qwen/qwen3.8-27b', 'Qwen3.8-27B'),
    'gemini': ('google/gemini-3-flash-preview', 'Gemini 3 Flash Preview'),
    'claude': ('anthropic/claude-sonnet-4.5', 'Claude Sonnet 4.5'),
}
COLORS = {'Base': '#3B6FB6', 'Long Context': '#D97732'}
THRESHOLDS = (1000, 2000, 4000, 8192)
COMPLETE = {'complete', 'complete_step_limit'}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def write_csv(path, rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    path.write_text(stream.getvalue())


def collect(source):
    audit = json.loads((source / 'audit.json').read_text())
    if not audit['complete'] or audit['errors'] or audit['missing']:
        raise RuntimeError('The corrected experiment must have a complete passing audit')
    manifest = json.loads((source / 'manifest.json').read_text())
    encoding = tiktoken.get_encoding('o200k_base')
    rows, snapshots = [], {}
    for alias, (model_id, _) in MODELS.items():
        paths = sorted((source / 'models' / alias / 'identity').glob('*/rep_*.json.gz'))
        if len(paths) != 120:
            raise RuntimeError(f'{alias}: expected 120 existing trajectories')
        for path in paths:
            snapshots[path] = sha(path)
            with gzip.open(path, 'rt') as handle:
                state = json.load(handle)
            if state['model'] != model_id or state['local_tokenizer'] != 'o200k_base':
                raise RuntimeError('Model/tokenizer differs from frozen run')
            if state['trajectory_id'] not in manifest['entry_ids']:
                raise RuntimeError('Unexpected or held-out input')
            if state['source_entry_sha256'] != manifest['source_entry_sha256'][state['trajectory_id']]:
                raise RuntimeError('Frozen input fingerprint differs')
            requests = state['requests']
            if not requests:
                raise RuntimeError(f'No recorded requests: {path}')
            request = max(requests, key=lambda r: r['component_metrics']['tool_history_json_tokens'])
            maximum = request['component_metrics']['tool_history_json_tokens']
            if len(request['input_items']) != len(request['input_item_meta']):
                raise RuntimeError('Message metadata length mismatch')
            # Independently recount the request that supplies this trajectory's
            # maximum, using the exact frozen component-counting definition.
            recounted = sum(len(encoding.encode(canonical(item)))
                            for item, meta in zip(request['input_items'], request['input_item_meta'])
                            if meta.get('kind') in {'assistant_tool_call', 'tool_output'})
            if recounted != maximum:
                raise RuntimeError(f'Token recount differs: {path}')
            category = state['category']
            rows.append({'alias': alias, 'model': model_id, 'trajectory_id': state['trajectory_id'],
                         'scenario_id': state['scenario_id'],
                         'variant': 'Long Context' if 'long_context' in category else 'Base',
                         'repetition': state['repetition_index'], 'status': state['status'],
                         'included_in_plot': state['status'] in COMPLETE,
                         'max_tool_history_json_tokens': maximum,
                         'max_history_request_index': request['request_index'],
                         'recorded_request_count': len(requests), 'local_tokenizer': 'o200k_base',
                         'trajectory_artifact': str(path.relative_to(source)),
                         'trajectory_sha256': snapshots[path]})
    return rows, snapshots


def draw(alias, rows, output, combined_pdf):
    model_id, label = MODELS[alias]
    cohort = [r for r in rows if r['alias'] == alias]
    plotted = [r for r in cohort if r['included_in_plot']]
    upper = max(r['max_tool_history_json_tokens'] for r in plotted)
    bins = np.linspace(0, upper if upper > 0 else 1, 18)
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.6), constrained_layout=True)
    histogram_rows, cdf_rows, summaries = [], [], []
    for variant in ('Base', 'Long Context'):
        group = [r for r in plotted if r['variant'] == variant]
        values = np.sort([r['max_tool_history_json_tokens'] for r in group])
        counts, _ = np.histogram(values, bins=bins)
        if int(counts.sum()) != len(group):
            raise RuntimeError('Histogram coverage differs')
        axes[0].hist(values, bins=bins, alpha=.58, color=COLORS[variant],
                     label=f'{variant} (n={len(values)})')
        y = np.arange(1, len(values) + 1) / len(values)
        axes[1].step(values, y, where='post', color=COLORS[variant], linewidth=2, label=variant)
        if float(y[-1]) != 1.0 or np.any(np.diff(values) < 0) or np.any(np.diff(y) < 0):
            raise RuntimeError('CDF coverage/monotonicity differs')
        for index, count in enumerate(counts):
            histogram_rows.append({'alias': alias, 'variant': variant, 'bin_index': index,
                                   'bin_left': bins[index], 'bin_right': bins[index + 1],
                                   'count': int(count), 'last_bin_right_inclusive': index == len(counts) - 1})
        for index, (value, cumulative) in enumerate(zip(values, y)):
            cdf_rows.append({'alias': alias, 'variant': variant, 'order': index + 1,
                             'tool_history_tokens': int(value), 'cumulative_share': float(cumulative)})
        summaries.append({'alias': alias, 'model': model_id, 'variant': variant,
                          'available_trajectories': sum(r['variant'] == variant for r in cohort),
                          'plotted_trajectories': len(group),
                          'excluded_model_failure': sum(r['variant'] == variant and r['status'] == 'model_failure' for r in cohort),
                          **{f'p{p}': float(np.percentile(values, p)) for p in (0, 25, 50, 75, 90, 95, 100)}})
    axes[0].set_title('Distribution')
    axes[0].set_ylabel('Trajectories')
    axes[0].legend(loc='upper right')
    axes[0].yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
    for threshold in THRESHOLDS:
        axes[1].axvline(threshold, color='#777777', alpha=.25, linewidth=1)
    axes[1].set_title('Empirical CDF')
    axes[1].set_ylabel('Cumulative share')
    axes[1].set_ylim(0, 1.02)
    axes[1].legend(loc='lower right')
    for axis in axes:
        axis.set_xlabel('Maximum visible tool-history tokens per trajectory (local)')
    fig.suptitle(f'BFCL Vehicle Control — {label} history-token distribution\n'
                 '20 frozen training families × 3 repetitions; completed trajectories only', fontsize=12)
    for extension in ('png', 'pdf', 'svg'):
        fig.savefig(output / f'{alias}_tool_history_distribution.{extension}', dpi=180)
    combined_pdf.savefig(fig)
    plt.close(fig)
    return histogram_rows, cdf_rows, summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, default=BASE / 'results/vehicle_graph_v1_corrected')
    parser.add_argument('--output-dir', type=Path, default=BASE / 'figures/history_token_distributions_20261130')
    args = parser.parse_args()
    source, output = args.source_root.resolve(), args.output_dir.resolve()
    if output == source or source in output.parents:
        raise RuntimeError('Write charts separately from frozen experimental evidence')
    output.mkdir(parents=True, exist_ok=True)
    rows, snapshots = collect(source)
    histograms, cdfs, summaries = [], [], []
    with PdfPages(output / 'four_models_history_token_distributions.pdf') as pdf:
        for alias in MODELS:
            hist, cdf, summary = draw(alias, rows, output, pdf)
            histograms.extend(hist); cdfs.extend(cdf); summaries.extend(summary)
    write_csv(output / 'trajectory_token_maxima.csv', rows)
    write_csv(output / 'distribution_summary.csv', summaries)
    write_csv(output / 'histogram_bins.csv', histograms)
    write_csv(output / 'empirical_cdf.csv', cdfs)
    # Source records are immutable: verify all original bytes again after plotting.
    if any(sha(path) != before for path, before in snapshots.items()):
        raise RuntimeError('A source trajectory changed while plotting')
    source_script = Path(__file__).resolve()
    if source_script != output / source_script.name:
        shutil.copy2(source_script, output / source_script.name)
    validation = {
        'complete': True, 'source_root': str(source), 'source_audit_sha256': sha(source / 'audit.json'),
        'models': {alias: model_id for alias, (model_id, _) in MODELS.items()},
        'source_trajectories': len(rows), 'plotted_trajectories': sum(r['included_in_plot'] for r in rows),
        'exclusions': dict(Counter(r['status'] for r in rows if not r['included_in_plot'])),
        'max_request_token_counts_independently_recomputed': len(rows),
        'all_source_trajectory_hashes_unchanged': True, 'new_model_api_calls': 0,
        'metric': 'max(request.component_metrics.tool_history_json_tokens) across recorded requests',
        'tokenizer': 'o200k_base', 'histogram_bin_edges': '17 equal-width bins, per-model max; same as original GPT plotting rule',
        'source_rule': 'complete or complete_step_limit only; same inclusion rule as original GPT chart',
        'cohort_caveat': 'These models have 20 frozen training families x3 repetitions, unlike the GPT screening figure with 50 families x1.',
        'dependencies': {name: importlib.metadata.version(name) for name in ('matplotlib', 'numpy', 'tiktoken')},
        'group_summaries': summaries,
        'plot_script_sha256': sha(source_script)}
    write_json(output / 'validation.json', validation)
    (output / 'NOTES.txt').write_text(
        'Four existing OpenRouter models: tool-history histograms and empirical CDFs.\n'
        'No new inference or GitHub publication. Frozen source records are unchanged.\n\n'
        'Each model has 20 frozen training scenario families, Base/Long Context,\n'
        'three repetitions: 60 available runs per form. The supplied GPT figure\n'
        'instead uses 50 screening families, one run per form. Cohorts differ.\n\n'
        'As in the GPT source chart, only complete/complete_step_limit runs are\n'
        'plotted. Qwen excludes 5 Base and 7 Long Context model-failure runs;\n'
        'the other three models include all 60 runs per form. All 480 source\n'
        'runs, including exclusions, are listed in trajectory_token_maxima.csv.\n\n'
        'Metric: the maximum recorded per-request tool_history_json_tokens.\n'
        'The frozen counter sums canonical JSON tokens in assistant tool-call\n'
        'messages and tool-result messages, using o200k_base. User tasks and tool\n'
        'schemas are excluded. Counts are local proxies, not native billed tokens.\n'
        'Retained message metadata and API message formats can differ by model.\n'
        'No success-score filter is applied to complete trajectories.\n\n'
        'Charts follow the GPT rule of 17 bins spanning zero to each model\n'
        "cohort's maximum. The panels therefore have different x ranges/bin widths.\n"
        'Each panel overlays Base and Long Context with the same bins.\n'
        'CDF grey markers: 1000, 2000, 4000 and 8192 local tokens.\n\n'
        'Reproduce: python plot_history_token_distributions.py --source-root\n'
        'PATH_TO_vehicle_graph_v1_corrected --output-dir PATH_TO_NEW_OUTPUT\n')
    artifacts = {str(path.relative_to(output)): sha(path) for path in sorted(output.iterdir())
                 if path.is_file() and path.suffix != '.zip' and path.name != 'artifact_sha256.json'}
    write_json(output / 'artifact_sha256.json', artifacts)
    archive = output / 'four_models_history_token_plots.zip'
    with ZipFile(archive, 'w', compression=ZIP_DEFLATED) as package:
        for path in sorted(output.iterdir()):
            if path.is_file() and path != archive:
                package.write(path, arcname=path.name)
    print(json.dumps({'output_dir': str(output), 'new_model_api_calls': 0,
                      'source_trajectories': len(rows), 'plotted_trajectories': validation['plotted_trajectories'],
                      'groups': summaries}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
