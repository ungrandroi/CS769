"""Standalone document runtime; no imports from the inference/evaluator stack."""
import base64,collections,csv,html,json,math,sys,os
from pathlib import Path
OUT=Path(__file__).resolve().parent
os.environ.setdefault('MPLCONFIGDIR',str(OUT/'_plot_cache'))
sys.path.insert(0,str(OUT/'plot_packages'))
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages

NAMES={'muse':'Muse-Glimmer-30B','qwen':'Qwen3.8-27B','gpt':'GPT-5.1','gemini':'Gemini 3 Flash Preview','haiku55':'Claude Haiku 5.5'}
def rows(name):
    with (OUT/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def read(name):return json.loads((OUT/name).read_text(encoding='utf-8'))
def number(value):return float(value) if value not in ('',None) else None
def table(data,columns):
    return '<div class="table-wrap"><table><thead><tr>'+''.join('<th>'+html.escape(label)+'</th>' for _,label in columns)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+html.escape(str(r.get(key,'')))+'</td>' for key,_ in columns)+'</tr>' for r in data)+'</tbody></table></div>'
def embed(path):return '<img alt="'+html.escape(path.stem)+'" src="data:image/png;base64,'+base64.b64encode(path.read_bytes()).decode()+'">'

def main():
    plt.rcParams.update({'font.size':11,'axes.spines.top':True,'axes.spines.right':True,'axes.edgecolor':'black','text.color':'black','axes.labelcolor':'black','pdf.fonttype':42})
    figures=OUT/'figures';figures.mkdir(exist_ok=True)
    rr=rows('history_per_run600.csv');scores=rows('by_model.csv');variants=rows('by_model_variant.csv');stats=rows('history_distributions.csv')
    colors=['#7e9fcf','#e9a77f'];fdata={}
    with PdfPages(figures/'FiveModels_Qwen_ToolHistory.pdf') as pdf:
        for model,name in NAMES.items():
            fig,axes=plt.subplots(1,2,figsize=(13.4,5.2),gridspec_kw={'width_ratios':[1.65,1]})
            values=[]
            for variant in ('base','long_context'):
                vals=np.array([float(r['max_request_tool_history_tokens']) for r in rr if r['model']==model and r['variant']==variant]);assert len(vals)==60;values.append(vals)
            bins=np.linspace(0,max(np.max(v) for v in values)*1.02+1,31)
            for vals,color,label in zip(values,colors,['Base (n=60)','Long Context (n=60)']):
                axes[0].hist(vals,bins=bins,color=color,alpha=.78,label=label,edgecolor=None)
                x=np.sort(vals);axes[1].step(x,np.arange(1,len(x)+1)/len(x),where='post',color=color,label=label,linewidth=2)
            axes[0].set(title='Distribution',xlabel='Maximum visible tool-history tokens per trajectory (local Qwen)',ylabel='Trajectories')
            axes[1].set(title='Cumulative distribution',xlabel='Tool-history tokens (local Qwen)',ylabel='Cumulative share',ylim=(0,1.02))
            for ax in axes:
                ax.axvline(1200,color='black',linestyle='--',linewidth=.8);ax.ticklabel_format(axis='x',style='plain');ax.legend(loc='best',frameon=True)
            fig.suptitle('BFCL Securities Trading — '+name,fontsize=17)
            fig.text(.5,.015,'Qwen3.8-27B official tokenizer/template delta; excludes fixed input and non-tool text.\n20 task conditions × 3 repeats per version; repeats are not 60 independent tasks. Dashed line: 1,200.',ha='center',fontsize=9)
            fig.tight_layout(rect=(0,.08,1,.92));fig.savefig(figures/(model+'_tool_history.png'),dpi=175);fig.savefig(figures/(model+'_tool_history.pdf'));pdf.savefig(fig);plt.close(fig)
            fdata[model]={'bins':bins.tolist(),'base':values[0].tolist(),'long_context':values[1].tolist(),'unit':'per-run maximum actual-request tool-history Qwen-template difference'}
    (figures/'figure_data.json').write_text(json.dumps(fdata,indent=2),encoding='utf-8')
    fig,axes=plt.subplots(5,2,figsize=(15,20))
    for i,model in enumerate(NAMES):
        for j,metric in enumerate(('max_request_history_tokens','max_request_tool_history_tokens')):
            vals=[[float(r[metric]) for r in rr if r['model']==model and r['variant']==v] for v in ('base','long_context')]
            bins=np.linspace(0,max(max(a) for a in vals)*1.02+1,26)
            for a,color,label in zip(vals,colors,['Base n=60','Long n=60']):axes[i,j].hist(a,bins=bins,color=color,alpha=.78,label=label)
            axes[i,j].set_title(NAMES[model]+(' — all nonfixed history' if j==0 else ' — tool-history only'))
            axes[i,j].set_xlabel('Maximum per-request local Qwen tokens');axes[i,j].set_ylabel('Trajectories');axes[i,j].legend(fontsize=8)
    fig.tight_layout();fig.savefig(figures/'history_vs_toolhistory_all5.png',dpi=140);plt.close(fig)
    fig,ax=plt.subplots(figsize=(11,5));x=np.arange(5)
    for offset,variant,color,label in [(-.18,'base',colors[0],'Base'),(.18,'long_context',colors[1],'Long Context')]:
        vv=[next(r for r in variants if r['model']==m and r['variant']==variant) for m in NAMES]
        rates=[float(r['success_rate']) for r in vv];bars=ax.bar(x+offset,rates,.35,color=color,label=label)
        for b,r in zip(bars,vv):ax.text(b.get_x()+b.get_width()/2,b.get_height()+.015,r['success']+'/'+r['scored'],ha='center',fontsize=9)
    ax.set_xticks(x,[NAMES[m].replace(' ','\n',1) for m in NAMES]);ax.set_ylim(0,1.1);ax.set_ylabel('Official success rate');ax.set_title('Corrected 600: 40 task conditions × 5 models × 3 repeats');ax.legend();fig.tight_layout();fig.savefig(figures/'official_success_by_model_variant.png',dpi=175);plt.close(fig)
    fig,ax=plt.subplots(figsize=(11,5));pos=np.arange(10);fixed=[];history=[];labels=[]
    for model in NAMES:
        for variant in ('base','long_context'):
            group=[r for r in rr if r['model']==model and r['variant']==variant]
            fixed.append(np.mean([float(r['first_local_fixed_input_tokens']) for r in group]));history.append(np.mean([float(r['first_local_history_excluding_fixed_tokens']) for r in group]));labels.append(model+'\n'+('Base' if variant=='base' else 'Long'))
    ax.bar(pos,fixed,color='#9c9c9c',label='Fixed system/tools (local)');ax.bar(pos,history,bottom=fixed,color=colors[0],label='Nonfixed visible history (local)')
    ax.set_xticks(pos,labels);ax.set_ylabel('Mean first-request local Qwen tokens');ax.set_title('Fixed input and working history: direct template re-encoding, not billing usage');ax.legend();fig.tight_layout();fig.savefig(figures/'fixed_vs_history_first_request.png',dpi=175);plt.close(fig)
    totals=read('score_validation.json');mv=read('metrics_validation.json');ref=read('references_validation.json');fees=rows('cost_by_phase_platform.csv');quota=rows('reference_quota.csv')
    newfees=[r for r in fees if r['phase']=='corrected_rerun'];historical=[r for r in fees if r['phase']!='corrected_rerun']
    oldknown=sum(float(r['known_cost_lower_bound_usd']) for r in historical);newknown=sum(float(r['known_cost_lower_bound_usd']) for r in newfees)
    summary=[{'model':NAMES[r['model']],'new':r['success']+'/120','rate':f"{float(r['success_rate']):.2%}",'old':r['old_success']+'/120','note':'旧Sonnet4.5 → 新Haiku5.5；非同模型对比' if r['model']=='haiku55' else '233项重采与367项兼容复用合并'} for r in scores]
    contents=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>BFCL证券交易修正版600项验收</title>',
        '<style>body{font:15px/1.65 "Microsoft YaHei",sans-serif;margin:32px auto;max-width:1250px;color:#111;padding:0 20px}h1,h2{color:#111}table{border-collapse:collapse;width:100%;font-size:13px}th,td{border:1px solid #aaa;padding:7px;vertical-align:top}th{background:#f5f5f5}.table-wrap{overflow:auto;margin:15px 0}img{max-width:100%;height:auto}code{overflow-wrap:anywhere}details{margin:18px 0}p{margin:12px 0}.notice{border:2px solid #555;padding:12px}@media print{body{max-width:none}tr,img{break-inside:avoid}details{display:block}}</style>',
        '<h1>BFCL证券交易：corrected_v2修正版离线验收</h1>',
        '<p class="notice"><b>600/600官方评分：411成功、189失败（68.50%）。</b>9项保存异常均由原官方评分器离线补评为失败；未重跑模型。原始冻结report保留591项状态，当前唯一合并结果为formal600_corrected.csv。</p>',
        '<p>固定20开发场景×Base/Long两条件×5模型×3次重复。233项重采、367项兼容复用（含84失败）；3次重复不是3个独立场景。旧600为445成功，当前与旧版同时存在模型、执行策略、参考选择和部分路由变化，不能将差异归因于某一修复。</p>',
        '<h2>1. 官方结果与新旧来源</h2>',table(summary,[('model','模型'),('new','修正后成功'),('rate','成功率'),('old','旧版成功'),('note','解释限制')]),embed(figures/'official_success_by_model_variant.png'),
        '<p>原始异常、补评依据和typed官方返回在supplemental_scores/；统一600清单逐项记录重采/复用、评分来源及原Sonnet身份。官方失败真实保留，不择优重复运行。</p>',
        '<h2>2. Qwen统计口径与五模型分布</h2>',
        '<p>计数器为当前冻结Qwen3.8-27B开源词表及官方chat template。全部history=移除固定system/developer与工具定义后的可见消息模板，包含用户、assistant普通文本、工具交互及格式开销；工具history=完整可见消息模板token数减去移除全部tool calls/observations后的模板token数。两次均不计工具定义、私有reasoning。二者不能互换。</p>',
        '<p>固定输入通过同一条实际消息重新渲染后做差，分别给出system和工具定义；按需工具返回仍属工作history。服务端usage另列，不将Qwen本地计数冒充计费token，不累计跨请求输入来判断单次长度。每张分布图每条件n=60，实际为20个任务条件×3次重复，包含失败。</p>']
    for model in NAMES:contents.append('<h3>'+html.escape(NAMES[model])+'</h3>'+embed(figures/(model+'_tool_history.png')))
    contents.extend(['<details><summary>全部history与工具history对照</summary>'+embed(figures/'history_vs_toolhistory_all5.png')+'</details>',embed(figures/'fixed_vs_history_first_request.png'),
        '<p>下表的checkpoint为600次重复中的协议候选位置，包含最终不合格重复，并非200组已选参考断点；有效断点另表列示。</p>',
        table([{k:r.get(k,'') for k in ('model','variant','metric','n','minimum','p25','median','p75','p90','maximum')} for r in stats if r['metric'] in ('max_request_tool_history_tokens','checkpoint_tool_history_tokens')],[('model','模型'),('variant','条件'),('metric','对象'),('n','n'),('minimum','最小'),('p25','P25'),('median','中位数'),('p75','P75'),('p90','P90'),('maximum','最大')]),
        '<h2>3. 当前协议的参考、断点和三图</h2>',
        f"<p>200个候选组中，{ref['valid_checkpoints']}个断点合格且独立重放/恢复通过，{ref['ineligible']}组没有合格重复；共{ref['graphs']}份图，其中{ref['reused_unchanged_graphs']}份经验证复用，{ref['new_graphs']}份新建。所有图来自同一真实断点已见历史，没有后续用户请求或隐藏答案；生成图不等于付费续跑。</p>",
        table(quota,[('model','模型'),('eligible_groups','合格候选'),('target','团队目标'),('selected','当前可选'),('shortfall','缺额')]),
        '<p><b>团队75条配额已满足：每模型15条，75条全部为Long Context；Base没有合格入选项。</b>84条合格候选与75条最终选中各自统计，不混用。下表为最终75条的有效断点长度。</p>',
        table([r for r in rows('reference_length_distributions.csv') if r['population']=='team_selected_75' and r['metric']=='checkpoint_tool_history_tokens' and int(r['n'])>0],[('model','模型'),('variant','条件'),('n','有效参考'),('minimum','最小'),('median','中位数'),('p90','P90'),('maximum','最大')]),
        '<p>先按终点长度、实际调用数、重复编号选择，不按成绩；默认第N−1次实际调用前，≤1000回退第N次，然后严格要求断点工具history&gt;1200。未达标不填充、不换题，也不强称200条全部合格。缺额清单完整保留。</p>',
        '<h2>4. 费用与资源</h2>',
        f'<p>本次重采2484个物理请求，2483个有已返回费用/usage；已知下界<b>${newknown:.9f}</b>，另有账本601一次未知费用。$0.0769735为预留而非实际消费。历史账本已知计价合计${oldknown:.9f}，与本次分别列出；OpenRouter采用返回cost，OpenAI是usage乘冻结价格，未核对账单。缓存输入为输入子集，缺失不当零。</p>',
        table(fees,[('phase','阶段'),('platform','平台'),('physical_requests','请求'),('known_cost_lower_bound_usd','已知费用下界$'),('unknown_cost_requests','未知费用请求'),('unknown_reservations_not_actual_usd','未知预留$（非消费）'),('input_tokens_known','已知输入'),('cached_input_tokens_known','缓存输入子集'),('output_tokens_known','已知输出'),('reasoning_tokens_known','已知推理'),('input_tokens_coverage','输入覆盖')]),
        '<h2>5. 旧五题40组兼容性</h2>'])
    if (OUT/'stage45_compatibility40.csv').exists():
        comp=rows('stage45_compatibility40.csv');contents.append(table(comp,[('scene','场景'),('group','组'),('old_official_success','旧成绩'),('compatible','可直接复用'),('reason','不兼容依据'),('new_readiness','新入口状态')]))
    contents.extend(['<p>旧40组34成功、6失败仍是旧实验真实成绩，不将其套到新图；离线补评、重建图均不是新续跑成绩。新40组尚未调用API，具体需付费组及准入见stage45_compatibility40.csv和stage45_rerun/。</p>',
        '<h2>6. 失败原因、场景覆盖与完整结果</h2>',
        '<p>失败类型采用实际停止原因、官方error_type以及可见执行错误分别记录；存在工具错误并不自动证明它是最终失败根因，未将验收失败泛化成“压缩丢信息”。</p>',
        table(rows('failure_categories.csv'),[('model','模型'),('variant','条件'),('observed_category','观测分类'),('runs','次数')]),
        '<details><summary>逐场景汇总（20场景，每景30项）</summary>'+table(rows('by_scene.csv'),[('scene','场景'),('scored','已评分'),('success','成功'),('failure','失败'),('success_rate','成功率'),('old_success','旧成功')])+'</details>',
        '<details><summary>600项完整清单（可浏览器查找task ID）</summary>'+table(rows('formal600_corrected.csv'),[('run_id','run ID'),('origin','来源'),('official_success','官方结果'),('score_source','评分来源'),('observed_failure_category','观测失败分类')])+'</details>',
        '<h2>7. 交付与限制</h2><p>原600、旧Sonnet、原始异常、旧图/ZIP/费用账本全部保留；新交付包另名。所有索引为包内相对路径并带SHA-256，原始模型请求与认证日志只提供脱敏副本。未经账单核对不能把已知下界写作最终消费。该集合是证券交易开发样本，混合来源及模型替换均需限定解释，不代表全BFCL或图方法效果。</p>',
        '<p>主要文件：formal600_corrected.csv、supplemental9.csv、history_per_run600.csv、history_per_request.csv、history_distributions.csv、references200.csv、graph_manifest.csv、graph_tokens.csv、cost_by_phase_platform.csv、stage45_compatibility40.csv。源码和固定版本与原始来源哈希一并交付。</p></html>'])
    (OUT/'REPORT.html').write_text('\n'.join(contents),encoding='utf-8')
    brief=f'''修正版证券交易600项已全部官方评分：411成功、189失败。原来缺的9项都是set序列化保存异常，已离线补评为失败，未重跑模型。五模型成功数：Muse104、Qwen85、GPT70、Gemini91、Haiku61（各120次）。旧版445成功中Claude是Sonnet4.5，本次为Haiku5.5，且233项重采、367项兼容复用，所以不能将总差异解释成某一种修复或模型能力变化。\n\n所有history图已按固定Qwen3.8-27B模板重算，五模型各一张直方图+累计分布图，每条件60次=20场景×3重复；工具history与去固定输入的全部history分别统计。当前{ref['valid_checkpoints']}个合格断点恢复通过、{ref['graphs']}份三图。团队所需75条已按长度规则选齐，每模型15条，全部Long Context。其余不合格候选完整保留，未换题凑数。\n\n本次重采已知计价$5.166424920，账本601另有一次未知费用，预留不是消费。旧五题40组保留为历史实验，不能拿34/40套到新断点或新图；新付费续跑本轮没有启动，准确组表及独立入口随包提供。'''
    (OUT/'TEAM_BRIEF.md').write_text(brief+'\n',encoding='utf-8')
    (OUT/'REPORT.md').write_text('# BFCL证券交易修正版600项\n\n'+brief+'\n\n完整表格和五模型图请打开REPORT.html；唯一评分清单formal600_corrected.csv，旧冻结report仍591是保留原summary的结果。\n',encoding='utf-8')
    print(json.dumps({'figures':len(list(figures.glob('*.png'))),'html_bytes':(OUT/'REPORT.html').stat().st_size,'score_completed':600,'success':411,'failure':189,'known_new_cost':newknown},ensure_ascii=False))

if __name__=='__main__':main()
