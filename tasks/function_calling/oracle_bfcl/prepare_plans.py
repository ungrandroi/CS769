"""Offline oracle plan authoring. Reference ASTs are templates, never runtime return values."""
from pathlib import Path
import ast,json,re
from copy import deepcopy
PROJECT=Path(__file__).resolve().parents[3]
ROOT=PROJECT/'experiment/function_calling/graph_memory/report/oracle_full_cohort'
def obs(tool,key=None,current=False,**where):return {'$observed':{'tool':tool,'path':[] if key is None else [key],'current':current,'where':where}}
def rnd(v,n=2):return {'$round':[v,n]}
def sub(a,b):return {'$subtract':[a,b]}
def act(tool,**args):return {'tool':tool,'args':args}
def parse(s,defs):
 tree=ast.parse(s,mode='eval').body
 assert isinstance(tree,ast.Call) and isinstance(tree.func,ast.Name)
 name=tree.func.id;keys=list(defs[name]['parameters']['properties'])
 args={keys[i]:ast.literal_eval(v) for i,v in enumerate(tree.args)}
 args.update({kw.arg:ast.literal_eval(kw.value) for kw in tree.keywords})
 return act(name,**args)
def make(c):
 n=c['number'];folder=ROOT/'inputs'/c['slug'];e=json.loads((folder/'entry.json').read_text());g=json.loads((folder/'reference.json').read_text());defs={x['name']:x for x in e['function']};turns=[[parse(s,defs) for s in turn] for turn in g];seen=[];zipcalls=[];airportcalls=[]
 for t,nodes in enumerate(turns):
  user=' '.join(x['content'] for x in e['question'][t]);prior=' '.join(x['content'] for msgs in e['question'][:t+1] for x in msgs)
  for node in nodes:
   name=node['tool'];a=node['args'];previous=[x for turn in turns[:t] for x in turn]+nodes[:nodes.index(node)]
   if name=='get_zipcode_based_on_city':zipcalls.append(a['city'])
   if name=='estimate_distance' and len(zipcalls)>=2:
    a['cityA']=obs('get_zipcode_based_on_city','zipcode',city=zipcalls[-2]);a['cityB']=obs('get_zipcode_based_on_city','zipcode',city=zipcalls[-1])
   if name=='estimate_drive_feasibility_by_mileage' and any(x['tool']=='estimate_distance' for x in previous):a['distance']=obs('estimate_distance','distance')
   if 'tweet_id' in a and str(a['tweet_id']) not in user and any(x['tool']=='post_tweet' for x in previous):a['tweet_id']=obs('post_tweet','id')
   if 'order_id' in a and any(x['tool']=='place_order' for x in previous):a['order_id']=obs('place_order','order_id')
   if 'ticket_id' in a and str(a['ticket_id']) not in user and any(x['tool']=='create_ticket' for x in previous):a['ticket_id']=obs('create_ticket','id')
   if 'booking_id' in a and any(x['tool']=='book_flight' for x in previous):a['booking_id']=obs('book_flight','booking_id')
   if 'insurance_id' in a and any(x['tool']=='purchase_insurance' for x in previous):a['insurance_id']=obs('purchase_insurance','insurance_id')
   if 'access_token' in a and any(x['tool']=='authenticate_travel' for x in previous):a['access_token']=obs('authenticate_travel','access_token')
   if 'card_id' in a and any(x['tool']=='register_credit_card' for x in previous):a['card_id']=obs('register_credit_card','card_id')
   if name=='place_order' and any(x['tool']=='get_stock_info' and x['args'].get('symbol')==a['symbol'] for x in previous) and str(a['price']) not in user:a['price']=obs('get_stock_info','price',symbol=a['symbol'])
   if name=='logarithm' and any(x['tool']=='estimate_distance' for x in previous):a['value']=obs('estimate_distance','distance')
   if name=='compute_exchange_rate' and a['base_currency']=='USD' and any(x['tool']=='get_flight_cost' for x in previous) and str(a['value']) not in user:
    a['value']=obs('get_flight_cost','travel_cost_list');a['value']['$observed']['path'].append(0)
   if name=='set_budget_limit' and any(x['tool']=='compute_exchange_rate' for x in previous) and str(a['budget_limit']) not in user:a['budget_limit']=rnd(obs('compute_exchange_rate','exchanged_value'))
   if name=='get_nearest_airport_by_city':airportcalls.append(a['location'])
  # Introduce necessary observation barriers instead of copying derived fuel values.
  if n in [56,58,59,67,71,73,82,88,92,93,97] and any(x['tool']=='fillFuelTank' for x in nodes):
   i=next(i for i,x in enumerate(nodes) if x['tool']=='fillFuelTank');nodes.insert(i,act('displayCarStatus',option='fuel'));nodes[i+1]['args']['fuelAmount']=sub(50,obs('displayCarStatus','fuelLevel',current=True,option='fuel'))
  if n in [63,69,74,81,83] and any(x['tool']=='fillFuelTank' for x in nodes):
   for node in nodes:
    if node['tool']=='fillFuelTank':node['args']['fuelAmount']=rnd(obs('liter_to_gallon','gallon'))
  if n==61 and t==1:
   nodes.insert(0,act('displayCarStatus',option='fuel'));nodes[-1]['args']['fuelAmount']={'$ceil':sub({'$divide':[obs('estimate_distance','distance'),20]},obs('displayCarStatus','fuelLevel',current=True,option='fuel'))}
  if n==81 and t==3:nodes[0]['args']['numbers']=[obs('check_tire_pressure',k) for k in ['frontLeftTirePressure','frontRightTirePressure','rearLeftTirePressure','rearRightTirePressure']]
  if n==54 and t==1:
   nodes[-1]['args']['content']={'$tire_health':True}
  # Avoid retaining known constant prices in user-facing text when the user asks to quote actual results.
  if n==147 and t==0:
   nodes[-1]['args']['content']={'$format':{'text':'Omega Industries is skyrocketing at ${price} per share! The tech industry evolution is electrifying, and we are just getting started.','values':{'price':obs('get_stock_info','price',symbol='OMEG')}}}
  # Runtime IDs from existing history require readback when not supplied by user.
  for node in list(nodes):
   if node['tool'] in ('get_order_details','cancel_order') and isinstance(node['args'].get('order_id'),int) and str(node['args']['order_id']) not in prior:
    nodes.insert(nodes.index(node),act('get_order_history'));node['args']['order_id']=obs('get_order_history','history');node['args']['order_id']['$observed']['path'].append(-1)
   if node['tool'] in ('get_ticket','resolve_ticket','close_ticket') and isinstance(node['args'].get('ticket_id'),int) and str(node['args']['ticket_id']) not in prior:
    nodes.insert(nodes.index(node),act('get_user_tickets'));node['args']['ticket_id']=obs('get_user_tickets');node['args']['ticket_id']['$observed']['path'] += [-1,'id']
  # Gold may add an unsupported insurance_id field. Respect the actual tool schema.
  for node in nodes:
   allowed=defs[node['tool']]['parameters']['properties'];node['args']={k:v for k,v in node['args'].items() if k in allowed}
 # Review-dependent bindings and omissions in the reference action lists.
 company_names=['Omega Industries','Quasar Ltd.','Zeta Corp','Synex Solutions','Nvidia']
 known_symbols={'Omega Industries':'OMEG','Quasar Ltd.':'QUAS','Zeta Corp':'ZETA','Synex Solutions':'SYNX','Nvidia':'NVDA'}
 queried_companies={};known_airports={};all_before=[]
 airport_cities={'SFO':'San Francisco','LAX':'Los Angeles','JFK':'New York','ORD':'Chicago','RMS':'Rivermist','SBK':'Stonebrook','CRH':'Crescent Hollow','BOS':'Boston','CIA':'Rome','GFD':'Greenfield','PHV':'Pinehaven'}
 for t,nodes in enumerate(turns):
  user=' '.join(x['content'] for x in e['question'][t]);prior=' '.join(x['content'] for msgs in e['question'][:t+1] for x in msgs)
  for node in list(nodes):
   name=node['tool'];a=node['args']
   for key in ['symbol','stock']:
    symbol=a.get(key)
    if not isinstance(symbol,str) or symbol in prior:continue
    company=next((co for co in company_names if co in prior and known_symbols[co]==symbol),None)
    if company and 'get_symbol_by_name' in defs:
     if company not in queried_companies:nodes.insert(nodes.index(node),act('get_symbol_by_name',name=company));queried_companies[company]=True
     a[key]=obs('get_symbol_by_name','symbol',name=company)
     if 'price' in a and isinstance(a['price'],dict) and '$observed' in a['price']:a['price']['$observed']['where']['symbol']=deepcopy(a[key])
   if name in ['send_message','delete_message'] and isinstance(a.get('receiver_id'),str) and a['receiver_id'] not in prior:
    person={91:'Michael',97:'Michael',103:'Jane',111:'Jane',137:'John',138:'Sarah',141:'Michael'}.get(n)
    if person:
     nodes.insert(nodes.index(node),act('get_user_id',user=person));a['receiver_id']=obs('get_user_id','user_id',user=person)
   if name=='get_nearest_airport_by_city':
    code=next((k for k,v in airport_cities.items() if v==a['location']),None)
    if code:known_airports[code]=a['location']
   for key in ['travel_from','travel_to']:
    code=a.get(key)
    if not isinstance(code,str):continue
    if n in [159,188,194] and t==0 and name=='get_flight_cost':
     a[key]=obs('list_all_airports');a[key]['$observed']['path'].append(0 if key=='travel_from' else -1 if n==194 else 1);continue
    if code in known_airports:a[key]=obs('get_nearest_airport_by_city','nearest_airport',location=known_airports[code])
    elif code not in prior and code in airport_cities:
     city=airport_cities[code]
     if city in prior:
      nodes.insert(nodes.index(node),act('get_nearest_airport_by_city',location=city));known_airports[code]=city;a[key]=obs('get_nearest_airport_by_city','nearest_airport',location=city)
   all_before.append(node)
  if n==113 and t==0:nodes.append(act('get_watchlist'))
  if (n==113 and t==1) or (n==137 and t==2):
   infos=[x for x in nodes if x['tool']=='get_stock_info']
   for j,node in enumerate(infos):
    node['args']['symbol']=obs('get_watchlist');node['args']['symbol']['$observed']['path'].append(j)
  if n==149 and t==0:nodes.insert(0,act('get_symbol_by_name',name='Zeta Corp'));nodes.insert(1,act('get_stock_info',symbol=obs('get_symbol_by_name','symbol',name='Zeta Corp')))
  if n==172 and t==1:
   next(x for x in nodes if x['tool']=='register_credit_card')['args']['expiration_date']='08/2026'
  if n==173 and t==1:
   next(x for x in nodes if x['tool']=='set_budget_limit')['args']['budget_limit']=10000.0
  if n==174 and t==1:
   nodes.insert(0,act('compute_exchange_rate',base_currency='EUR',target_currency='USD',value=150.0))
   next(x for x in nodes if x['tool']=='purchase_insurance')['args']['insurance_cost']=rnd(obs('compute_exchange_rate','exchanged_value',current=True))
  if n==180 and t==0:
   nodes.insert(0,act('compute_exchange_rate',base_currency='RMB',target_currency='USD',value=20000.0));nodes[-1]['args']['budget_limit']=rnd(obs('compute_exchange_rate','exchanged_value',current=True))
  if n==180 and t==3: nodes.append(act('retrieve_invoice',access_token='abc123xyz',booking_id=obs('book_flight','booking_id')))
  if n==180 and t==4: nodes.append(act('contact_customer_support',booking_id=obs('book_flight','booking_id'),message='Confusion with the invoice. Please investigate and escalate if needed.'))
  if n==193 and t==1:
   b=next(x for x in nodes if x['tool']=='book_flight');nodes.insert(0,act('get_flight_cost',**{k:deepcopy(v) for k,v in b['args'].items() if k in ['travel_from','travel_to','travel_class','travel_date']}))
 for nodes in turns:
  for node in nodes:
   x=node['args'].get('order_id')
   if isinstance(x,dict) and '$observed' in x and x['$observed']['tool']=='get_order_history':node['args']['order_id']={'$last_integer':obs('get_order_history','history')}
 # In long_context the fare list contains all routes in public implementation order.
 fare_source=PROJECT/'third_party/gorilla/berkeley-function-call-leaderboard/bfcl_eval/eval_checker/multi_turn_eval/func_source_code/travel_booking.py'
 tree=ast.parse(fare_source.read_text());cost_node=next(x for x in ast.walk(tree) if isinstance(x,ast.AnnAssign) and isinstance(x.target,ast.Name) and x.target.id=='base_costs');routes=list(ast.literal_eval(cost_node.value))
 last_fare=None
 for t,nodes in enumerate(turns):
  for node in nodes:
   if node['tool']=='get_flight_cost':last_fare=node
   if node['tool']=='compute_exchange_rate' and node['args']['base_currency']=='USD' and isinstance(node['args'].get('value'),dict) and last_fare:
    # Resolve airport identity from previously observed lookup, not a hidden fare.
    def code(v):
     if isinstance(v,str):return v
     city=v['$observed']['where']['location'];return next(k for k,c in airport_cities.items() if c==city)
    route=(code(last_fare['args']['travel_from']),code(last_fare['args']['travel_to']))
    node['args']['value']['$observed']['path']=['travel_cost_list',routes.index(route)]
   if n==162 and node['tool']=='set_budget_limit':node['args']['budget_limit']=rnd(obs('compute_exchange_rate','exchanged_value'))
 if n==180:turns[3]=[];turns[4]=[]
 plan={'number':n,'design':'observed_dependency_plan','authoring':'Answer-aware reference templates reviewed offline; derived arguments replaced with observed bindings, not a learned general constructor.','turns':turns}
 (folder/'plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2)+'\n')
 return plan
if __name__=='__main__':
 cases=json.loads((ROOT/'metadata/selection.json').read_text())
 for c in cases:make(c)
 print('Prepared',len(cases),'offline templates; no model calls.')
