from agents import build, MENU, ASK
from store import Store
from demo import event

if __name__=='__main__':
    db=Store()
    graph=build(db)
    print('Mock calls only. Enter one response per visit. Ctrl+C to stop.')
    for cid in range(1,11):
        print('Visit',cid,MENU)
        key=input('Key or message (blank for no answer) > ').strip() or None
        reply=input(ASK+' > ') if key in ('1','3') else ''
        s=graph.invoke(event(cid,key,reply))
        print(*s['transcript'][2:],sep='\n')
        print(s.get('details'),s['reason'],s.get('queue',''))
    print(db.schedule())
