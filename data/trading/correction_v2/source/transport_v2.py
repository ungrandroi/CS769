"""Explicit routes, persisted retries/accounting, no blind ambiguous resend."""
import copy, datetime, email.utils, json, math, os, time, urllib.request, urllib.error
from decimal import Decimal
from bootstrap import *
import sys
sys.path.append(str(HERE.parent/'bfcl_trading_dual_v11'))
import atomic_io as io
io.HERE=HERE
read=io.read; dump=io.dump

class Pause(RuntimeError): pass

def build_request(model, messages, tools, cfg):
    body={'model':model['id'],'messages':copy.deepcopy(messages),'tools':copy.deepcopy(tools),
          'tool_choice':'auto','stream':False}
    if model['platform']=='openai':
        body.update(max_completion_tokens=cfg['max_output_tokens'],reasoning_effort='none',parallel_tool_calls=False)
        # Empty provider metadata is not a native OpenAI wire parameter.
        for msg in body['messages']:
            for field in ('reasoning','reasoning_details','annotations'):
                if not msg.get(field):msg.pop(field,None)
    else:
        body.update(max_tokens=cfg['max_output_tokens'], reasoning=copy.deepcopy(model['reasoning_request']),
            provider={'only':[model['provider_tag']],'order':[model['provider_tag']],
                      'allow_fallbacks':False,'require_parameters':True},usage={'include':True})
        if model['alias']=='haiku55':body['cache_control']={'type':'ephemeral'}
        if model.get('cache_mode')=='alibaba_explicit_message':
            # The provider's documented explicit content-block breakpoint.
            # Exactly one trailing cacheable block; original text is unchanged.
            for msg in reversed(body['messages']):
                if msg.get('role') in ('user','system','assistant') and isinstance(msg.get('content'),str) and msg['content']:
                    msg['content']=[{'type':'text','text':msg['content'],'cache_control':{'type':'ephemeral'}}]
                    break
    return body

def estimate(model, body):
    """Explicit conservative heuristic, NOT a native token/strict fee bound."""
    import tiktoken
    os.environ.setdefault('TIKTOKEN_CACHE_DIR',str(PROJECT/'outputs/baseline/graph_compare/token_cache'))
    enc=tiktoken.get_encoding('o200k_base')
    proxy=len(enc.encode(json.dumps(body,ensure_ascii=False,separators=(',',':')),disallowed_special=()))
    predicted=math.ceil(proxy*2)+2048
    output=body.get('max_tokens',body.get('max_completion_tokens'))
    if predicted+output>model['context_length']:
        raise Pause('Conservative full-request context estimate exceeds capacity; no truncation')
    prices=[model['pricing']]+model['pricing'].get('overrides',[])
    # Unknown exact input tier: take the highest applicable published tariffs;
    # cache writes may exceed ordinary input. Never assume a hit for admission.
    inprice=max(Decimal(p[k]) for p in prices for k in ('prompt','input_cache_write','input_cache_write_1h') if k in p)
    outprice=max(Decimal(p['completion']) for p in prices if 'completion' in p)
    amount=(Decimal(predicted)*inprice+Decimal(output)*outprice)*Decimal('1.10')+Decimal('.01')
    return {'method':'o200k JSON proxy x2 +2048; heuristic not native', 'proxy_tokens':proxy,
            'estimated_input_tokens':predicted,'reserved_output_tokens':output,'context_limit':model['context_length'],
            'reservation_usd':str(amount),'cache_hit_assumed':False,'actual_cost_usd':None}

def cost_of(model, response):
    u=response.get('usage') or {}
    if model['platform']=='openrouter':
        c=u.get('cost')
        if u.get('is_byok') or c is None:return None,'unknown_platform_cost'
        value=Decimal(str(c))
        if not value.is_finite() or value<0:raise Pause('Invalid platform cost')
        return str(value),'OpenRouter reported cost'
    a=u.get('prompt_tokens');b=u.get('completion_tokens');cached=(u.get('prompt_tokens_details') or {}).get('cached_tokens')
    if not all(isinstance(x,int) for x in (a,b,cached)) or not 0<=cached<=a:return None,'native_usage_or_cache_missing'
    p=model['pricing']
    return str(Decimal(a-cached)*Decimal(p['prompt'])+Decimal(cached)*Decimal(p['input_cache_read'])+Decimal(b)*Decimal(p['completion'])),'OpenAI usage-times-frozen-price; not invoice'

