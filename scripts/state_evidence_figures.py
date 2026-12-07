"""Create same-question figures from the published State run and local Evidence results."""
import csv
from bisect import bisect_left
from collections import defaultdict
from math import isfinite, isclose
import json

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.lines import Line2D
from pathlib import Path

from evidence_paired_figures import DEFAULT_OUT, REPO

RESULT = REPO / 'doc/experiment/results/state_joint_20261206.json'
OUT = DEFAULT_OUT / 'state_evidence'
MODELS = {'Evidence': ('#4477AA', 'o'), 'State': ('#AA3377', 'D')}


def style():
    for font in Path('/mnt/c/Windows/Fonts').glob('times*.ttf'):
        font_manager.fontManager.addfont(font)
    plt.rcParams.update({'font.family': 'serif', 'font.serif':['Times New Roman','Nimbus Roman','STIXGeneral'],
                         'font.size':9, 'axes.labelsize':9,'axes.titlesize':9,'legend.fontsize':9,
                         'xtick.labelsize':9,'ytick.labelsize':9, 'axes.spines.right':False,
                         'axes.spines.top':False,'axes.linewidth':.6, 'xtick.direction':'in',
                         'ytick.direction':'in','xtick.major.width':.6,'ytick.major.width':.6,
                         'axes.axisbelow':True,'pdf.fonttype':42, 'mathtext.fontset':'stix',
                         'figure.constrained_layout.use':True, 'axes.titlepad':4})


def export(fig, name):
    OUT.mkdir(exist_ok=True)
    for fmt in ('png','pdf'):
        fig.savefig(OUT/f'{name}.{fmt}',bbox_inches='tight',pad_inches=.03,dpi=300)
    plt.close(fig)


def load():
    raw = RESULT.read_text()
    state = {r['number']:r for r in json.loads(raw)['questions']}
    with (DEFAULT_OUT/'paired_questions.csv').open() as stream:
        evidence = {int(r['question']):r for r in csv.DictReader(stream) if r['model']=='Qwen-LoRA'}
    assert len(state)==40 and len(evidence)==38 and set(evidence)==set(state)-{10,82}
    rows = []
    for q,e in sorted(evidence.items()):
        r = state[q]
        assert e['domain']==r['domain']
        for key, passed, tokens in [('identity','identity_passed','identity_tokens'),
                                    ('evidence_graph_risk','passed','solver_tokens')]:
            assert (int(e[passed]),int(e[tokens]))==(r[key]['passed'],r[key]['total_tokens'])
        for model, key in [('Identity','identity'),('State','state_graph_risk'),
                           ('Evidence','evidence_graph_risk')]:
            v = r[key]
            assert v['status']=='complete'
            rows.append(dict(question=q,domain=r['domain'],model=model,
                             passed=int(v['passed']),tokens=v['total_tokens']))
    return rows


def outcomes(rows):
    fig=plt.figure(figsize=(5.5,2.85))
    grid=fig.add_gridspec(2,2,height_ratios=[1,.11])
    a,b=[fig.add_subplot(grid[0,i]) for i in range(2)]
    domains=['All','filesystem','vehicle','trading','travel']
    shapes={'Identity':('#555555','+'),**MODELS}
    labels=[]
    for y,d in enumerate(domains):
        sub=[r for r in rows if d=='All' or r['domain']==d]
        n=len(sub)//3
        labels.append(f'{d.capitalize()} ({n})')
        tokens={m:sum(r['tokens'] for r in sub if r['model']==m) for m in shapes}
        for j,(m,(color,marker)) in enumerate(shapes.items()):
            group=[r for r in sub if r['model']==m]
            vy=y+(j-1)*.16
            for ax,x in [(a,100*sum(r['passed'] for r in group)/n),(b,100*(1-tokens[m]/tokens['Identity']))]:
                ax.plot(x,vy,linestyle='none',marker=marker,markersize=4.7,color=color,
                        markerfacecolor='white' if m=='State' else color,markeredgewidth=.85)
    for ax in (a,b):
        ax.set_yticks(range(len(labels)),labels if ax==a else [])
        ax.set_ylim(len(labels)-.55,-.5)
        ax.grid(axis='y',color='#dddddd',linewidth=.5)
        ax.tick_params(axis='y',length=0)
    a.set(xlim=(-4,104),xticks=[0,25,50,75,100],xlabel='Official pass rate (%)')
    b.axvline(0,ls='--',lw=.6,color='.6')
    b.set(xlim=(-28,75),xticks=[-20,0,20,40,60],xlabel='Solver tokens saved vs. Identity (%)')
    a.set_title('(a) Task success',loc='left')
    b.set_title('(b) Solver savings',loc='left')
    leg=fig.add_subplot(grid[1,:]);leg.set_axis_off()
    leg.legend([Line2D([],[],marker=k,ls='none',color=c,markerfacecolor='white' if m=='State' else c)
                for m,(c,k) in shapes.items()],['Identity','Evidence + risk','State + risk'],
               ncol=3,loc='center',frameon=False)
    export(fig,'state_evidence_outcomes_38')
    with (OUT/'matched_outcomes.csv').open('w',newline='') as stream:
        w=csv.DictWriter(stream,fieldnames=rows[0]);w.writeheader();w.writerows(rows)


