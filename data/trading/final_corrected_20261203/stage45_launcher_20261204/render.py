"""Same 5-column x 8-row Chinese layout; document runtime only, no API."""
import base64,csv,html,json,math
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
HERE=Path(__file__).resolve().parent;PROJECT=HERE.parents[1]
REPORT=PROJECT/'outputs/bfcl_corrected_final_20261203/stage45_rerun/analysis/new40'

def draw(report=REPORT):
    data=json.loads((report/'report_data.json').read_text(encoding='utf-8'));proof=data['summary'];rows=data['rows'];methods=data['methods']
    by={(int(r['scene']),r['group']):r for r in rows};scenes=[123,124,129,135,119]
    im=Image.new('RGB',(2400,1370),'white');d=ImageDraw.Draw(im);font=Path('C:/Windows/Fonts/msyh.ttc')
    def text(x,y,value,size=25):d.text((x,y),str(value),font=ImageFont.truetype(str(font),size),fill='black')
    def val(x,fmt='.2f'):return '—' if x is None else format(float(x),fmt)
    complete=proof['scored']==40
    text(40,25,f"新版GPT-5.1 Long：五题 × 八组，已官方评分 {proof['scored']}/40",40)
    text(40,88,f"{proof['success']}通过、{proof['failure']}失败；每题每组一次。已知计价下界 ${float(proof['known_cost_lower_bound_usd']):.9f}；未知费用请求 {proof['unknown_cost_requests']} 笔",27)
    text(40,143,'各格：官方结果 / 实际初始记忆token / 保留率；未发送或缺失不记零',24)
    for x,t in [(40,'组别'),*[(300+i*210,'场景 '+str(s)) for i,s in enumerate(scenes)],(1390,'通过数'),(1580,'五题费用构成 ($)'),(2160,'平均续跑秒')]:text(x,200,t,24)
    blue='#416d9c';gray='#c8c8c8';d.rectangle((1580,151,1605,166),fill=blue);text(1618,142,'续跑',22)
    d.rectangle((1710,151,1735,166),fill=gray);text(1748,142,'编辑/摘要',22)
    totals=[float(m['continuation_known_cost_lower_bound_usd'] or 0)+float(m['editing_summary_known_cost_lower_bound_usd'] or 0) for m in methods]
    maximum=max(totals,default=0);axis=max(1,math.ceil(maximum*4)/4)
    labels={'not_run':'未运行','interrupted_or_paused':'中断/暂停','scoring_exception':'评分异常','editor_failure':'编辑失败'}
    for j,m in enumerate(methods):
        y=250+j*86;group=m['group'];text(40,y+14,m['group_name'],27)
        for i,scene in enumerate(scenes):
            x=285+i*210;r=by[(scene,group)];ok=r['official_success']
            d.rectangle((x,y,x+195,y+73),fill='#f4f4f4' if ok is True else '#f4dddd' if ok is False else '#fff6dc',outline='#d0d0d0')
            text(x+12,y+5,'通过' if ok is True else '失败' if ok is False else labels.get(r['status'],r['status']),23)
            ratio='—' if r['retention_ratio'] is None else f"{100*r['retention_ratio']:.2f}%"
            token='—' if r['memory_after_tokens'] is None else f"{r['memory_after_tokens']:,}"
            text(x+10,y+40,token+' / '+ratio,18)
        text(1395,y+11,f"{m['success']}/5",28);text(1395,y+48,f"已评{m['scored']}",17)
        c=m['continuation_known_cost_lower_bound_usd'];e=m['editing_summary_known_cost_lower_bound_usd']
        if m['physical_requests']:
            a=float(c or 0);b=float(e or 0);d.rectangle((1580,y+22,1580+400*a/axis,y+47),fill=blue)
            if b:d.rectangle((1580+400*a/axis,y+22,1580+400*(a+b)/axis,y+47),fill=gray)
            text(1990,y+18,('≥' if m['unknown_cost_requests'] else '')+f'{a+b:.6f}',22)
        else:text(1750,y+18,'未运行',22)
        text(2180,y+13,val(m['continuation_mean_seconds']),25);text(2180,y+48,m['continuation_time_coverage'],17)
    d.line((1580,941,1980,941),fill='black')
    for i in range(5):text(1570+100*i,949,f'{axis*i/4:g}',18)
    notes=[
        'Qwen3.8-27B：固定开源词表及官方模板；统计来自新版首次真实发送请求，不导入旧40组成绩。',
        'Identity=去固定输入的可见消息模板；其余=实际记忆正文（含图说明/可见用户请求）。统一模板长度另列CSV。',
        '保留率=图/摘要正文 ÷ 原断点工具history模板差分；Identity不强记100%。不是服务端计费token。',
        '费用=本新批次真实usage×冻结价，非账单确认；包含重试、编辑及摘要。未知费用不当零，预留不算消费。',
        '缓存是输入子集。时间为已评分运行的续段活动墙钟（含失败）；覆盖率另列，不据此单独推断效率。',
        '五个开发场景，每题每组一次；初始保留率不匹配，不能据小样本认定某种方法稳定更好。',
        '本图尚未完成：未运行、暂停及评分异常如实保留；不得解读为40组已经完成。' if not complete else '40组均有有效官方评分；详细停止原因、官方错误类型、删除内容、usage及来源见HTML/CSV。']
    for i,note in enumerate(notes):text(40,1000+45*i,note,22)
    target=report/('comparison.png' if complete else 'comparison_pending.png');im.save(target)
    def esc(x):return html.escape('未记录' if x is None else str(x))
    def table(rr,columns):return '<div class="scroll"><table><tr>'+''.join('<th>'+esc(t)+'</th>' for _,t in columns)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(r.get(k))+'</td>' for k,_ in columns)+'</tr>' for r in rr)+'</table></div>'
    summary=f"新版固定40组：已评分{proof['scored']}，通过{proof['success']}，失败{proof['failure']}；物理请求{proof['new_physical_requests']}。已知计价下界${proof['known_cost_lower_bound_usd']}，未知费用{proof['unknown_cost_requests']}笔。"
    content='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>新版GPT Long40组</title><style>body{font:16px/1.6 "Microsoft YaHei",sans-serif;color:#111;max-width:1600px;margin:30px auto;padding:0 20px}img{width:100%}.scroll{overflow:auto}table{border-collapse:collapse;font-size:13px}th,td{border:1px solid #888;padding:7px;white-space:normal}pre{white-space:pre-wrap}</style><h1>新版GPT Long五题×八组</h1><p>'+esc(summary)+'</p>'
    if not complete:content+='<p><b>尚未完成，当前不是40组完整实验结论。没有导入旧成绩、补造usage或把未运行当作失败。</b></p>'
    content+='<img alt="新版五题八组真实进度与结果" src="data:image/png;base64,'+base64.b64encode(target.read_bytes()).decode()+'">'
    content+='<h2>逐组汇总</h2>'+table(methods,[('group_name','组'),('success','成功/5'),('scored','已评分/5'),('failure','失败'),('continuation_known_cost_lower_bound_usd','续跑已知$'),('editing_summary_known_cost_lower_bound_usd','编辑/摘要已知$'),('unknown_cost_requests','未知费用请求'),('continuation_mean_seconds','平均续跑秒'),('continuation_time_coverage','时间覆盖')])
    content+='<h2>全部40个预定组合</h2>'+table(rows,[('scene','场景'),('group_name','组'),('status','状态'),('official_success','官方通过'),('official_error_type','官方错误类型（非推测根因）'),('stop_reason','停止原因'),('memory_after_tokens','实际初始记忆Qwen token'),('retention_ratio','保留率'),('original_tool_history_denominator','原工具history分母'),('unified_nonfixed_template_input_tokens','统一去固定模板token'),('deletion_description','删除内容'),('model_rounds','续段交互轮数'),('actual_tool_calls','实际工具次数'),('protocol_rejections','整批拒绝'),('total_known_cost_lower_bound_usd','已知费用下界$'),('unknown_cost_requests','未知费用请求'),('continuation_seconds','续段墙钟秒'),('continuation_input_tokens_known_sum','输入token已知和'),('continuation_cached_input_tokens_known_sum','缓存输入子集'),('continuation_output_tokens_known_sum','输出token已知和'),('continuation_reasoning_tokens_known_sum','推理token已知和')])
    content+='<h2>口径与限制</h2><ul>'+''.join('<li>'+esc(proof[k])+'</li>' for k in ('tokenizer','memory_scope','retention_scope','unified_measurement_also_recorded','cost_scope','time_scope'))+'</ul>'
    content+='<p>全部为已用于开发的固定场景123/124/129/135/119，每组仅一次。官方验收读取新运行完整decoded和原任务初始状态；报告不重跑评分器。三图删除仅改变可见证据，不撤销断点前状态。当前停止原因与官方错误类型分列，未经逐步轨迹复盘不声称某记忆表示导致失败。</p><p>证据：results40.csv、methods.csv、request_usage.csv、source_hashes.json、verification.json。原始日志保留在新批次results目录；分享报告不包含凭证、工具参数值或隐藏评分目标。</p></html>'
    (report/'REPORT.html').write_text(content,encoding='utf-8');(report/'SUMMARY.md').write_text('# 新版GPT Long40组\n\n'+summary+'\n\n'+('尚未完成，不下方法效果结论。' if not complete else '五个开发场景，每题每组一次，不能推广稳定方法优势。')+'\n',encoding='utf-8')
    print(json.dumps({'png':str(target),'html':str(report/'REPORT.html'),'scored':proof['scored'],'complete':complete},ensure_ascii=False))

if __name__=='__main__':draw()
