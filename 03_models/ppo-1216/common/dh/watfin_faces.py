"""Compare player-visible printed card attributes. Don't pass internal template IDs to the chooser."""
import json
from collections import defaultdict
from itertools import permutations
from hashlib import sha256
import turn_diagnostic as diag
from turn_diagnostic import quiet_bridge, restore, check, load_pilot, OUT, RUN, public, visible
from build_face_bridge import BIN
from human_probe import take_row
from tempo_search import textdb,digest
from summarize import read,save

def face(c,key):
    return (c['name'],c['cost'],c['atk'],c['health'],tuple(sorted(c[key])),c['text'])
def rules(b):
    names={i:n for i,n in textdb().execute("""select id,json_extract(data,'$.name') from cards where standard_pool=1 and type='MINION' and collectible=1""")}
    normal=defaultdict(set); display={}
    for x in b.send({'command':'public_minions'})['cards']:
        if x['id'] in names:
            normal[x['name']].add(face(x,'races'))
            display[x['name']]=names[x['id']]
    check(len(normal)>100,'no catalog')
    return normal,display

def judge(faces,normal):
    """Only visible strings, cost, stats and tribes enter. Unmatched ambiguous definition -> abstain."""
    abnormal=[]
    for i,x in enumerate(faces):
        if len(normal.get(x[0],()))!=1:return None
        base=next(iter(normal[x[0]]))
        if x==base:continue
        changed=[k for k,(a,b) in enumerate(zip(x,base)) if a!=b]
        kind=None
        if changed==[1] and x[1]==base[1]-1:kind='费用降低'
        elif changed==[2] and x[2]==base[2]+1:kind='攻击提高'
        elif changed==[3] and x[3]==base[3]+1:kind='生命提高'
        elif changed==[4] and set(x[4])>set(base[4]):kind='额外种族'
        elif any(x[1:]==y[1:] for name,ys in normal.items() if name!=x[0] for y in ys):kind='牌名与其他属性冲突'
        if not kind:return None
        abnormal.append((i,kind))
    return abnormal[0] if len(abnormal)==1 else None

def probe(b,st,normal,display,label):
    # This is the presentation boundary. Clone only what a player sees.
    observed=[face(c,'visibleRaces') for c in st['choice']['cards']]
    pred=judge(observed,normal)
    for perm in permutations(range(3)):
        val=judge([observed[i] for i in perm],normal)
        assert ((perm[val[0]],val[1]) if val else None)==pred
    for c in st['choice']['cards']:
        masked={**c,'id':'hidden','entity':-1,'baseCost':777,'baseAtk':777,'baseHealth':777}
        assert face(masked,'visibleRaces')==face(c,'visibleRaces')
    out=dict(source=label,visible=[[display.get(x[0],x[0]),*x[1:5]] for x in observed],
             slot=pred[0]+1 if pred else None,reason=pred[1] if pred else '暂不判断',invariant=True)
    # Resolve only after committing to the selection. Verify by the actual body, not the template tag.
    if pred:
        pos=pred[0]
        selected=observed[pos];base=next(iter(normal[selected[0]]))
        out['ordinary']=[display[selected[0]],*base[1:5]]
        out['needs_strategy_review']=any(x[0]=='Irida Sinseeker' for x in observed)
        x=public(b,st);ref=x['context']['offers'][pos]
        js=[j for j,a in enumerate(x['legal_actions']) if a['kind']=='choose' and a['selected']==[ref]]
        check(len(js)==1,'unavailable choice')
        nxt=b.send(dict(command='act',index=js[0],revision=st['revision']))
        check(nxt['turn']==st['turn'] and nxt['current']==st['current'],'advanced')
        field=visible(public(b,nxt)['context'])['self']['board']
        out['body']=[m for m in field if m[0]=='蛙生']
        out['verified_4_3']=bool(len(out['body'])==1 and out['body'][0][1:]==[4,3])
    print(label,out,flush=True)
    return out

def main():
    models,_,backend=load_pilot()
    from play_burn_mage import deck_spec
    for dep in ('HsSim.dll','SabberStoneCore.dll'):
        assert (BIN.parent/dep).read_bytes()==(diag.DLL.parent/dep).read_bytes()
    diag.DLL=BIN
    out=dict(post_hoc=True,adapter=sha256(BIN.read_bytes()).hexdigest(),original_rules_unchanged=True,
        allowed=['name','cost','atk','health','races','text'],logged=[])
    with quiet_bridge(backend.DOTNET) as b:
        normal,display=rules(b)
        out['catalog_names']=len(normal)
        d=RUN/'Q01';a=read(d/'A.json')
        state,_=restore(b,models,d,a)
        st=b.send(dict(command='act',revision=state['revision'],index=read(d/'lookup.json')['H']))
        out['alternate']=probe(b,st,normal,display,'Q01 expert first')
    for f in sorted(RUN.glob('Q*/A.jsonl')):
        a=read(f.with_suffix('.json'))
        rows=[json.loads(s) for s in f.read_text(encoding='utf8').splitlines()]
        wanted=[i for i,row in enumerate(rows) if row['model'] and row['engine_action'].get('kind')=='play' and row['engine_action'].get('card')=='JAIL_EVENT_100']
        for stop in wanted:
            with quiet_bridge(backend.DOTNET) as b:
                decks=[deck_spec(models[x])[0] for x in ['dh','blood']]
                if a['seat']==2:decks.reverse()
                state=b.send(dict(command='new',seed=a['seed'],decks=decks))
                for i in range(stop+1):state=take_row(b,state,rows[i])
                out['logged'].append(probe(b,state,normal,display,f'{f.parent.name} A at step {stop}'))
    save(OUT/'watfin_faces.json',out)
if __name__=='__main__': main()
