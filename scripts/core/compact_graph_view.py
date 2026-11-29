"""Reversible, model-facing views of v0 graphs. Source graph IDs stay stable."""
from collections import defaultdict

from core.event_graph_view import event_view, restore_event_view, identical
from core.graph_operations import dumps, validate
from core.mixed_graph import domain_delta, apply_domain_delta


def pack_rows(records):
    groups = defaultdict(list)
    for identity, fields in records.items():
        groups[tuple(sorted(fields))].append((identity, fields))
    tables = []
    for keys, entries in groups.items():
        first = entries[0][1]
        common = {k:first[k] for k in keys if len(entries)>1 and
                  all(identical(row[k], first[k]) for _,row in entries[1:])}
        columns = [k for k in keys if k not in common]
        table = {'columns': columns, 'rows': {i:[row[k] for k in columns] for i,row in entries}}
        if common:
            table['common'] = common
        tables.append(table)
    return tables


def unpack_rows(tables):
    return {i: {**table.get('common', {}), **dict(zip(table['columns'], values, strict=True))}
            for table in tables for i, values in table['rows'].items()}


EVIDENCE_RULE = 'Each record belongs to its turn; consecutive ordinals are linked by precedes; results link to the call with matching call_id.'


def evidence_edges(nodes):
    edges, calls = {}, {}
    def link(src, dst, relation, required):
        edges['edge:'+str(len(edges))] = dict(source=src, target=dst, relation=relation, required=required, data={})
    episodes = {n['data']['turn']:i for i,n in nodes.items() if n['kind']=='episode'}
    records = sorted(((n['data']['ordinal'], i, n) for i,n in nodes.items() if n['kind']!='episode'))
    previous = None
    for _, i, node in records:
        data = node['data']
        if node['kind']=='tool_call':
            calls[data['call_id']] = i
        if node['kind']=='tool_result':
            link(i, calls[data['call_id']], 'result_of', True)
        link(i, episodes[data['turn']], 'in_turn', True)
        if previous is not None:
            link(previous, i, 'precedes', False)
        previous = i
    return edges


def pack_graph(graph):
    validate(graph)
    source = event_view(graph) if graph['method']=='event' else graph
    packed = {k:v for k,v in source.items() if k not in ('nodes','edges')}
    packed['encoding'] = 'graph-tables-v1'
    by_kind = defaultdict(dict)
    previous = None
    for i, node in source['nodes'].items():
        kind = node.get('kind', 'from_id')
        data = node['data']
        if node.get('literal') or 'changes_from' in data:
            return source
        if kind=='state':
            if previous is not None:
                old_id, old_data = previous
                delta = {'changes_from':old_id, 'changes':domain_delta(old_data,data)}
                if len(dumps(delta)) < len(dumps(data)):
                    by_kind[kind][i] = delta
            previous = i, data
        by_kind[kind].setdefault(i, data)
    packed['nodes_by_kind'] = {k:pack_rows(rows) for k,rows in by_kind.items()}
    implied = None
    if graph['method']=='evidence':
        try:
            implied = evidence_edges(source['nodes'])
        except (KeyError, TypeError):
            pass  # Keep explicit relations when the source has no matching record.
    if implied is not None and identical(implied,source['edges']):
        packed['edges_from_records'] = EVIDENCE_RULE
    else:
        relations = defaultdict(dict)
        for i, edge in source['edges'].items():
            relations[edge['relation']][i] = {k:v for k,v in edge.items() if k!='relation'}
        packed['edges_by_relation'] = {r:pack_rows(rows) for r,rows in relations.items()}
    if not identical(unpack_graph(packed),graph):
        raise ValueError('Graph table round trip failed')
    return packed if len(dumps(packed)) < len(dumps(source)) else source


def unpack_graph(view):
    if 'encoding' not in view:
        return restore_event_view(view) if view['method']=='event' else view
    nodes = {}
    for kind,tables in view['nodes_by_kind'].items():
        rows = unpack_rows(tables)
        def data_for(i):
            data = rows[i]
            if kind=='state' and 'changes_from' in data:
                data = rows[i] = apply_domain_delta(data_for(data['changes_from']),data['changes'])
            return data
        for i in rows:
            nodes[i] = {'data':data_for(i)}
            if kind!='from_id':
                nodes[i]['kind'] = kind
    if 'edges_from_records' in view:
        edges = evidence_edges(nodes)
    else:
        edges = {i:{'relation':rel, **row} for rel,tables in view['edges_by_relation'].items()
                 for i,row in unpack_rows(tables).items()}
    graph = {k:v for k,v in view.items() if k not in ('encoding','nodes_by_kind','edges_from_records','edges_by_relation')}
    graph.update(nodes=nodes, edges=edges)
    return restore_event_view(graph) if graph['method']=='event' else graph
