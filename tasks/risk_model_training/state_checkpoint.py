"""Executable state checkpoint: materialize inherited state, retain observations.

This is an added content operation, not an alternate graph kind or a solver
instruction. A checkpoint is an initial state with no earlier transition edges.
All input/return witnesses remain in the archived pre-operation version.
"""
from copy import deepcopy
import json
from cs769.models.pilot_edits import compact, digest
from cs769.models.graphs.mixed_graph import apply_domain_delta
from cs769.models.graph_memory.semantic_candidates import decoded
from .oracle import leaves, typed_equal
from cs769.models.graph_memory.operation_space import STOP, canonical, enumerate_legal as source_operations

CHECKPOINT = 'materialize_current_state_checkpoint'


def materialize(graph):
    states = graph['state_nodes']
    memo = {}
    def state(key):
        if key in memo: return deepcopy(memo[key])
        node = states[key]
        if 'inherits' not in node:
            value = deepcopy(node)
        else:
            value = state(node['inherits'])
            changes = deepcopy(node['changes'])
            updates = changes.pop('domain_state_updates', [])
            objects = changes.pop('objects_updated', [])
            for update in objects:
                index = update.pop('object_index')
                while len(value['objects'])<=index: value['objects'].append({})
                value['objects'][index].update(update)
            value.update(changes)
            if updates: value['domain_state']=apply_domain_delta(value['domain_state'],updates)
        memo[key]=deepcopy(value)
        return value
    return state(graph['current_state'])


def checkpoint(version, count):
    """Only observed values; every entity is current state or dated observation.

Travel's old adapter is unmodeled. Build receipt-backed booking/session/budget
state here rather than treating a tool name as proof of success. Never use the
reference plan, future arguments, simulator state, task answer or task number.
"""
    result=deepcopy(version)
    state=materialize(version['graph'])
    entities=state['domain_state']['entities']
    for entity in entities.values():
        entity.pop('versions',None)
        entity.pop('evidence',None)
    observations=[]
    calls={c['id']:c['function'] for m in version['history'] for c in m.get('tool_calls',[])}
    for m in version['history']:
        if m.get('role')!='tool':continue
        cid=m['tool_call_id'];call=calls[cid];name=call['name'];args=call.get('arguments',{})
        if isinstance(args,str): args=json.loads(args)
        value=decoded(m['content'])
        fields=deepcopy(value) if isinstance(value,dict) else {'value':deepcopy(value)}
        entity=None
        if name=='book_flight' and fields.get('booking_status') is True and fields.get('booking_id') is not None:
            identity=str(fields['booking_id']);entity=f'TravelAPI:booking:{identity}'
            fields.update({k:v for k,v in args.items() if k not in ('access_token',)})
            fields['status']='booked'
        elif name=='cancel_booking' and fields.get('cancel_status') is True:
            identity=str(args.get('booking_id'));entity=f'TravelAPI:booking:{identity}'
            fields['status']='cancelled'
        elif name=='retrieve_invoice' and isinstance(value,dict) and not value.get('error'):
            identity=str(args.get('booking_id'));entity=f'TravelAPI:booking:{identity}'
            fields={'invoice':fields}
        elif name=='set_budget_limit' and not fields.get('error'):
            entity='TravelAPI:budget:current'
        elif name=='authenticate_travel':
            entity='TravelAPI:session:current'
        if entity:
            record=entities.setdefault(entity,{'domain':'TravelAPI','entity_type':entity.split(':')[1], 'local_id':entity.split(':',2)[2],'fields':{}})
            record['fields'].update(fields)
        else:
            # These are explicitly observations, not invented business facts.
            # Preserve arguments for interpretation and the complete retained
            # receipt including failures, readonly witnesses and unknown tools.
            edge = next((e for e in version['graph']['tool_call_edges'].values()
                         if e.get('return_message') and version['graph']['source_messages'].get(e['return_message'], [None,None,None])[-1] == cid), None)
            # Modeled successful returns already present in the current entity
            # fields need no second copy in observations. Keep every other receipt.
            known = [v for record in entities.values() for v in leaves(record.get('fields',{}))]
            redundant = edge is not None and edge.get('coverage')=='modeled' and edge.get('status')=='success' and isinstance(value,dict) and all(not isinstance(v,(dict,list)) for v in value.values()) and all(any(typed_equal(v,k) for k in known) for v in value.values())
            if not redundant:
                observations.append({'call_id':cid,'tool':name,'arguments':deepcopy(args),'result':deepcopy(value)})
    # Retain already-derived current observations as well. No implied completion.
    domain={'entities':entities,'observations':observations,
            'derived_observations':deepcopy(state['domain_state'].get('observations',[]))}
    if not domain['derived_observations']: domain.pop('derived_observations')
    initial={'task_completion':'unknown','domain_state':domain}
    if any(e.get('domain')=='GorillaFileSystem' for e in version['graph']['tool_call_edges'].values()):
        initial.update(cwd=state['cwd'],objects=state['objects'])
    graph={k:deepcopy(version['graph'][k]) for k in ('format','method','semantic_schema_version')}
    graph.update(state_nodes={'s0':initial},current_state='s0',tool_call_edges={})
    if 'cwd' in initial: graph['locations']=deepcopy(version['graph']['locations'])
    graph['checkpoint']=True
    # Same JSON state graph envelope and renderer; no new system/control prompt.
    prefix='\n'.join(version['memory_text'].split('\n')[:2])
    result.update(graph=graph,graph_sha256=digest(graph),memory_text=prefix+'\n'+compact(graph),state_checkpoint=True)
    result['memory_tokens']=count(result['memory_text'])
    return result


def enumerate_operations(version,count,options):
    if version.get('state_checkpoint'):
        return [({'operation':STOP,'source_graph_sha256':version['graph_sha256']},version)]
    pairs=source_operations(version,count,options)
    after=checkpoint(version,count)
    if after['memory_tokens']<version['memory_tokens']:
        pairs.append(({'operation':CHECKPOINT,'source_graph_sha256':version['graph_sha256']},after))
    return sorted(pairs,key=lambda p:canonical(p[0]))


def validate_checkpoint(before,after,count):
    expected=checkpoint(before,count)
    if expected['graph']!=after['graph'] or expected['memory_text']!=after['memory_text']:
        raise ValueError('Checkpoint is not the deterministic observed-state operation')
    graph=after['graph']
    if graph['current_state'] not in graph['state_nodes'] or graph['tool_call_edges']:
        raise ValueError('Checkpoint must be one materialized initial state')
    if after['seen_user_requests']!=before['seen_user_requests']:
        raise ValueError('Protected user requests changed')
    return True


def apply_operation(version, action, count):
    if action.get('source_graph_sha256') != version['graph_sha256']:
        raise ValueError('Stale state operation')
    if action['operation'] == CHECKPOINT:
        if version.get('state_checkpoint'): raise ValueError('Already checkpointed')
        return checkpoint(version,count)
    if version.get('state_checkpoint') and action['operation'] != STOP:
        raise ValueError('Checkpoint terminates editing; only STOP remains')
    from cs769.models.graph_memory.operation_space import apply
    return apply(version,action,count)
