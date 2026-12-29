"""One isolated database namespace per mock run."""
from pathlib import Path
from uuid import uuid4
import os
import psycopg
from psycopg.rows import dict_row
from pymongo import MongoClient
from psycopg import sql

ROOT = Path(__file__).parent
class Store:
    def __init__(self):
        self.namespace = 'repair_'+uuid4().hex[:12]
        self.pg = psycopg.connect(os.getenv('DATABASE_URL','postgresql://postgres@127.0.0.1/postgres'),
                                  autocommit=True,row_factory=dict_row)
        self.client = MongoClient(os.getenv('MONGO_URI','mongodb://127.0.0.1:27017'),serverSelectionTimeoutMS=5000)
        self.logs = self.client[self.namespace].calls
        self.logs.create_index('handoff')
        self.q = self.pg.execute
        name = sql.Identifier(self.namespace)
        self.q(sql.SQL('CREATE SCHEMA {}').format(name))
        self.q(sql.SQL('SET search_path TO {}').format(name))
        self.q((ROOT/'schema.sql').read_text())
        self.day = self.q("SELECT (now() AT TIME ZONE 'Asia/Kolkata')::date+1 AS day").fetchone()['day']
        with self.pg.transaction():
            for i,name in enumerate('Asha Dev Ira Ravi Jia Amar Tara Neel Mira Raj Kabir Diya Anu Jay'.split(),1):
                self.q('INSERT INTO customers VALUES (%s,%s)',(i,name))
            for i,name in enumerate(['Arun','Bina','Cyrus'],1):
                self.q('INSERT INTO technicians VALUES (%s,%s)',(i,name))
            for i,(tech,slot) in enumerate([(1,'09-11'),(1,'11-13'),(2,'11-13'),(3,'11-13'),
                    (1,'14-16'),(2,'09-11'),(2,'14-16'),(3,'14-16'),(3,'09-11'),(1,'16-18')],1):
                self.q("INSERT INTO visits VALUES (%s,%s,%s,%s,'pending')",(self.day,i,tech,slot))
            for i,slot in enumerate(['11-13','16-18','11-13','14-16'],11):
                self.q('INSERT INTO waiting_list VALUES (%s,%s,%s,%s)',(self.day,i,slot,i))

    def schedule(self):
        return self.q((ROOT/'schedule.sql').read_text()).fetchall()

    def decide(self,s):
        cid = s['customer']
        with self.pg.transaction():
            # Serialize allocation for the service day across separate connections.
            self.q("SELECT pg_advisory_xact_lock(%s)",(self.day.toordinal(),))
            old = self.q('SELECT outcome,reason FROM call_responses WHERE event_id=%s',(s['event_id'],)).fetchone()
            if old:
                return {**old,'duplicate':True}
            visit = self.q("SELECT * FROM visits WHERE day=%s AND customer=%s FOR UPDATE",(self.day,cid)).fetchone()
            status = 'review'
            kind = s['kind']
            if kind=='stop':
                self.q("UPDATE customers SET do_not_call=true WHERE id=%s",(cid,))
            if kind in ('cancel','absent'):
                status = 'cancelled' if kind=='cancel' else 'released'
            if kind=='details':
                slot = s['details']['slot']
                free = self.q("""SELECT id FROM technicians t WHERE NOT EXISTS (
                 SELECT 1 FROM visits WHERE day=%s AND slot=%s AND technician=t.id
                 AND customer<>%s AND status NOT IN ('cancelled','released'))
                 ORDER BY (id=%s) DESC,id LIMIT 1""",(self.day,slot,cid,visit['technician'])).fetchone()
                if free:
                    status = 'confirmed'
                    self.q('UPDATE visits SET slot=%s, technician=%s WHERE day=%s AND customer=%s',
                           (slot,free['id'],self.day,cid))
                else:
                    kind = 'full'
            self.q('UPDATE visits SET status=%s WHERE day=%s AND customer=%s',(status,self.day,cid))
            reason = REASONS[kind]
            outcome = 'confirmed' if status=='confirmed' else kind
            if status in ('released','cancelled') or (status=='confirmed' and slot!=visit['slot']):
                person = self.q("""SELECT customer FROM waiting_list WHERE day=%s AND slot=%s
                 AND NOT assigned ORDER BY priority,customer LIMIT 1 FOR UPDATE""",(self.day,visit['slot'])).fetchone()
                if person:
                    new = person['customer']
                    self.q("INSERT INTO visits VALUES (%s,%s,%s,%s,'backfill')",
                           (self.day,new,visit['technician'],visit['slot']))
                    self.q("UPDATE waiting_list SET assigned=true WHERE day=%s AND customer=%s",(self.day,new))
                    reason += f" #{new} was first on the ready list for {visit['slot']}."
            self.q("""INSERT INTO call_responses(event_id,day,customer,keypress,reply,outcome,reason)
                      VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                   (s['event_id'],self.day,cid,s['key'],s['reply'],outcome,reason))
            return dict(outcome=outcome,reason=reason)

REASONS = {
 'invalid':'Invalid key. Keep the visit on hold for a retry.',
 'no_answer':'No answer. Hold for a later retry.',
 'absent':'Customer will be away. Release the slot and request a new date.',
 'cancel':'Customer cancelled. Release the booking.',
 'details':'All three fields supplied and capacity verified.',
 'full':'Requested window is full. Hold original slot pending an alternative.',
 'urgent':'Possible hazard. Stop routine dispatch and escalate immediately.',
 'unknown':'No supported FAQ answer. Human quote required.',
 'unclear':'Missing or ambiguous information requires clarification.',
 'answered':'FAQ answered. Awaiting complete visit details.',
 'stop':'Suppress future calls. Review existing booking without calling.',
 'error':'Extraction failed. Hold for manual review.'
}
