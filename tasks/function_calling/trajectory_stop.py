"""Preserve actual BFCL state at a protocol-imposed continuation stop."""
from copy import deepcopy


def partial_inference(error):
    from bfcl_eval.model_handler.base_handler import STATELESS_CLASSES, OMIT_STATE_INFO_CLASSES
    frame=None
    tb=error.__traceback__
    while tb:
        if tb.tb_frame.f_code.co_name=='inference_multi_turn_FC':frame=tb.tb_frame
        tb=tb.tb_next
    if frame is None:raise RuntimeError('Cannot capture stopped BFCL inference') from error
    return partial_locals(frame.f_locals,set(STATELESS_CLASSES)|set(OMIT_STATE_INFO_CLASSES),type(error).__name__)


def partial_locals(data,excluded,reason):
    """Use live simulator instances; never replay unexecuted proposed calls."""
    results=deepcopy(data['all_model_response'])
    logs=deepcopy(data['all_inference_log'])
    results.append(deepcopy(data['current_turn_response']))
    log=deepcopy(data['current_turn_inference_log'])
    log['protocol_termination']=[{'role':'handler_log','content':reason+': continuation stopped; pending tool batch was not executed.'}]
    logs.append(log)
    state=[]
    for name,instance in data['involved_instances'].items():
        if name not in excluded:
            state.append({'role':'state_info','class_name':name,'content':deepcopy({k:v for k,v in vars(instance).items() if not k.startswith('_')})})
    if state:logs.append(state)
    termination={'reason':reason,'stopped_turn':len(results),'pending_tool_batch_executed':False,
                 'future_turns_executed':False,'state_source':'live simulator at stop; no evaluation replay'}
    return results,{'input_token_count':deepcopy(data['total_input_token_count']),
                    'output_token_count':deepcopy(data['total_output_token_count']),
                    'latency':deepcopy(data['total_latency']),'inference_log':logs,'protocol_termination':termination}


def stopped_score(result):
    return {'passed':False,'protocol_terminated':True,'termination':result['metadata']['protocol_termination'],
            'note':'Stopped before task completion. Official checker not replayed on unexecuted proposed calls.'}
