"""Copy only reviewed public derived files to the existing user branch."""
import shutil
from shared import *
GIT=PROJECT.parents[1]/'CS769-upload'
TRADING=GIT/'data/trading';DEST=TRADING/'final_corrected_20261203'

def main():
    delivery=read(OUT/'handoff/DELIVERY.json');package=OUT/'handoff/main'
    assert (package/'PACKAGE_VALIDATION.json').exists()
    DEST.mkdir(exist_ok=True)
    for name in ('REPORT.html','REPORT.md','TEAM_BRIEF.md','POWERSHELL_COMMANDS.txt','TESTS.log','SANITIZATION_TESTS.log','privacy_validation.json'):
        shutil.copyfile(OUT/name,DEST/name)
    for name in ('score_validation.json','metrics_validation.json','references_validation.json','COUNTING_SCOPE.json','DERIVED_VALIDATION.json','DERIVED_FREEZE.json'):
        if (OUT/name).exists():shutil.copyfile(OUT/name,DEST/name)
    for name in ('formal600_corrected.csv','by_model.csv','by_model_variant.csv','by_origin.csv','by_scene.csv','by_scene_model_variant.csv',
                 'failure_categories.csv','history_per_run600.csv','history_distributions.csv','reference_length_distributions.csv',
                 'references200.csv','reference_quota.csv','graph_manifest.csv','graph_tokens.csv','cost_by_phase_platform.csv',
                 'supplemental9.csv','stage45_compatibility40.csv','resources_by_model_variant_origin_outcome.csv'):
        shutil.copyfile(package/'index'/name,DEST/name)
    shutil.copyfile(package/'selected/index.csv',DEST/'selected75_index.csv')
    for path in (OUT/'figures').glob('*'):
        if path.is_file():target=DEST/'figures'/path.name;target.parent.mkdir(exist_ok=True);shutil.copyfile(path,target)
    for path in OUT.glob('*.py'):
        target=DEST/'source'/path.name;target.parent.mkdir(exist_ok=True);shutil.copyfile(path,target)
    shutil.copyfile(OUT/'stage45_rerun/plan40.json',DEST/'stage45_plan40.json')
    shutil.copyfile(OUT/'stage45_rerun/freeze.json',DEST/'stage45_freeze.json')
    shutil.copyfile(OUT/'stage45_rerun/config.json',DEST/'stage45_config.json')
    save(DEST/'DELIVERY.json',delivery)
    (DEST/'README.md').write_text('''# 当前修正版：600项完整官方评分

600/600有效评分，411成功、189失败；233项重新采集、367项兼容历史复用，失败未挑选重跑。9项原set序列化异常离线补评为失败，原件不覆盖。当前权威清单为formal600_corrected.csv（包内索引按两个新ZIP合并后的根目录解析，不按Git目录解析）。

五模型成功数：Muse104、Qwen85、GPT70、Gemini91、Haiku61（各120）。旧600为445成功，其中Claude为Sonnet4.5，不能当作同模型控制实验。五张统一Qwen工具history直方图/CDF见figures/；每版本n=60=20场景×3重复，不是60个独立场景。

200候选中84个有效断点、84个恢复验证、252图（243验证复用、9新建）；团队75条标准records选齐，每模型15条、全部Long Context。完整selected/BFCL/...、工具状态/RNG、三图、渲染请求及源码在新Handoff ZIP，600条脱敏轨迹及6465份实际请求/响应在新FullTrajectories ZIP。原始逐字节日志未公开，来源/分享副本分别有SHA。

费用：本轮已知下界$5.166424920；账本601另有未知费用，预留$0.0769735非消费。OpenRouter返回cost与OpenAI usage估价分列；历史费用不混入本轮。新40组尚未运行，旧40组全部保留为历史结果，不能套到新图。准确40项见stage45_compatibility40.csv；原工作区可执行命令见POWERSHELL_COMMANDS.txt。

source/是本轮离线核算/独立新续跑入口源码；其运行依赖原工作区目录和既有BFCL安装，并非独立单文件软件包。固定上游源码和计数器随新交接包提供；不修改上游visualization/或其他人的数据。HTML可直接下载到本地打开，无在线CDN。旧Release和fivecases40/不改。

下载、大小与SHA见../ARTIFACTS.json；实际发布状态见DELIVERY.json，未发布的链接不得当作已可用。数据包中的完整轨迹、最终分数、环境状态和未来记录不得送入压缩器，只有所选checkpoint的可见request才是输入。
''',encoding='utf-8')
    readme=TRADING/'README.md';text=readme.read_text(encoding='utf-8')
    begin=text.index('<!-- correction-status-start -->');end=text.index('<!-- correction-status-end -->')+len('<!-- correction-status-end -->')
    replacement='''<!-- correction-status-start -->
> **2026-12-03最终修正版已完成离线验收**：600/600官方评分，411成功、189失败；233项重采、367项兼容复用。缺的9项均已离线补评为失败，原始异常保留。团队75条（每模型15，全部Long）已按固定Qwen/单工具/严格断点>1200规则选齐，84个合格断点恢复通过、252份三图。**当前报告与新交接包见[final_corrected_20261203](final_corrected_20261203/README.md)及[ARTIFACTS.json](ARTIFACTS.json)**。下方2026-12-01两包、旧Sonnet及旧40组仅为历史材料，不是新版结果。
<!-- correction-status-end -->'''
    text=text[:begin]+replacement+text[end:]
    text=text.replace('本目录没有新的15×5 BFCL/10×5 AppWorld标准JSON，也不改写现有data/index.csv。报告、图和交接清单只是辅助/历史材料，不能当成标准轨迹已全部上传。','旧包不含新版标准JSON；当前新交接包另有75条BFCL标准records（每模型15条），不含新的AppWorld轨迹，不改写其他领域data/index.csv。详见上方最终修正版入口。')
    readme.write_text(text,encoding='utf-8')
    art=read(TRADING/'ARTIFACTS.json');art['historical_archives_preserved']=True
    art['current_corrected_delivery']={'directory':'final_corrected_20261203','release_tag':'jiato-trading-corrected-v2-20261203',
        'release_url':None,'status':'prepared_not_uploaded','archives':delivery['archives']}
    save(TRADING/'ARTIFACTS.json',art)
    (TRADING/'correction_v2/README.md').write_text('''# corrected_v2代码与准备记录（历史快照）

本目录的config/source/清单为修正版采集前冻结快照，保留不覆盖；其中paid_validation/not_run及旧status.json是当时记录，不能代表最终状态。

**最终采集与离线补评已完成：600评分、411成功、189失败；233重采、367复用。** 当前权威结果、统一Qwen统计、75条选中记录、84有效断点/252图和新交付链接见[最终修正版](../final_corrected_20261203/README.md)与[ARTIFACTS.json](../ARTIFACTS.json)。旧状态文件不静默改成新成绩。

原protocol/model_support/freeze/rerun_manifest继续用于核对当时计划；新报告逐项保存来源和评分依据，Haiku5.5实际重采，不映射旧Sonnet分数。旧40组为历史实验，新40组尚未付费。
''',encoding='utf-8')
    files=[p for p in TRADING.rglob('*') if p.is_file() and p.name!='UPLOAD_MANIFEST.json']
    save(TRADING/'UPLOAD_MANIFEST.json',{'version':'bfcl-corrected600-final-20261203','files':[{'path':p.relative_to(TRADING).as_posix(),'bytes':p.stat().st_size,'sha256':sha(p)} for p in sorted(files)],'no_credentials_or_archives_in_git':True})
    print(json.dumps({'files':len(files),'destination':str(DEST),'release_status':'prepared_not_uploaded'}))

if __name__=='__main__':main()