def validate(model,response):
    if response.get('error') or not response.get('choices'):raise Pause('Saved response has error/no choices')
    if model['platform']=='openrouter' and response.get('provider')!=model['provider_name']:
        raise Pause('Fixed provider mismatch; no fallback')
    if response.get('model') not in (model['id'],model['canonical_slug']):
        raise Pause('Fixed model mismatch; no fallback')
    msg=response['choices'][0]['message'];u=response.get('usage') or {}
    rt=(u.get('completion_tokens_details') or {}).get('reasoning_tokens')
    reasoning_text=bool(msg.get('reasoning') or msg.get('reasoning_details'))
    mode='off' if model['alias'] in ('gpt','qwen','haiku55') else 'minimum_not_off'
    proof={'requested_reasoning':model['reasoning_request'],'mode':mode,'observed_reasoning_tokens':rt,
           'reasoning_text_present':reasoning_text,'server_effort_confirmed':False,
           'cache_read_tokens':(u.get('prompt_tokens_details') or {}).get('cached_tokens'),
           'cache_write_tokens':(u.get('prompt_tokens_details') or {}).get('cache_write_tokens'),
           'cache_hit_not_guaranteed':True}
    if mode=='off' and ((isinstance(rt,int) and rt>0) or reasoning_text):
        raise Pause('Thinking-off request returned reasoning; response saved, stop before tools')
    if mode=='off' and rt is None and not reasoning_text:
        proof['verification']='off_requested_no_text_usage_unreported'
    elif mode=='off':proof['verification']='verified_zero_usage_no_reasoning_text'
    else:proof['verification']='minimum_requested_usage_recorded_not_off'
    return proof

def backoff(error, attempt, now):
    h=error.get('headers') or {};wait=min(60,2**attempt)
    ra=h.get('retry-after')
    if ra:
        try:wait=max(wait,float(ra))
        except ValueError:
            try:wait=max(wait,email.utils.parsedate_to_datetime(ra).timestamp()-now)
            except (ValueError,TypeError):pass
    reset=h.get('x-ratelimit-reset')
    if reset:
        try:
            r=float(reset);r=r/1000 if r>1e12 else r
            wait=max(wait,r-now)
        except ValueError:pass
    return max(0,wait)+1.0

