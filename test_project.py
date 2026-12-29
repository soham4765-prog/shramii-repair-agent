import json
import pytest
from psycopg.errors import UniqueViolation
from agents import build
from demo import CASES, event
from store import Store,ROOT
from language import extract,answer,Details

@pytest.fixture(scope='module')
def batch():
    db=Store()
    graph=build(db)
    return db,graph,[graph.invoke(event(*row)) for row in CASES]

@pytest.mark.parametrize('i,expected',list(enumerate(['invalid','no_answer','absent','unclear','full','urgent','unknown','stop','confirmed','cancel'])))
def test_cases(batch,i,expected):
    db,graph,results=batch
    s=results[i]
    assert s['outcome']==expected
    assert s['handoff']==(2<=i<=7)
    assert db.logs.find_one({'customer':i+1})['reason']==s['reason']
    row=db.q('SELECT * FROM call_responses WHERE customer=%s',(i+1,)).fetchone()
    assert row['keypress']==CASES[i][1] and row['outcome']==expected
    if i==4:
        assert db.q('SELECT slot FROM visits WHERE customer=5').fetchone()['slot']=='14-16'
    if i==5:
        assert s['queue']=='urgent'
    if i==6:
        assert '₹' not in str(s) and "don't know" in str(s)
    if i==7:
        assert graph.invoke(event(8,'1',''))['transcript']==[]
    if i==8:
        assert s['details']['landmark']=='मंदिर के पास'

def test_schedule(batch):
    db,graph,res=batch
    assert {x['customer'] for x in db.schedule()}=={'Mira','Diya','Kabir'}
    assert db.logs.count_documents({'handoff':True})==6
    assert db.q('SELECT count(*) n FROM waiting_list WHERE assigned').fetchone()['n']==2
    with pytest.raises(UniqueViolation):
        db.q("INSERT INTO visits VALUES (%s,14,3,'09-11','confirmed')",(db.day,))

def test_replay(batch):
    db,graph,res=batch
    assert graph.invoke({k:res[9][k] for k in ('event_id','customer','key','reply')})['duplicate']
    assert db.logs.count_documents({})==10
    assert len(db.schedule())==3

def test_move():
    db=Store()
    s=build(db).invoke(event(3,'3','AC leaking, near Station, evening'))
    assert s['outcome']=='confirmed'
    assert {x['slot'] for x in db.schedule()}=={'16-18','11-13'}

def test_faq():
    assert '₹249' in answer('What is your inspection fee?')[1]
    assert '₹399' in answer('filter cleaning price?')[1]
    assert answer('repair price?')[0] is None
    assert answer('Do you fix cars?')[0] is None
    assert answer('inspection fee and warranty?')[0] is None

def test_hindi():
    assert extract('जलने की गंध')['intent']=='urgent'
    assert extract('फोन मत करो')['intent']=='stop'
    assert extract('मैं घर पर नहीं हूँ')['intent']=='absent'

def test_samples():
    rows=(ROOT/'training.jsonl').read_text(encoding='utf8').splitlines()
    assert len(rows)==10
    for line in rows:
        item=json.loads(line)
        assert Details.model_validate(item['output']).model_dump()==extract(item['input'])

def test_graph_faq():
    db=Store()
    graph=build(db)
    s=graph.invoke(event(1,'1','What is the inspection fee?'))
    assert s['source']=='inspection' and '₹249' in str(s['transcript'])
    assert s['outcome']=='answered' and not db.schedule()

def test_incomplete():
    assert extract('AC leaking, near mall, morning or evening')['intent']=='unclear'
    assert extract('AC leaking, morning')['intent']=='unclear'

def test_model_failure(monkeypatch):
    def down(text):
        raise TimeoutError()
    monkeypatch.setattr('agents.extract',down)
    graph=build(Store())
    assert graph.invoke(event(1,'1','AC leaking'))['outcome']=='error'
    assert graph.invoke(event(2,'1','burning smell'))['queue']=='urgent'

@pytest.mark.parametrize('text,place,window',[
    ('Mera cooler bahut awaaz karta hai, school ke paas, shaam ko aana','school ke paas','16-18'),
    ('सुबह आना, बस स्टॉप के सामने, कूलर पानी छोड़ रहा है','बस स्टॉप के सामने','09-11'),
    ('The dishwasher makes a grinding sound, by the fountain, morning','by the fountain','09-11')])
def test_multilingual(text,place,window):
    row=extract(text)
    assert (row['intent'],row['landmark'],row['slot'])==('details',place,window)
    assert row['problem'] in text

@pytest.mark.parametrize('text,source,expected',[
    ('Can I settle the bill in cash?', 'faq.md#payment','UPI'),
    ('जांच का शुल्क कितना है','prices.md#inspection','₹249'),
    ('kya cash chalega','faq.md#payment','cash')])
def test_multilingual_rag(text,source,expected):
    from retrieval import respond
    r=respond(text)
    assert r['source']==source and r['mode']=='qwen'
    assert expected in r['answer'] and r['score']>=0.65

def test_unsupported_payment():
    assert answer('Can I pay by cheque?')[0] is None

def test_fault_rollback_and_replay(tmp_path,monkeypatch):
    import demo
    monkeypatch.setenv('LANGSMITH_TRACING','false')
    monkeypatch.setattr(demo,'OUT',tmp_path)
    demo.traces()
    failure=json.loads((tmp_path/'failure.json').read_text())
    recovered=json.loads((tmp_path/'recovery.json').read_text())
    assert 'ReadOnlySqlTransaction' in failure['error']
    assert failure['inputs']['payload']['event_id']==recovered['event_id']
    assert recovered['outcome']=='cancel'
