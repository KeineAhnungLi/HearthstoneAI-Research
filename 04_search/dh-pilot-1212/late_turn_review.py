"""Review a recorded position using only the actions before the decision."""
import sys,json
from turn_diagnostic import quiet_bridge,restore,load_pilot,visible,OUT
from human_probe import take_row
from summarize import RUN,read,save
from tempo_search import public,describe,digest,cn

def review(models,backend,case,arm,step):
    d=RUN/case
    pre=read(d/'A.json')
    assert step>=pre['root_step']
    with quiet_bridge(backend.DOTNET) as bridge:
        st,_=restore(bridge,models,d,pre)
        owner=st['current']
        history=[]
        with (d/(arm+'.jsonl')).open(encoding='utf-8') as stream:
            for i in range(step):
                row=json.loads(next(stream))
                if i>=pre['root_step']:st=take_row(bridge,st,row)
                move=row['engine_action']
                if move['kind']=='play':
                    history.append([row['turn'],'self' if row['model'] else 'opponent',cn(move['card']) if move.get('card') else None])
        assert st['current']==owner
        inp=public(bridge,st)
        ctx=inp['context']
        assert ctx['activeSide']=='self'
        face=[]
        for c in ctx['entities']:
            if c['zone']=='hand' and c['owner']!='self':continue
            face.append([c['owner'],c['zone'],cn(c.get('id')) or c['name'],c.get('cost'),c.get('atk'),c.get('health'),c.get('durability'),
                         [k for k in ('taunt','rush','charge','shield','dormant','elusive','lifesteal','poisonous','reborn','frozen','exhausted','silenced') if c.get(k)],c.get('text')])
        out=dict(case=case,arm=arm,step=step,root_key=digest(inp),turn=ctx['turn'],phase=ctx['phase'],visible=visible(ctx),cards=face,players=ctx['players'],
                 plays=history,legal=[describe(inp,x) for x in inp['legal_actions']])
        save(OUT/f'{case}_{arm}_step{step}_visible.json',out)
        print(out['visible'])
        print([x[1:8] for x in face])
        print(out['legal'][:12])
if __name__=='__main__':
    models,_,backend=load_pilot()
    for key in sys.argv[1:]:
        case,arm,step=key.split('/')
        review(models,backend,case,arm,int(step))
