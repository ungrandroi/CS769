"""Derived offline delivery; never writes the frozen capture or its ledgers."""
import copy,csv,functools,hashlib,json,math,sys
from pathlib import Path
OUT=Path(__file__).resolve().parent
PROJECT=OUT.parents[1]
CAPTURE=PROJECT/'outputs/bfcl_trading_corrected_v2'
sys.path.insert(0,str(CAPTURE))
import collector as capture
import cli as capture_cli
from bootstrap import Environment,task,tools_for,official_score,digest,redact
from common import pack,unpack
from history_counter import make_counter
from policy import breakpoint,choose,apply_calls,visible_assistant
_public_task=task
@functools.lru_cache(maxsize=64)
def _cached_public_task(task_id):return _public_task(task_id)
def task(task_id):return copy.deepcopy(_cached_public_task(task_id))
# Public static dataset I/O only; each caller still receives an independent
# object. No ground-truth or simulator state is cached or changed.
capture.task=task

def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def rows(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def csvout(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in data for k in r)));w.writeheader();w.writerows(data)
def safe(value):
    if isinstance(value,set):return {'@set':[safe(x) for x in sorted(value,key=repr)]}
    if isinstance(value,tuple):return {'@tuple':[safe(x) for x in value]}
    if isinstance(value,dict):return {k:safe(v) for k,v in value.items()}
    if isinstance(value,list):return [safe(v) for v in value]
    if isinstance(value,float) and not math.isfinite(value):return {'@float':repr(value)}
    return value
def quantile(values,q):
    values=sorted(v for v in values if isinstance(v,(int,float)))
    if not values:return None
    i=(len(values)-1)*q;a=int(i);b=min(a+1,len(values)-1)
    return values[a]+(values[b]-values[a])*(i-a)
def distributions(values):
    vals=[v for v in values if isinstance(v,(int,float))]
    return {'n':len(vals),'minimum':min(vals) if vals else None,'p25':quantile(vals,.25),'median':quantile(vals,.5),
            'p75':quantile(vals,.75),'p90':quantile(vals,.9),'maximum':max(vals) if vals else None}

