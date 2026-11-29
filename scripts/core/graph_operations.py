"""Deterministic lossy edits on an explicit, model-facing property graph.

This is an editing substrate, not a learned selector or task-preservation proof.
No archive, undo log or original history is included by render().
"""
from copy import deepcopy
import hashlib
import json

SCHEMA = 'lossy-working-graph-v1'


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(dumps(value).encode()).hexdigest()


def validate(graph):
    if graph.get('schema') != SCHEMA or graph.get('method') not in ('state', 'event', 'evidence'):
        raise ValueError('Unknown editing graph schema/method')
    nodes, edges = graph['nodes'], graph['edges']
    if not isinstance(nodes, dict) or not isinstance(edges, dict):
        raise ValueError('Nodes and edges must be ID maps')
    for key, node in nodes.items():
        if not isinstance(key, str) or not key or set(node) != {'kind', 'data'}:
            raise ValueError('Invalid node')
        if not isinstance(node['kind'], str) or not isinstance(node['data'], dict):
            raise ValueError('Invalid node kind/data')
    for key, edge in edges.items():
        if not isinstance(key, str) or not key or set(edge) != {'source', 'target', 'relation', 'required', 'data'}:
            raise ValueError('Invalid edge')
        if edge['source'] not in nodes or edge['target'] not in nodes:
            raise ValueError('Dangling edge: ' + key)
        if not isinstance(edge['relation'], str) or not edge['relation'] or type(edge['required']) is not bool or not isinstance(edge['data'], dict):
            raise ValueError('Invalid edge properties')
    if any(n not in nodes for n in graph['roots']):
        raise ValueError('Dangling root')
    dumps(graph)
    return True


def render(graph):
    validate(graph)
    return dumps(graph)


