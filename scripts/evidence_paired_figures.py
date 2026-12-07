"""Rebuild the matched 38-question evidence figures offline (extract, then plot)."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / 'experiment/graph_risk/risk_model_training/evidence/executions'
RUN = {'Qwen-LoRA': 'joint_shared_prefix_120_40_5080', 'Two-layer': 'joint_two_layer_120_40_5080'}
HIST = REPO / 'assets/prepared_data/evidence_oracle_training/files/reports'
DOMAINS = ['filesystem', 'vehicle', 'trading', 'travel']
METHODS = ['Identity', 'Unedited graph', 'Evidence Oracle', *RUN]
DEFAULT_OUT = RUNS.parent / 'analysis/matched_38'
CHECKPOINT = 'materialize_lean_evidence_checkpoint'


def read(path):
    return json.loads(path.read_text())


def records(path):
    with path.open() as stream:
        for line in stream:
            yield json.loads(line)


def save_rows(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def historical(domain, ids):
    fs = domain == 'filesystem'
    data = read(HIST / domain / ('final_comparison.json' if fs else 'per_question_comparison.json'))
    result = []
    for v in data['per_question' if fs else 'rows']:
        if v['number'] not in ids:
            continue
        keys = ('identity', 'unedited_graph', 'constrained_oracle') if fs or domain == 'travel' else ('identity', 'evidence', 'oracle')
        for method, k in zip(METHODS[:3], keys):
            if domain == 'travel':
                passed, total = v[k]['passed'], v[k]['total_tokens']
            else:
                passed, total = v[k + '_passed'], v[k + '_tokens']
            result.append(dict(domain=domain, question=v['number'], method=method, passed=int(passed), solver_tokens=total))
    return result


def extract(out):
    sys.path.insert(0, str(REPO / 'base'))
    from source_package import load_checkout
    load_checkout()
    from cs769.tasks.risk_model_training.rollout import project_request, encoder
    from cs769.tasks.offline_simulation.common import usage
    enc = encoder()

    def count(s):
        return len(enc.encode(s, disallowed_special=()))

    report = read(RUNS / RUN['Two-layer'] / 'reports/test_complete.json')
    ids = set(report['common_question_ids'])
    assert len(ids) == 38
    cases = [row for d in DOMAINS for row in historical(d, ids)]
    base = {r['question']: r for r in cases if r['method'] == 'Identity'}
    requests, paired = [], []
    for model, run in RUN.items():
        for d in DOMAINS:
            root = RUNS / run / 'domains' / d
            config = read(root / 'metadata/config.json')
            for q in sorted(ids):
                if base[q]['domain'] != d:
                    continue
                folder = root / f'evaluations/test/epoch_1/learned_operations/question_{q}'
                summary = read(folder / 'summary.json')
                events = list(records(folder / 'driver_events.jsonl'))
                pre = [e for e in events if e['event'] == 'request']
                post = [e for e in events if e['event'] == 'request_response']
                ops = records(folder / 'graph_operations.jsonl')
                costs = usage(records(folder / 'paid_records.jsonl'))
                totals = Counter()
                for i, (raw, response, edited, cost) in enumerate(zip(pre, post, ops, costs, strict=True)):
                    assert raw['index'] == response['index'] == i
                    _, before = project_request(raw['request'], config, None, count)
                    assert before['original_graph_sha256'] == edited['original_graph_sha256']
                    bg, ag = before['graph'], edited['graph']
                    assert count(bg['memory_text']) == bg['memory_tokens']
                    assert count(ag['memory_text']) == ag['memory_tokens']
                    actions = [e['chosen']['operation'] for e in edited['edits']]
                    assert actions.count(CHECKPOINT) == 1 and actions[-1] == 'stop_editing'
                    steps = actions[:actions.index(CHECKPOINT)]
                    kinds = Counter()
                    for action in steps:
                        if action.startswith('remove_empty'):
                            kind = 'empty_field'
                        elif action.startswith('delete_'):
                            kind = 'delete'
                        elif action.startswith('archive_'):
                            kind = 'archive'
                        else:
                            kind = 'projection_other'
                        kinds[kind] += 1
                    entry = dict(before_tokens=bg['memory_tokens'], after_tokens=ag['memory_tokens'],
                                 edits_before_checkpoint=len(steps), immediate_checkpoint=int(not steps),
                                 **{k:kinds[k] for k in ('empty_field','delete','projection_other','archive')},
                                 solver_tokens=cost['total_tokens'])
                    totals.update(entry)
                    requests.append(dict(domain=d, question=q, model=model, request=i+1, turn=response['turn']+1, **entry))
                n = len(pre)
                assert n == summary['requests'] and totals['solver_tokens'] == summary['total_tokens']
                passed = int(summary['passed'])
                saved = base[q]['solver_tokens'] - totals['solver_tokens']
                cases.append(dict(domain=d, question=q, method=model, passed=passed, solver_tokens=totals['solver_tokens']))
                paired.append(dict(domain=d, question=q, model=model, passed=passed, identity_passed=base[q]['passed'],
                                   requests=n, **totals, identity_tokens=base[q]['solver_tokens'], saved_tokens=saved,
                                   savings_rate=saved/base[q]['solver_tokens'], compaction_rate=1-totals['after_tokens']/totals['before_tokens']))
            print(model, d, flush=True)
        ref = report['comparison']['qwen_lora' if model == 'Qwen-LoRA' else 'two_layer']
        rows = [r for r in paired if r['model'] == model]
        assert {r['question'] for r in rows} == ids and sum(r['passed'] for r in rows) == ref['passed']
        assert sum(r['solver_tokens'] for r in rows) == ref['solver_tokens']
    assert len(cases) == 190 and len({(r['question'], r['method']) for r in cases}) == 190
    save_rows(out/'method_results.csv', cases)
    save_rows(out/'paired_questions.csv', paired)
    save_rows(out/'request_edits.csv', requests)


def plot(out):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.lines import Line2D
    from matplotlib.ticker import NullLocator
    from matplotlib.legend_handler import HandlerTuple
    import numpy as np
    import pandas as pd

    for font in Path('/mnt/c/Windows/Fonts').glob('times*.ttf'):
        font_manager.fontManager.addfont(font)
    plt.rcParams.update({
        'font.family': 'serif', 'font.serif': ['Times New Roman', 'Nimbus Roman', 'STIXGeneral'],
        'font.size': 9, 'axes.labelsize': 9, 'axes.titlesize': 9, 'legend.fontsize': 9,
        'xtick.labelsize': 9, 'ytick.labelsize': 9, 'mathtext.fontset': 'stix',
        'figure.dpi': 150, 'savefig.dpi': 300, 'figure.constrained_layout.use': True,
        'figure.constrained_layout.w_pad': .024, 'figure.constrained_layout.h_pad': .035,
        'axes.spines.right': False, 'axes.spines.top': False, 'axes.axisbelow': True,
        'axes.linewidth': .6, 'lines.linewidth': 1.2, 'lines.markersize': 3.5,
        'lines.markeredgewidth': .6, 'patch.linewidth': .6, 'grid.linewidth': .5,
        'grid.color': '#c8c8c8', 'grid.alpha': .6, 'xtick.direction': 'in',
        'ytick.direction': 'in', 'xtick.major.size': 3, 'ytick.major.size': 3,
        'xtick.major.width': .6, 'ytick.major.width': .6, 'xtick.major.pad': 2.5,
        'ytick.major.pad': 2.5, 'legend.frameon': False, 'legend.handlelength': 1.4,
        'legend.handletextpad': .35, 'legend.columnspacing': .9, 'legend.labelspacing': .3,
        'axes.titlepad': 3, 'axes.labelpad': 2, 'legend.borderpad': 0,
        'pdf.fonttype': 42, 'ps.fonttype': 42, 'savefig.pad_inches': .02,
    })
    width = 5.5
    cases = pd.read_csv(out / 'method_results.csv')
    questions = pd.read_csv(out / 'paired_questions.csv')
    requests = pd.read_csv(out / 'request_edits.csv')
    model = 'Qwen-LoRA'
    questions = questions[questions.model == model]
    requests = requests[requests.model == model]
    assert len(questions) == questions.question.nunique() == 38
    styles = {
        'Identity': ('s', '#333333', 'none', 5),
        'Unedited graph': ('+', '#666666', 'none', 6),
        'Evidence Oracle': ('D', '#228833', 'none', 7.5),
        model: ('o', '#4477AA', '#4477AA', 3.7),
    }

    def symbol(marker, edge, fill, size):
        return Line2D([], [], marker=marker, markeredgecolor=edge, markerfacecolor=fill,
                      markeredgewidth=.85, markersize=size, linestyle='none')

    def legend_row(fig, slot, handles, labels, ncol, **kwargs):
        ax = fig.add_subplot(slot)
        ax.set_axis_off()
        ax.legend(handles, labels, loc='center', ncol=ncol, **kwargs)

    def panel(ax, label):
        ax.set_title(label, loc='left')

    def finish(fig, name):
        for ext in ('png', 'pdf'):
            folder = out / 'figs' / 'iclr' / 'qwen' / ext
            folder.mkdir(parents=True, exist_ok=True)
            options = {'metadata': {'CreationDate': None}} if ext == 'pdf' else {}
            fig.savefig(folder / f'{name}.{ext}', bbox_inches='tight', **options)
        plt.close(fig)

    fig = plt.figure(figsize=(width, 5.18))
    grid = fig.add_gridspec(4, 2, height_ratios=[.94, 1, 1, .18])
    subsets = ['All domains', *DOMAINS]
    for i, domain in enumerate(subsets):
        slot = grid[0, :] if i == 0 else grid[1+(i-1)//2, (i-1)%2]
        ax = fig.add_subplot(slot)
        sub = cases if i == 0 else cases[cases.domain == domain]
        totals = sub.groupby('method').agg(tokens=('solver_tokens','sum'), passed=('passed','sum'),
                                           questions=('question','count'))
        for method in styles:
            marker, edge, fill, size = styles[method]
            row = totals.loc[method]
            x = 100 * row.tokens / totals.loc['Identity','tokens']
            y = 100 * row.passed / row.questions
            ax.plot(x, y, marker=marker, markeredgecolor=edge, markerfacecolor=fill,
                    markersize=size, markeredgewidth=.85, linestyle='none', clip_on=False)
            if i == 0:
                offsets = {'Identity': (-5, 4), 'Unedited graph': (0, 5), 'Evidence Oracle': (0, 5),
                           model: (0, -12)}
                dx, dy = offsets[method]
                ax.annotate(f'{row.passed}/{row.questions}', (x, y), (dx, dy), textcoords='offset points',
                            ha='right' if method == 'Identity' else 'center')
        panel(ax, f'({chr(97+i)}) {domain.capitalize()} ($n={sub.question.nunique()}$)')
        ax.axvline(100, color='.55', linestyle='--', linewidth=.65)
        ax.grid(axis='y')
        ax.set(xlim=(15,200), ylim=(0,103), xticks=[25,50,100,150,200], yticks=[0,50,100])
        if i == 0:
            ax.set(xlim=(45,140),ylim=(48,87),xticks=[50,75,100,125],yticks=[50,60,70,80])
        if i in (0,1,3):
            ax.set_ylabel('Pass rate (%)')
        if i >= 3:
            ax.set_xlabel('Solver tokens (% of Identity)')
    legend_row(fig, grid[3,:], [symbol(*v) for v in styles.values()], list(styles), 4)
    finish(fig, '01_cost_and_success')

    # Domain is identified by the outline shape. Filled/open and +/− symbols
    # carry the outcome even on a monochrome copy.
    domains = dict(zip(DOMAINS, ['o','^','s','D']))
    def outcome_symbols(mark, prior, now):
        if prior == now:
            fill = '#555555' if now else 'white'
            return (symbol(mark, '#333333', fill, 4.3),)
        edge = '#AA3377' if prior else '#4477AA'
        sign = '_' if prior else '+'
        return (symbol(mark, edge, 'white', 6.7), symbol(sign, '#111111', 'none', 3.5))

    fig = plt.figure(figsize=(width, 2.95))
    grid = fig.add_gridspec(3, 2, height_ratios=[1,.10,.10])
    sub = questions
    for col, metric in enumerate(['saved_tokens','savings_rate']):
        ax = fig.add_subplot(grid[0,col])
        panel(ax, ['(a) Absolute savings','(b) Relative savings'][col])
        ax.set(xlim=(0,104), xticks=[0,25,50,75,100], xlabel='Graph compaction (%)')
        if col == 0:
            ax.set(ylim=(-105,310), yticks=[-100,0,100,200,300], ylabel='Solver tokens saved (k)')
        else:
            ax.set(ylim=(-320,115), yticks=[-300,-200,-100,0,100], ylabel='Solver tokens saved (%)')
        ax.grid(axis='y')
        ax.axhline(0,color='.37',linewidth=.7)
        factor = .001 if col == 0 else 100
        for v in sub.itertuples():
            for artist in outcome_symbols(domains[v.domain],v.identity_passed,v.passed):
                artist.set_data([100*v.compaction_rate], [getattr(v,metric)*factor])
                ax.add_line(artist)
        rho = sub.compaction_rate.corr(sub[metric],method='spearman')
        ax.text(.035,.975,rf'$\rho={rho:.2f}$',transform=ax.transAxes,va='top')
        extreme = [sub[metric].idxmax(), sub[metric].idxmin()] if col == 0 else [sub[metric].idxmin()]
        for idx in extreme:
            v = sub.loc[idx]
            dx = -4 if v.compaction_rate > .75 else 4
            dy = 4 if v[metric] > 0 or col == 0 else -2
            ax.annotate(f'#{v.question}', (100*v.compaction_rate, v[metric]*factor),
                        (dx,dy), textcoords='offset points', ha='right' if dx<0 else 'left',
                        va='bottom' if dy>0 else 'top')
    legend_row(fig, grid[1,:], [symbol(k,'#333333','white',5) for k in domains.values()],
               [d.capitalize() for d in domains], 4)
    outcomes = [(1,1),(0,0),(1,0),(0,1)]
    legend_row(fig,grid[2,:], [outcome_symbols('o',a,b) for a,b in outcomes],
               ['Both pass','Both fail','Pass lost','Pass gained'], 4, handler_map={tuple:HandlerTuple(ndivide=1)})
    finish(fig, '02_compaction_vs_savings')

    trade = questions[questions.domain == 'trading'].copy()
    trade = trade.set_index('question').sort_index()
    phases = {'Before edit': ('before_tokens', 's', '#555555', 'white', '--'),
              'After edit': ('after_tokens', 'o', styles[model][1], styles[model][1], '-')}
    fig = plt.figure(figsize=(width,4.55))
    grid = fig.add_gridspec(3, 2, height_ratios=[1.26,1,.115])
    ax = fig.add_subplot(grid[0,0])
    panel(ax,'(a) Memory by question')
    y = np.arange(len(trade))
    ax.hlines(y,trade.after_tokens/trade.requests, trade.before_tokens/trade.requests,
              color='.68',linewidth=.7)
    for field,marker,color,fill,_ in phases.values():
        artist = symbol(marker,color,fill,4)
        artist.set_data(trade[field]/trade.requests,y)
        ax.add_line(artist)
    ax.set_xscale('log')
    ax.set_xlim(100, max(24000,1.15*(trade.before_tokens/trade.requests).max()))
    ax.set_xticks([200,1000,5000,15000], ['200','1k','5k','15k'])
    ax.xaxis.set_minor_locator(NullLocator())
    ax.set_yticks(y,[f'#{q}' for q in trade.index])
    ax.set_ylim(len(y)-.4,-.6)
    ax.set_xlabel('Graph tokens/request (log scale)')
    ax.grid(axis='x')

    ax = fig.add_subplot(grid[0,1])
    panel(ax,'(b) Before checkpoint')
    operations = ['empty_field','delete','projection_other','archive']
    labels = ['Empty field','Delete','Project/other','Archive']
    pos = np.arange(len(labels))
    values = trade[operations].sum()/trade.requests.sum()
    ax.barh(pos, values, height=.55, color=styles[model][1])
    ax.set_yticks(pos,labels)
    ax.set_ylim(len(pos)-.5,-.5)
    ax.set(xlim=(0,3.35), xticks=[0,1,2,3], xlabel='Edits/request')
    ax.grid(axis='x')

    q = 119
    trace = requests[(requests.domain == 'trading') & (requests.question == q)].sort_values('request')
    ax = fig.add_subplot(grid[1,:])
    panel(ax,f'(c) Trading #{q}')
    for field,marker,color,fill,linestyle in phases.values():
        ax.plot(trace.request,trace[field]/1000,marker=marker,color=color,markerfacecolor=fill,
                markersize=4,linestyle=linestyle)
    for turn, group in trace.groupby('turn'):
        start, end = group.request.min(), group.request.max()
        if start > 1:
            ax.axvline(start-.5, color='.68',linewidth=.6,linestyle=':')
        ax.text((start+end)/2,.975,f'Turn {turn}',transform=ax.get_xaxis_transform(),ha='center',va='top')
    ax.set(xlim=(.6,trace.request.max()+.4),ylim=(-1.8,36),xticks=sorted(trace.request.unique()),
           yticks=[0,10,20,30], xlabel='Solver request',ylabel='Graph tokens (k)')
    ax.grid(axis='y')
    handles = [Line2D([], [], marker=marker, color=color, markerfacecolor=fill, linestyle=line)
               for _,marker,color,fill,line in phases.values()]
    legend_row(fig, grid[2,:], handles, list(phases), 2)
    finish(fig, '03_trading_edit_behavior')


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=['extract','plot'])
    parser.add_argument('--out',type=Path,default=DEFAULT_OUT)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    (extract if args.stage=='extract' else plot)(args.out)
