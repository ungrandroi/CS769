"""Model-facing node types inferred from the Event Graph builder's ID conventions."""
import json
import re

from core.graph_operations import validate


def id_kind(node_id):
    match = re.fullmatch(r'([aflo])[0-9]+', node_id)
    if match:
        return {'a': 'event', 'f': 'fact', 'l': 'object', 'o': 'object'}[match[1]]
    if re.fullmatch(r'request:m[0-9]+', node_id):
        return 'user_request'
    if node_id == 'session' or re.fullmatch(r'[A-Za-z]+API:[a-z_]+:.+', node_id):
        return 'object'
    return None


FORMAT = 'event-fields-v2'


def defaults(node_id, kind, data):
    """Only conventional values that can be reconstructed from the visible node."""
    if kind == 'event':
        fields = {'operation_kind': None, 'error': None}
        if re.fullmatch(r'a[0-9]+', node_id):
            fields['step'] = int(node_id[1:])
        if 'status_basis' in data:
            fields['outcome_basis'] = data['status_basis']
        if 'output' in data:
            fields['output_raw'] = json.dumps(data['output'])
        return fields
    if kind == 'fact':
        fields = dict(key=None, retired_at=None, retired_reason=None)
        if isinstance(data.get('predicate'), str):
            fields['fact_scope'] = 'observation' if data['predicate'].startswith('observation.') else 'state'
        return fields
    if kind == 'object':
        return {'domain_id': node_id}
    return {}


def identical(a, b):
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)


def restore_event_view(view):
    graph = dict(view)
    version = graph.pop('view_format', None)
    if version not in (None, FORMAT):
        raise ValueError(f'Unknown Event Graph view format: {version}')
    nodes = {}
    for node_id, node in view['nodes'].items():
        kind = node.get('kind', id_kind(node_id))
        data = node['data']
        if version == FORMAT and not node.get('literal'):
            data = {**defaults(node_id, kind, data), **data}
        nodes[node_id] = {'kind': kind, 'data': data}
    graph['nodes'] = nodes
    validate(graph)
    return graph


def event_view(graph):
    if graph['method'] != 'event':
        raise ValueError('Expected an Event Graph')
    nodes = {}
    for node_id, node in graph['nodes'].items():
        kind, data = node['kind'], node['data']
        inferred = defaults(node_id, kind, data)
        packed = {}
        if not inferred.keys() <= data.keys():
            packed['literal'] = True  # Sparse source: preserve missing versus null.
            packed['data'] = data
        else:
            packed['data'] = {k:v for k,v in data.items() if k not in inferred or not identical(v, inferred[k])}
        if id_kind(node_id) != kind:
            packed['kind'] = kind
        nodes[node_id] = packed
    view = {**graph, 'view_format': FORMAT, 'nodes': nodes}
    if not identical(restore_event_view(view), graph):
        raise ValueError('Cannot reconstruct Event Graph from its model-facing view')
    return view


def event_payload(graph, users):
    view = event_view(graph)
    # Request IDs encode source-message positions, independent of JSON map order.
    requests = [(i, n['data']['content']) for i,n in graph['nodes'].items() if n['kind']=='user_request']
    if requests and all(re.fullmatch(r'request:m[0-9]+', i) for i,_ in requests):
        requests.sort(key=lambda pair: int(pair[0].split(':m')[1]))
        if identical([content for _,content in requests], users):
            return {'current_request_id': requests[-1][0], 'graph': view}
    return {'user_requests': users, 'current_request_index': len(users)-1, 'graph': view}