class GraphEditor:
    """Atomic operations; rejected edits leave graph and audit log untouched.

    Required edges point from a dependent node to its prerequisite. Deletion
    cascades over these edges only, never inventing bypass edges. Merge/rewire
    downgrade affected relations to explicit compression links.
    """
    def __init__(self, graph):
        validate(graph)
        self.graph = deepcopy(graph)
        self.history = []

    def _commit(self, graph, operation, reason, parameters):
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError('An edit reason is required')
        validate(graph)
        before = deepcopy(self.graph)
        record = dict(operation=operation, reason=reason, parameters=deepcopy(parameters),
                      before_sha256=digest(before), after_sha256=digest(graph),
                      before_characters=len(render(before)), after_characters=len(render(graph)))
        self.history.append({'audit': record, 'before': before})
        self.graph = graph
        return deepcopy(record)

    def delete_nodes(self, ids, *, reason, cascade=False):
        ids = list(ids)
        if not ids or len(ids) != len(set(ids)) or not set(ids) <= self.graph['nodes'].keys():
            raise ValueError('Expected distinct existing node IDs')
        g = deepcopy(self.graph)
        removed = set(ids)
        while True:
            dependents = {e['source'] for e in g['edges'].values()
                          if e['required'] and e['target'] in removed and e['source'] not in removed}
            if not dependents:
                break
            if not cascade:
                raise ValueError('Required dependents exist; explicitly enable cascade')
            removed |= dependents
        g['nodes'] = {k:v for k,v in g['nodes'].items() if k not in removed}
        g['edges'] = {k:e for k,e in g['edges'].items() if e['source'] not in removed and e['target'] not in removed}
        g['roots'] = [n for n in g['roots'] if n not in removed]
        return self._commit(g, 'delete_nodes', reason, {'requested':ids, 'removed':sorted(removed), 'cascade':cascade})

    def delete_edges(self, ids, *, reason):
        ids = list(ids)
        if not ids or len(ids) != len(set(ids)) or not set(ids) <= self.graph['edges'].keys():
            raise ValueError('Expected distinct existing edge IDs')
        if any(self.graph['edges'][i]['required'] for i in ids):
            raise ValueError('Cannot remove a required relation while retaining its dependent node')
        g = deepcopy(self.graph)
        for i in ids: del g['edges'][i]
        return self._commit(g, 'delete_edges', reason, {'ids':ids})

    def merge_nodes(self, ids, new_id, *, reason, keep_fields=()):
        """Intersection-only aggregate: retain selected equal top-level fields.

        No LLM summary and no concatenation of all original payloads. Node kind
        becomes aggregate; divergent values and validity/status fields are dropped.
        Redirected edges become compression_link, not inherited semantic claims.
        Required dependents outside the group make merging invalid: callers must
        first remove those dependents or include them explicitly in the group.
        """
        ids = list(ids)
        if len(ids)<2 or len(ids)!=len(set(ids)) or not set(ids)<=self.graph['nodes'].keys():
            raise ValueError('Merge requires at least two distinct existing nodes')
        if not isinstance(new_id,str) or not new_id or new_id in self.graph['nodes']:
            raise ValueError('Aggregate ID must be fresh')
        if len({self.graph['nodes'][i]['kind'] for i in ids}) != 1:
            raise ValueError('First version merges only nodes of the same kind')
        members=set(ids)
        if any(e['required'] and e['target'] in members and e['source'] not in members for e in self.graph['edges'].values()):
            raise ValueError('Required external dependents would reference a semantic aggregate')
        forbidden={'status','success','current','active','retired_at','verified_state','task_completion'}
        if set(keep_fields)&forbidden:
            raise ValueError('Cannot carry validity/success claims onto an aggregate')
        data={}
        for key in keep_fields:
            values=[self.graph['nodes'][i]['data'].get(key) for i in ids]
            if any(key not in self.graph['nodes'][i]['data'] for i in ids) or any(dumps(v)!=dumps(values[0]) for v in values):
                raise ValueError('Retained aggregate fields must be present and type-exact equal')
            data[key]=deepcopy(values[0])
        g=deepcopy(self.graph)
        g['nodes']={k:v for k,v in g['nodes'].items() if k not in members}
        g['nodes'][new_id]={'kind':'aggregate','data':{'count':len(ids),'shared':data}}
        edges={}
        for key,e in g['edges'].items():
            if e['source'] in members and e['target'] in members:continue
            if e['source'] in members or e['target'] in members:
                e={'source':new_id if e['source'] in members else e['source'],
                   'target':new_id if e['target'] in members else e['target'],
                   'relation':'compression_link','required':False,'data':{}}
            edges[key]=e
        g['edges']=edges
        g['roots']=list(dict.fromkeys(new_id if n in members else n for n in g['roots']))
        return self._commit(g,'merge_nodes',reason,{'ids':ids,'new_id':new_id,'keep_fields':list(keep_fields)})

    def rewire_edge(self, edge_id, *, source, target, reason, relation='compression_link'):
        if edge_id not in self.graph['edges'] or source not in self.graph['nodes'] or target not in self.graph['nodes']:
            raise ValueError('Unknown edge or endpoint')
        if self.graph['edges'][edge_id]['required']:
            raise ValueError('Cannot redirect a required semantic dependency')
        if relation not in ('compression_link','compressed_sequence'):
            raise ValueError('Rewiring may not assert support, causality, equality or current state')
        g=deepcopy(self.graph)
        g['edges'][edge_id]={'source':source,'target':target,'relation':relation,'required':False,'data':{}}
        return self._commit(g,'rewire_edge',reason,{'edge_id':edge_id,'source':source,'target':target,'relation':relation})

    def undo(self):
        if not self.history:raise ValueError('No edit to undo')
        entry=self.history.pop();self.graph=entry['before']
        return deepcopy(entry['audit'])

    def audit(self):
        return deepcopy([entry['audit'] for entry in self.history])

    def measure(self, count_tokens):
        text=render(self.graph)
        return {'nodes':len(self.graph['nodes']),'edges':len(self.graph['edges']),
                'characters':len(text),'tokens':count_tokens(text)}
