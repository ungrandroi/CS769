"""Native State/Event/G9 -> explicit lossy-editing view, never back to a codec.

The normalized view is a NEW representation baseline. Evaluate it unedited before
attributing any online change to editing. Source archives are intentionally absent.
"""
from copy import deepcopy
from core.graph_operations import SCHEMA, validate


def adapt(graph, method):
    if method not in ('state','event','evidence'):
        raise ValueError('Only state, event and evidence are supported; no Dedup')
    g=deepcopy(graph)
    out={'schema':SCHEMA,'method':method,'nodes':{},'edges':{},'roots':[],
         'context':{'semantics':'Lossy editing view; compression links do not assert causal or evidential support.'}}
    def node(identity, kind, data):
        if identity in out['nodes']:raise ValueError('Node ID collision: '+identity)
        out['nodes'][identity]={'kind':kind,'data':deepcopy(data)}
    def edge(source, target, relation, data=None, required=False):
        identity='edge:'+str(len(out['edges']))
        out['edges'][identity]={'source':source,'target':target,'relation':relation,
                               'required':required,'data':deepcopy(data or {})}
    if method in ('state','event'):
        expected = ('state_nodes_tool_edges', 'mixed_domain_state_nodes_tool_edges') if method == 'state' else ('object_fact_event_graph',)
        if g.get('representation') not in expected:
            raise ValueError('Expected native builder graph, not a compact/encoded payload')
        if g.get('pending_calls'):
            raise ValueError('Finish pending tool exchanges before editing')
        for n in g['nodes']:
            data={k:v for k,v in n.items() if k not in ('id','category')}
            if method=='event':
                # These graph references are represented explicitly by edges below.
                data.pop('subject',None)
                data.pop('retired_by',None)
                data.pop('confirmations',None)
            node(n['id'],n.get('category','state'),data)
        for e in g['edges']:
            relation=e.get('relation','tool_transition')
            attrs={k:v for k,v in e.items() if k not in ('id','from','to','relation')}
            # A fact cannot survive removal of its subject/location or its
            # evidential support. Supports are reversed as explicit dependencies.
            if method=='event' and relation in ('supports','confirms'):
                edge(e['to'],e['from'],'supported_by',attrs,required=True)
            else:
                edge(e['from'],e['to'],relation,attrs,required=method=='event' and relation in
                     ('describes','located_in','current_directory','parent_directory','derived_from'))
        if method=='event':
            for n in g['nodes']:
                for c in n.get('confirmations',[]):
                    edge(n['id'],c['event'],'supported_by',
                         {k:v for k,v in c.items() if k!='event'},required=True)
                if n.get('retired_by'):
                    edge(n['id'],n['retired_by'],'retired_by',required=True)
            out['roots']=list(g.get('active_fact_ids',[]))
        else:
            out['roots']=[g['current_node']]
            out['context']['location_symbols']=g.get('locations',[])
        for request in g.get('requests',[]):
            identity='request:'+request['id']
            node(identity,'user_request',{'content':request.get('content')})
            if method=='state' and request.get('after_node'):
                edge(identity,request['after_node'],'recorded_after')
        if g.get('requests'):out['roots'].append('request:'+g['requests'][-1]['id'])
        for index,message in enumerate(g.get('source_messages',[])):
            if message.get('role')=='assistant' and message.get('content'):
                node('statement:m'+str(index),'assistant_statement',
                     {'content':message['content'],'verified_state':False})
    else:
        # Accept the evaluated G9 graph or the wrapper returned by build_g9_memory.
        g=g.get('graph',g)
        from core.graph_memory_records import audit_record_graph,strip_record_graph
        from core.graph_memory_payload import restore_observed_graph
        from core.graph_memory_observed import strip_observed_graph
        audit=audit_record_graph(g)
        if not audit['ok']:raise ValueError('Invalid G9 input: '+str(audit['errors']))
        restored=strip_observed_graph(restore_observed_graph(strip_record_graph(g)))
        view=restored['evidence_view']
        for n in view['nodes']:
            node(n['id'],n['category'],{k:v for k,v in n.items() if k not in ('id','category','episode','result_of')})
        for e in view['edges']:
            edge(e['from'],e['to'],e['relation'],{k:v for k,v in e.items() if k not in ('id','from','to','relation')},
                 required=e['relation'] in ('result_of','in_turn'))
        for n in g['record_layer']['nodes']:
            # Payload locators are archived coordinates, not live graph IDs.
            data={k:v for k,v in n.items() if k not in ('id','category','event_id','call','record','source','payload_node','member')}
            if n.get('source'):
                data['source_locator']={k:v for k,v in n['source'].items() if k!='event_id'}
            node(n['id'],n['category'],data)
            for field in ('event_id','call','record'):
                if field in n:edge(n['id'],n[field],field,required=True)
            if n.get('source',{}).get('event_id'):
                edge(n['id'],n['source']['event_id'],'source_event',required=True)
        for e in g['record_layer']['edges']:
            edge(e['from'],e['to'],e['relation'])
        goals=[n['id'] for n in view['nodes'] if n['category']=='user_request']
        out['roots']=goals[-1:]
    validate(out)
    return out
