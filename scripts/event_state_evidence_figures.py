"""Check and plot the published Event/State/Evidence matched-question results."""
import argparse,csv,json,math
from pathlib import Path

BASE=Path('experiment/graph_risk/risk_model_training/evidence/analysis/matched_38')
MODELS=['Identity','Evidence Oracle','Evidence','State Oracle','State','Event Oracle','Event']
DISPLAY={'Evidence':'Evidence + risk','State':'State + risk','Event':'Event + risk'}
DOMAINS=['filesystem','vehicle','trading','travel']


def load(root,reference):
    with (root/BASE/'event_state_evidence/matched_outcomes.csv').open() as f:
        rows=[dict(r,question=int(r['question']),passed=int(r['passed']),tokens=int(r['tokens'])) for r in csv.DictReader(f)]
    event=json.loads((root/'doc/experiment/results/event_joint_20261207.json').read_text())
    ids=set(event['matched_question_numbers'])
    assert len(ids)==38 and ids==set(event['test_question_numbers'])-{10,82}
    assert len(rows)==266 and all(r['passed'] in (0,1) and r['tokens']>=0 for r in rows)
    indexed={(r['question'],r['model']):r for r in rows};assert len(indexed)==266
    for model in MODELS:assert {r['question'] for r in rows if r['model']==model}==ids
    with (reference/BASE/'state_evidence/matched_outcomes.csv').open() as f:
        for r in csv.DictReader(f):
            published=indexed[int(r['question']),r['model']]
            assert (published['domain'],published['passed'],published['tokens'])==(r['domain'],int(r['passed']),int(r['tokens']))
    with (reference/BASE/'method_results.csv').open() as f:
        for r in csv.DictReader(f):
            if r['method']=='Evidence Oracle' and int(r['question']) in ids:
                saved=indexed[int(r['question']),r['method']]
                assert (saved['passed'],saved['tokens'])==(int(r['passed']),int(r['solver_tokens']))
    state=json.loads((reference/'doc/experiment/results/state_joint_20261206.json').read_text())
    for r in state['questions']:
        if r['number'] in ids:
            saved=indexed[r['number'],'State Oracle'];v=r['state_oracle']
            assert (saved['passed'],saved['tokens'])==(int(v['passed']),v['total_tokens'])
    for r in event['questions']:
        if r['number'] in ids:
            for model,key in [('Event','event_graph_risk'),('Event Oracle','event_oracle')]:
                saved=indexed[r['number'],model];v=r[key]
                assert (saved['passed'],saved['tokens'])==(int(v['passed']),v['total_tokens'])
    group=[r for r in rows if r['model']=='Event']
    assert (sum(r['passed'] for r in group),sum(r['tokens'] for r in group))==(25,1707940)
    return rows


def summarize(rows):
    output=[]
    for domain in ['All',*DOMAINS]:
        subset=[r for r in rows if domain=='All' or r['domain']==domain]
        identity=sum(r['tokens'] for r in subset if r['model']=='Identity')
        for model in MODELS:
            group=[r for r in subset if r['model']==model]
            output.append(dict(domain=domain,model=model,questions=len(group),passed=sum(r['passed'] for r in group),
                pass_rate=sum(r['passed'] for r in group)/len(group),solver_tokens=sum(r['tokens'] for r in group),
                token_fraction_of_identity=sum(r['tokens'] for r in group)/identity,
                solver_token_saving_fraction=1-sum(r['tokens'] for r in group)/identity))
    return output


def plot(rows,out):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    plt.rcParams.update({'font.family':'serif','font.size':9,'axes.spines.top':False,'axes.spines.right':False,'pdf.fonttype':42})
    colors={'Identity':'#333333','Evidence':'#4477AA','State':'#AA3377','Event':'#228833'}
    shapes={'Identity':'^','Evidence':'o','State':'D','Event':'s'}
    index={(r['domain'],r['model']):r for r in rows}
    fig,axes=plt.subplots(3,2,figsize=(8,7.4),layout='constrained')
    panels=[('All','Learned policies',['Identity','Evidence','State','Event']),('All','Constrained oracles',['Identity','Evidence Oracle','State Oracle','Event Oracle'])]
    panels +=[(d,d.capitalize(),['Identity','Evidence','State','Event']) for d in DOMAINS]
    for ax,(domain,title,methods) in zip(axes.flat,panels):
        base=index[domain,'Identity'];ax.axvline(100,ls='--',color='.7',lw=.7);ax.axhline(100*base['pass_rate'],ls='--',color='.7',lw=.7)
        for j,model in enumerate(methods):
            r=index[domain,model];family=model.removesuffix(' Oracle');color=colors[family];marker=shapes[family]
            x=100*r['token_fraction_of_identity'];y=100*r['pass_rate']
            ax.scatter(x,y,c=color,marker=marker,s=40,zorder=3)
            offsets={'Identity':(-6,8,'right'),'Evidence':(-6,-18,'right'),'State':(5,10,'left'),'Event':(5,-18,'left')}
            if domain=='vehicle':
                offsets['Evidence']=(-8,6,'right');offsets['Event']=(5,8,'left')
            if domain=='filesystem':offsets['Evidence']=(5,8,'left')
            if domain=='trading':
                offsets['Evidence']=(-6,8,'right');offsets['State']=(5,-18,'left');offsets['Event']=(5,8,'left')
            dx,dy,alignment=offsets[family]
            ax.annotate(f"{r['passed']}/{r['questions']}",(x,y),xytext=(dx,dy),textcoords='offset points',fontsize=8,color=color,ha=alignment)
        ax.set_title(f"{title} (n={base['questions']})",loc='left');ax.set_xlabel('Solver tokens (% of Identity)');ax.set_ylabel('Official pass rate (%)')
        ax.set_xlim(22,137);ax.set_ylim(15,105);ax.grid(alpha=.15)
    fig.legend([Line2D([],[],marker=shapes[m],color=colors[m],ls='none') for m in colors],list(colors),loc='upper center',bbox_to_anchor=(.5,.01),ncol=4,frameon=False)
    for extension in ['png','pdf']:fig.savefig(out/f'cost_success_event_state_evidence.{extension}',dpi=300,bbox_inches='tight')
    plt.close(fig)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--reference-root',type=Path);p.add_argument('--check',action='store_true');args=p.parse_args()
    root=args.root.resolve();reference=(args.reference_root or root).resolve();rows=load(root,reference);summary=summarize(rows)
    out=root/BASE/'event_state_evidence';out.mkdir(parents=True,exist_ok=True)
    if not args.check:
        with (out/'summary.csv').open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(summary[0]),lineterminator='\n');writer.writeheader();writer.writerows(summary)
        (out/'summary.json').write_text(json.dumps(dict(questions=38,excluded=[10,82],results=summary),indent=2)+'\n')
        plot(summary,out)
    print(json.dumps(dict(checked=True,questions=38,models=len(MODELS),outcomes=len(rows),all_question_results=[r for r in summary if r['domain']=='All']),indent=2))

if __name__=='__main__':main()