def send(model,body,logical,owner,opener=None,sleeper=time.sleep):
    logical=Path(logical);ledgerpath=HERE/'results/ledger.json'
    cfg=read(HERE/'config.json')
    for attempt in range(1+cfg['max_additional_http429_retries']):
        dest=logical/'attempts'/f'{attempt:02d}';respath=dest/'response.json'
        reqpath=dest/'request.json'
        if respath.exists():
            if read(reqpath)!=body:raise Pause('Saved request changed; refuse response reuse')
            response=read(respath);ad=read(dest/'admission.json');ledger=read(ledgerpath)
            row=next(r for r in ledger['requests'] if r['id']==ad['ledger_id'])
            # Response persisted before ledger settlement: settle from it, no resend.
            c,basis=cost_of(model,response)
            row.update(usage=response.get('usage'),accounted_cost_usd=c,cost_basis=basis,
                       response_id=response.get('id'),status='settled' if c is not None else 'usage_received_cost_unknown')
            dump(ledgerpath,ledger);proof=validate(model,response);dump(dest/'settings_validation.json',proof)
            if c is None:raise Pause('Saved response cost unknown; reconcile without resending')
            return response,read(dest/'response_meta.json').get('http_seconds',0) if (dest/'response_meta.json').exists() else 0
        if (dest/'admission.json').exists() or reqpath.exists():
            if reqpath.exists() and read(reqpath)!=body:raise Pause('Persisted request differs; no resend')
            ep=dest/'http_error.json'
            if not ep.exists():raise Pause('Ambiguous inflight outcome; retain unknown cost, no blind resend')
            error=read(ep)
            if error.get('http_status')!=429 or attempt>=cfg['max_additional_http429_retries']:
                raise Pause('Service/auth/quota failure or persistent 429; saved and paused')
            marker=dest/'retry_wait.json'
            if not marker.exists():
                wait=backoff(error,attempt,time.time());dump(marker,{'deadline':time.time()+wait,'planned_seconds':wait,'additional_retry':attempt+1})
            meta=read(marker);start=time.time();sleeper(max(0,meta['deadline']-start));meta['actual_wait_seconds']=meta.get('actual_wait_seconds',0)+time.time()-start;dump(marker,meta)
            continue
        # Check key presence before reserving or creating a request; no key value is logged.
        name='OPENAI_API_KEY' if model['platform']=='openai' else 'OPENROUTER_API_KEY'
        if not os.environ.get(name):raise Pause(name+'_missing_in_current_process')
        prediction=estimate(model,body)
        ledger=read(ledgerpath) if ledgerpath.exists() else {'budget_policy':cfg['budget'],'requests':[]}
        existing=[r for r in ledger['requests'] if r['request_path']==dest.relative_to(HERE).as_posix()]
        if existing:
            raise Pause('Reservation persisted before request files; ambiguous outcome, no duplicate reservation/send')
        cap=cfg['budget']['new_local_cap_usd'];known=sum((Decimal(r['accounted_cost_usd']) for r in ledger['requests'] if r.get('accounted_cost_usd') is not None),Decimal(0))
        if cap is not None and known+Decimal(prediction['reservation_usd'])>Decimal(cap):raise Pause('Next reservation exceeds explicit budget')
        rat=HERE/'results/rate_state.json';rates=read(rat) if rat.exists() else {};ident=model['platform']+':'+model['id']
        start=time.time();sleeper(max(0,rates.get(ident,0)+model['minimum_interval_seconds']-start))
        rates[ident]=time.time();dump(rat,rates)
        row={'id':len(ledger['requests'])+1,'owner':owner,'model':model['alias'],'platform':model['platform'],
             'attempt':attempt,'request_path':dest.relative_to(HERE).as_posix(),'created':time.time(),
             'reserved_usd':prediction['reservation_usd'],'accounted_cost_usd':None,'usage':None,'status':'reserved_before_send'}
        ledger['requests'].append(row);dump(ledgerpath,ledger)
        # The first atomic creation starts from a plain dict. Reload its CAS
        # token before settlement, just as on all subsequent ledger writes.
        row_id=row['id'];ledger=read(ledgerpath)
        row=next(r for r in ledger['requests'] if r['id']==row_id)
        dump(reqpath,body);dump(dest/'admission.json',{'ledger_id':row['id'],'request_sha256':digest(body),'prediction':prediction})
        url='https://api.openai.com/v1/chat/completions' if model['platform']=='openai' else 'https://openrouter.ai/api/v1/chat/completions'
        # Values are used exclusively for the Authorization header.
        key=os.environ[name]
        req=urllib.request.Request(url,data=json.dumps(body).encode('utf-8'),headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
        started=time.perf_counter()
        try:
            with (opener or urllib.request.urlopen)(req,timeout=180) as response:raw=response.read().decode('utf-8')
            response=json.loads(raw.replace(key,'[REDACTED_API_KEY]'))
        except urllib.error.HTTPError as exc:
            error={'http_status':exc.code,'body':exc.read().decode('utf-8',errors='replace').replace(key,'[REDACTED_API_KEY]'),
                   'headers':{k.lower():v for k,v in exc.headers.items() if k.lower() in ('retry-after','x-ratelimit-reset','x-request-id','request-id','date')}}
            dump(dest/'http_error.json',error)
            row.update(status='http_error_actual_cost_unknown',http_status=exc.code,http_seconds=time.perf_counter()-started)
            dump(ledgerpath,ledger)
            # Re-enter the same persisted attempt to process its backoff.
            return send(model,body,logical,owner,opener,sleeper)
        except (Exception,KeyboardInterrupt):
            row.update(status='ambiguous_inflight_actual_cost_unknown',http_seconds=time.perf_counter()-started);dump(ledgerpath,ledger)
            raise Pause('Interrupted/transport outcome unknown; no automatic resend') from None
        dump(respath,response);dump(dest/'response.share.json',redact(response))
        dump(dest/'response_meta.json',{'http_seconds':time.perf_counter()-started,'rate_wait_seconds':max(0,rates[ident]-start)})
        # Settlement/validation follows the exact same saved-response recovery path.
        return send(model,body,logical,owner,opener,sleeper)
    raise Pause('Retry limit exhausted')