def cost_success_panels(rows):
    """Plot Identity and the learned models against the same per-panel baseline."""
    ids = {r['question'] for r in rows}
    published = json.loads(RESULT.read_text())
    groups = defaultdict(list)
    for r in rows:
        groups[r['model']].append((r['question'], r['domain'], r['passed'], r['tokens']))
    for r in published['questions']:
        if r['number'] in ids:
            oracle = r['state_oracle']
            assert oracle['status'] == 'complete'
            groups['State Oracle'].append((r['number'], r['domain'], oracle['passed'], oracle['total_tokens']))
    with (DEFAULT_OUT/'method_results.csv').open() as stream:
        for r in csv.DictReader(stream):
            if r['method'] in ('Unedited graph','Evidence Oracle') and int(r['question']) in ids:
                groups[r['method']].append((int(r['question']), r['domain'], int(r['passed']), int(r['solver_tokens'])))
    assert all(len(g)==len(ids) and {r[0] for r in g}==ids for g in groups.values())

    fig = plt.figure(figsize=(5.5,4.95))
    grid = fig.add_gridspec(4,2,height_ratios=[1.08,1,1,.15])
    panels = [('Evidence',None), ('State',None)] + [(None,d) for d in ('filesystem','vehicle','trading','travel')]
    for i,(family,domain) in enumerate(panels):
        ax = fig.add_subplot(grid[i//2,i%2])
        def aggregate(method):
            data = [r for r in groups[method] if domain is None or r[1]==domain]
            return sum(r[3] for r in data), sum(r[2] for r in data), len(data)
        ref, wins, n = aggregate('Identity')
        ax.axvline(100,color='.63',ls='--',lw=.65,zorder=0)
        ax.axhline(100*wins/n,color='.63',ls='--',lw=.65,zorder=0)
        ax.plot(100,100*wins/n,marker='^',ls='none',ms=5.5,color='#202020',zorder=4)
        if family:
            ax.annotate(f'Identity {wins}/{n}', (100,100*wins/n), xytext=(5,8),
                        textcoords='offset points',ha='left',va='center',color='#202020')
        methods = [family,family+' Oracle'] if family else list(MODELS)
        if family=='Evidence':
            methods.append('Unedited graph')
        for m in methods:
            tokens, passed, count = aggregate(m)
            assert count == n
            x,y = 100*tokens/ref, 100*passed/n
            color,marker = MODELS.get(m,('.33','s'))
            ax.plot(x,y,marker=marker,ls='none',ms=5,mew=.85,color=color,
                    markerfacecolor=color if m=='Evidence' else 'white')
            if family:
                display = 'Risk' if m==family else 'Oracle' if m.endswith('Oracle') else 'Unedited'
                dx,dy,alignment = (-2,-11,'right') if m=='Unedited graph' else (5,1,'left')
                ax.annotate(f'{display} {passed}/{count}',(x,y),xytext=(dx,dy),textcoords='offset points',
                            ha=alignment,va='center',color=color)
        if family:
            ax.set(xlim=(45,139),ylim=(51,85),xticks=[50,75,100,125],yticks=[55,65,75,85])
            ax.set_title(f'({chr(97+i)}) {family} · all {n} questions',loc='left')
        else:
            ax.set(xlim=(20,130),ylim=(19,101),xticks=[25,50,75,100,125],yticks=[25,50,75,100])
            ax.set_title(f'({chr(97+i)}) {domain.capitalize()} ($n={n}$)',loc='left')
        if i%2==0:
            ax.set_ylabel('Official pass rate (%)')
        else:
            ax.tick_params(labelleft=False)
        if i>=4:
            ax.set_xlabel('Solver tokens (% of Identity)')
    handles = [Line2D([],[],marker=marker,ls='none',color=color,ms=5,
                      markerfacecolor=color if m=='Evidence' else 'white')
               for m,(color,marker) in MODELS.items()]
    handles.append(Line2D([],[],marker='^',ls='none',ms=5.5,color='#202020'))
    leg=fig.add_subplot(grid[3,:]);leg.set_axis_off()
    leg.legend(handles,['Evidence + risk','State + risk','Identity'],loc='center',
               frameon=False,ncol=3,columnspacing=1.2,handletextpad=.4)
    export(fig,'cost_success_state_evidence_identity')


def threshold_comparison():
    from evidence_threshold_sweep import DENSE_OUT, GATES
    from matplotlib.ticker import PercentFormatter

    trace_path = REPO / 'doc/experiment/results/state_edit_trace_38.jsonl'
    with trace_path.open() as stream:
        trace = [json.loads(line) for line in stream]
    results = json.loads(RESULT.read_text())
    references = {q['number']:q for q in results['questions']}
    with (DENSE_OUT/'questions.csv').open() as stream:
        ids = {int(r['question']) for r in csv.DictReader(stream) if float(r['threshold'])==0}

    indices = defaultdict(list)
    jumps = defaultdict(int)
    retained = dict.fromkeys(GATES,0)
    counts = dict.fromkeys(GATES,0)
    original = final = 0
    totals = defaultdict(lambda: [0,0])
    for r in trace:
        q, start, end = r['question_id'],r['original_graph_tokens'],r['final_graph_tokens']
        assert r['domain']==references[q]['domain']
        assert all(type(n) is int and n>=0 for n in [start,end])
        indices[q].append(r['request_index'])
        original += start
        final += end
        totals[q][0] += start
        totals[q][1] += end
        previous, minimum = start, 1.
        for e in r['edits']:
            score, size = e['score'],e['graph_tokens_after']
            assert isfinite(score) and 0<=score<=1 and type(size) is int and size>=0
            assert e['operation']!='stop_editing'
            minimum = min(minimum,score)
            jumps[minimum] += previous-size
            previous=size
        assert previous==end
        for gate in GATES:
            n=start
            for e in r['edits']:
                if e['score']<gate:
                    break
                n=e['graph_tokens_after']
                counts[gate]+=1
            retained[gate]+=n
    assert len(trace)==400 and len(ids)==38 and set(indices)==ids
    for q, ix in indices.items():
        assert sorted(ix)==list(range(references[q]['state_graph_risk']['requests']))
    assert retained[0]==final and counts[0]==sum(len(r['edits']) for r in trace)

    steps = []
    removed = original-final
    for key,delta in sorted(jumps.items()):
        if delta:
            steps.append((key,removed/original,(removed-delta)/original))
        removed-=delta
    assert removed==0
    with (DENSE_OUT/'breakpoints.csv').open() as stream:
        evsteps=[(float(r['breakpoint']),float(r['compaction_at']),float(r['compaction_immediately_above']))
                 for r in csv.DictReader(stream)]
    with (DENSE_OUT/'thresholds.csv').open() as stream:
        evidence = list(csv.DictReader(stream))
    assert [float(r['threshold']) for r in evidence]==GATES
    table=[]
    for gate,ev in zip(GATES,evidence):
        for model, curve, initial, keep, edits, req in [
                ('Evidence',evsteps,int(ev['original_graph_tokens']),int(ev['retained_graph_tokens']),
                 int(ev['accepted_edits']),int(ev['requests'])),
                ('State',steps,original,retained[gate],counts[gate],len(trace))]:
            rate=1-keep/initial
            i=bisect_left(curve,(gate,))
            assert isclose(curve[i][1] if i<len(curve) else 0,rate,abs_tol=1e-12)
            table.append(dict(model=model,threshold=gate,questions=len(ids),requests=req,
                              original_graph_tokens=initial,retained_graph_tokens=keep,
                              accepted_edits=edits,compaction_rate=rate))
    with (OUT/'state_evidence_thresholds_38.csv').open('w',newline='') as stream:
        w=csv.DictWriter(stream,fieldnames=table[0]);w.writeheader();w.writerows(table)

    fig=plt.figure(figsize=(5.5,2.48))
    gs=fig.add_gridspec(2,2,width_ratios=[1,1.28],height_ratios=[1,.12])
    a=fig.add_subplot(gs[0,0]); b=fig.add_subplot(gs[0,1],sharey=a)
    for ax,left,title in [(a,0,'(a) Full range'),(b,.975,'(b) High-threshold detail')]:
        for m,curve in [('Evidence',evsteps),('State',steps)]:
            x,y=[0],[curve[0][1]]
            for k,before,after in curve:
                x.extend([k,k]);y.extend([before,after])
            x.append(1);y.append(y[-1])
            color,marker=MODELS[m]
            ax.plot(x,y,color=color,ls='-' if m=='Evidence' else '--',lw=1.3,label=m+' + risk')
            for t in ([0,.5,.9] if left==0 else [.98,.99,.995]):
                row=next(r for r in table if r['model']==m and r['threshold']==t)
                ax.plot(t,row['compaction_rate'],marker=marker,markersize=3.3,markeredgewidth=.7,
                        markerfacecolor='white',color=color,clip_on=False)
        ax.set_title(title,loc='left')
        ax.set(xlim=(left,1),ylim=(-.02,1.01),xlabel='Minimum edit score')
        ax.set_yticks([0,.25,.5,.75,1]);ax.yaxis.set_major_formatter(PercentFormatter(1,0))
        ax.grid(axis='y',color='#d5d9dc',lw=.5)
    a.axvspan(.975,1,color='#e9ebed',zorder=0,lw=0)
    a.set_xticks([0,.25,.5,.75,1],['0','.25','.50','.75','1'])
    a.set_ylabel('Graph tokens removed (%)')
    b.set_xticks([.975,.98,.985,.99,.995,1],['.975','.980','.985','.990','.995','1'])
    b.tick_params(labelleft=False)
    leg=fig.add_subplot(gs[1,:]);leg.set_axis_off()
    leg.legend(*a.get_legend_handles_labels(),loc='center',frameon=False,ncol=2,handlelength=2)
    export(fig,'state_evidence_thresholds_full_zoom')
    return totals


def question_scatter(rows, totals):
    from matplotlib.ticker import PercentFormatter
    with (DEFAULT_OUT/'paired_questions.csv').open() as stream:
        ev={int(r['question']):float(r['compaction_rate']) for r in csv.DictReader(stream) if r['model']=='Qwen-LoRA'}
    identity={r['question']:r for r in rows if r['model']=='Identity'}
    fig=plt.figure(figsize=(5.5,2.55))
    grid=fig.add_gridspec(2,2,height_ratios=[1,.12])
    left=fig.add_subplot(grid[0,0])
    axes=[left, fig.add_subplot(grid[0,1],sharex=left,sharey=left)]
    axes[1].tick_params(labelleft=False)
    for i,(ax,(method,(color,marker))) in enumerate(zip(axes,MODELS.items())):
        plotted=0
        for r in rows:
            if r['model']!=method: continue
            q=r['question']
            comp=ev[q] if method=='Evidence' else 1-totals[q][1]/totals[q][0] if totals[q][0] else None
            if comp is None: continue
            plotted+=1
            ax.plot(comp,(identity[q]['tokens']-r['tokens'])/1000,marker=marker,ls='none',
                    color=color,markerfacecolor=color if r['passed'] else 'white',ms=3.7,mew=.65)
        ax.axhline(0,color='.45',lw=.6)
        ax.set_title(f'({chr(97+i)}) {method} + risk ($n={plotted}$)',loc='left')
        ax.set_xlabel('Graph compaction (%)');ax.set_xlim(-.025,1.025)
        ax.xaxis.set_major_formatter(PercentFormatter(1,0))
        ax.grid(axis='y',lw=.5,color='.88')
    axes[0].set_ylabel('Solver tokens saved (k)')
    leg=fig.add_subplot(grid[1,:]);leg.set_axis_off()
    leg.legend([Line2D([],[],marker='o',ls='none',color='.3',markerfacecolor=c,ms=4)
                for c in ('.3','white')],['Passed','Failed'],loc='center',frameon=False,ncol=2)
    export(fig,'state_evidence_question_compaction')


if __name__=='__main__':
    style()
    rows=load()
    outcomes(rows)
    cost_success_panels(rows)
    totals=threshold_comparison()
    question_scatter(rows,totals)
