import json, os
from psycopg.errors import ReadOnlySqlTransaction
from uuid import uuid4
from pathlib import Path
from langsmith import traceable, tracing_context
from agents import build
from store import Store, ROOT

CASES = json.loads((ROOT/'cases.json').read_text(encoding='utf8'))
OUT = Path('results')

def event(i,key,reply):
    return dict(customer=i,key=key,reply=reply,event_id=str(uuid4()))

def dump(filename,data):
    OUT.mkdir(exist_ok=True,parents=True)
    (OUT/filename).write_text(json.dumps(data,ensure_ascii=False,indent=2,default=str),encoding='utf8')

def demo():
    db=Store()
    graph=build(db)
    print('Database namespace:', db.namespace, ' | Service day:',db.day)
    results=[]
    for case in CASES:
        s=graph.invoke(event(*case))
        print(f"{case[0]:2}  {s['outcome']:12} {s['reason']}")
        results.append(s)
    schedule=db.schedule()
    human=list(db.logs.find({'handoff':True},{'customer':1,'queue':1,'_id':0}))
    print('Dispatch',schedule)
    print('Human queue',human)
    dump('calls.json',results)
    dump('schedule.json',schedule)
    dump('human.json',human)
    dump('document.json',db.logs.find_one({'customer':6}))
    return db,results

def traces():
    """Create real SDK spans locally or publish to the configured LangSmith workspace."""
    from langchain_core.tracers.langchain import wait_for_all_tracers
    from langsmith import Client
    online = os.getenv('LANGSMITH_TRACING','').lower()=='true'
    from langsmith.address import agent_address
    destination = dict(address=agent_address('shramiicallingagent','local')) if online else dict(project_name='Shramii')
    client=Client(auto_batch_tracing=False) if online else Client(auto_batch_tracing=False,api_key='local-only',api_url='http://127.0.0.1:1')
    db=Store()
    graph=build(db)
    ids={}
    @traceable(name='Confirm repair')
    def success(payload):
        if online:
            return graph.invoke(payload)
        with tracing_context(enabled=False):
            return graph.invoke(payload)
    @traceable(name='Decision agent • PostgreSQL read-only fault')
    def failure(payload):
        # A per-transaction fault, scoped to this mock database only.
        with db.pg.transaction():
            db.q("SET TRANSACTION READ ONLY")
            if online:
                return graph.invoke(payload)
            with tracing_context(enabled=False):
                return graph.invoke(payload)
    with tracing_context(enabled=True if online else 'local',client=client,**destination):
        for label,fn,payload in [('success',success,event(*CASES[8])),('failure',failure,event(*CASES[9]))]:
            runs=[]
            try:
                fn(payload,langsmith_extra={'on_end':runs.append,'client':client})
            except ReadOnlySqlTransaction:
                if label!='failure':
                    raise
                assert not db.q('SELECT 1 FROM call_responses WHERE event_id=%s',(payload['event_id'],)).fetchone()
                assert db.q('SELECT status FROM visits WHERE customer=10').fetchone()['status']=='pending'
                assert not db.logs.find_one({'_id':payload['event_id']})
            run=runs[0]
            assert bool(run.error)==(label=='failure')
            if label=='success':
                assert run.outputs['outcome']=='confirmed'
            ids[label]=str(run.id)
            dump(label+'.json',run.model_dump(exclude={'extra','serialized','child_runs','events'}))
    # Retry exactly the same cancellation event after rollback.
    with tracing_context(enabled=False):
        recovered=graph.invoke(payload)
    assert recovered['outcome']=='cancel'
    assert db.q('SELECT count(*) AS n FROM waiting_list WHERE assigned').fetchone()['n']==1
    dump('recovery.json',recovered)
    print('Read-only transaction rolled back. Retry succeeded with one replacement.')
    if online:
        wait_for_all_tracers()
        client.flush()
        for name,rid in ids.items():
            run=client.read_run(rid)
            print(name,run.status,client.get_run_url(run=run,project_id=run.session_id))
    else:
        print('Local LangSmith SDK runs only:',ids)
    return ids

if __name__=='__main__':
    demo()
    traces()
