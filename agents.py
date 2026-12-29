from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from language import guard, extract
from retrieval import respond

MENU = 'Press 1 to confirm tomorrow’s visit, 2 to cancel, 3 to reschedule.'
ASK = 'Tell me the appliance problem, address landmark and preferred time slot in Hindi or English.'
class State(TypedDict,total=False):
    customer:int
    event_id:str
    key:str | None
    reply:str
    transcript:list
    kind:str
    details:dict
    source:str | None
    retrieval:dict
    outcome:str
    reason:str
    handoff:bool
    duplicate:bool
    queue:str

def build(db):
    def calling(s):
        if db.q('SELECT do_not_call FROM customers WHERE id=%s',(s['customer'],)).fetchone()['do_not_call']:
            return dict(kind='blocked',outcome='blocked',reason='Opt-out enforced before dialing.',transcript=[],handoff=False)
        key = s['key']
        kind = guard(key or '') or {'1':'confirm','2':'cancel','3':'move',None:'no_answer','':'no_answer'}.get(key,'invalid')
        msg = {'confirm':'Confirmation received. '+ASK,'move':'Let’s check availability. '+ASK,
               'cancel':'Your visit is cancelled.','invalid':'Invalid choice. Please press 1, 2 or 3.',
               'no_answer':'[No connection. Retry pending.]','stop':'We will stop calling you.'}
        return dict(kind=kind,transcript=[MENU,key,msg.get(kind,'Let me check that.')])

    def detail(s):
        text = s['reply'] if s['kind'] in ('confirm','move') else s['key']
        log = s['transcript']+[text]
        try:
            data = extract(text)
        except Exception:
            return dict(kind=guard(text) or 'error',transcript=log,details={})
        return dict(kind=data['intent'],details=data,transcript=log)

    def faq(s):
        evidence=respond(s['reply'] or s['key'])
        source=(evidence['source'] or '').partition('#')[2] or None
        message=evidence['answer']
        if source:
            message+=' ['+evidence['source']+']'
        return dict(retrieval=evidence,source=source,kind='answered' if source else 'unknown',
                    transcript=s['transcript']+[message]+([ASK] if source else []))

    def decision(s):
        result = db.decide(s)
        outcome = result['outcome']
        msg = {'confirmed':f"Visit booked for {s.get('details',{}).get('slot')} IST.",
               'full':'That window is full. A coordinator will help find another time.',
               'urgent':'I am escalating this immediately to our urgent support team.',
               'absent':'We will pause this visit and arrange a new date.',
               'unclear':'A coordinator will clarify the details before dispatch.',
               'error':'I could not process that. A colleague will review it.',
               'stop':'Your number is on our do-not-call list.'}
        return {**result,'handoff':False,'transcript':s['transcript']+([msg[outcome]] if outcome in msg else [])}

    def human(s):
        return dict(handoff=True,queue={'urgent':'urgent','stop':'no-contact review'}.get(s['outcome'],'coordinator'))

    def save(s):
        db.logs.update_one({'_id':s['event_id']},{'$setOnInsert':{**s,'day':str(db.day)}},upsert=True)
        return {}

    graph = StateGraph(State)
    for name,fn in [('calling',calling),('detail',detail),('faq',faq),('decision',decision),
                    ('human',human),('save',save)]:
        graph.add_node(name,fn)
    graph.add_edge(START,'calling')
    graph.add_conditional_edges('calling',lambda s: END if s['kind']=='blocked' else
           'detail' if s['kind'] in ('confirm','move','question') else 'decision',[END,'detail','decision'])
    graph.add_conditional_edges('detail',lambda s:'faq' if s['kind']=='question' else 'decision',['faq','decision'])
    graph.add_edge('faq','decision')
    graph.add_conditional_edges('decision',lambda s:'human' if s['outcome'] in
              ('urgent','unknown','absent','stop','unclear','full','error') else 'save',['human','save'])
    graph.add_edge('human','save')
    graph.add_edge('save',END)
    return graph.compile()
