from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from battle import *
def audit(g,h,name,b,legacy=True):
    order=[g['deck'],OP] if not h else [OP,g['deck']]
    control=m.load(HERE/'control'/f'{name}{h}.json')
    assert g['seed']==control['seed'] and g['opening']==control['opening'] and control['order']==order
    assert g['astra_first']==(control['first']==g['deck'])
    raw=b.send(dict(command='new',decks=[m.newdeck(R[k])for k in order],seed=g['seed']))
    ss=EngineSession(b);actors={p['entity']:i for i,p in enumerate(raw['players'])}
    collisions=[];choices=0;rows=[]
    for step,r in enumerate(g['trace'],1):
        seat=actors[raw['current']]
        assert (seat==h)==(r['side']=='Astra')
        known=m.arena.bound(None,R[order[seat]]['hero'],R[order[seat]]['cards'])[2]
        v=m.arena.project(ss.observe(snapshot=raw)['input'],known)
        assert m.digest(v)==r['digest']
        x=projection(v,legacy=legacy)
        assert x=={'public':r['public'],'options':r['options']}
        j=r['reply']['index'];assert r['move']==x['options'][j]['move']
        if seat==h and len(v['legal_actions'])>1:
            assert r['reply']['source']=='gpt-6.3-astra'
            choices+=1
        e={k['ref']:k for k in v['context']['entities']}
        names={}
        for k in e.values():
            t=cardtext(k.get('id'),k.get('text'))
            if not t:continue
            n=caption(k)
            if legacy and n in names and names[n]!=t and seat==h and len(v['legal_actions'])>1:
                collisions.append([step,n])
            names[n]=t
        a=v['legal_actions'][j]
        src=e.get(a.get('source'),{})
        cards=[dict(z=k['zone'],nm=caption(k),id=k['id'],ref=k['ref'],sp=k.get('spellpower',0),txt=cardtext(k.get('id'),k.get('text')))for k in e.values() if k.get('id')]
        rows.append(dict(cards=cards,src=src.get('id'),target=e.get(a.get('target'),{}).get('id')))
        raw=b.send(dict(command='act',revision=raw['revision'],index=j))
    assert raw['over']and not raw['faulted']and raw['players'][h]['result']==g['result']
    return dict(seat=h,key=name,seed=g['seed'],result=g['result'],control=control['winner']==g['deck'],first=g['astra_first'],
        choices=choices,total=len(rows),collisions=collisions,last=[(p['hero']['health'],p['hero']['armor'])for p in raw['players']],details=rows)
if __name__=='__main__':
    out=[]
    m.engine_hashes()
    b=m.engine()
    try:
        for name in SUITES:
            for h in (0,1):
                g=m.load(HERE/f'side{h}'/(name+'.json'))
                row=audit(g,h,name,b);print({k:v for k,v in row.items() if k!='details'},flush=True)
                out.append(row)
        for name in SUITES:
            assert {r['first'] for r in out if r['key']==name}=={True,False}
        assert json.loads(json.dumps(out))==m.load(HERE/'verification.json'), 'control replay differs'
    finally:b.close()
