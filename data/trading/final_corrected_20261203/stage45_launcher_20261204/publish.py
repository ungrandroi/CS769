"""Publish derived reports only to the user branch; never force or merge."""
import hashlib,json,shutil,subprocess,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;PROJECT=HERE.parents[1]
REPO=PROJECT.parents[1]/'CS769-upload'
REPORT=PROJECT/'outputs/bfcl_corrected_final_20261203/stage45_rerun/analysis/new40'
PREFIX='data/trading/final_corrected_20261203/stage45_new40'
def git(*args,check=True):return subprocess.run(['git','-C',str(REPO),*args],check=check,text=True,capture_output=True,encoding='utf-8')
def main():
    proof=json.loads((REPORT/'verification.json').read_text(encoding='utf-8'))
    if not proof['new_physical_requests']:raise RuntimeError('No new experiment requests/results: do not publish a fabricated result')
    if git('branch','--show-current').stdout.strip()!='jiato/trajectory-data':raise RuntimeError('Expected jiato/trajectory-data; no branch switch performed')
    if git('remote','get-url','origin').stdout.strip().rstrip('/') not in ('https://github.com/ungrandroi/CS769.git','https://github.com/ungrandroi/CS769'):
        raise RuntimeError('Unexpected origin; no upload performed')
    if git('diff','--cached','--quiet',check=False).returncode:
        raise RuntimeError('Existing staged changes must be resolved first; no mixed commit performed')
    dirty=git('status','--porcelain','--untracked-files=all').stdout.splitlines()
    if any(not (x[3:].replace('\\','/').startswith(PREFIX+'/') or x[3:]=='data/trading/UPLOAD_MANIFEST.json') for x in dirty):
        raise RuntimeError('Repository has unrelated uncommitted changes; report saved, no stash/reset performed')
    target=REPO/PREFIX;target.mkdir(parents=True,exist_ok=True)
    for name in ('comparison.png','comparison_pending.png','REPORT.html','SUMMARY.md','results40.csv','methods.csv','request_usage.csv','verification.json','source_hashes.json'):
        if (REPORT/name).exists():shutil.copyfile(REPORT/name,target/name)
    root=REPO/'data/trading';files=[p for p in root.rglob('*') if p.is_file() and p.name!='UPLOAD_MANIFEST.json']
    manifest={'version':'corrected-stage45-new40-results','files':[{'path':p.relative_to(root).as_posix(),'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(files)],'no_credentials_or_archives_in_git':True}
    (root/'UPLOAD_MANIFEST.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    git('add','--',PREFIX,'data/trading/UPLOAD_MANIFEST.json')
    if git('diff','--cached','--quiet',check=False).returncode:
        git('commit','-m',f"Update corrected GPT Long new40: scored {proof['scored']}/40")
    pushed=git('push','origin','HEAD:refs/heads/jiato/trajectory-data',check=False)
    if pushed.returncode:raise RuntimeError('Git push failed; all local results retained. Retry Report -Publish after resolving Git authentication/divergence. Exit '+str(pushed.returncode))
    print('Published https://github.com/ungrandroi/CS769/commit/'+git('rev-parse','HEAD').stdout.strip())
if __name__=='__main__':main()
