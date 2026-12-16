"""Post-hoc one-turn diagnostics. Never let Watfin template IDs enter this selector."""
from collections import defaultdict
from turn_diagnostic import quiet_bridge, restore, check, load_pilot, HERE, OUT, RUN, public, visible, describe
from tempo_search import textdb, score, digest
from summarize import read,save
import json
from itertools import permutations

def printings():
    lookup=defaultdict(set); cn={}
    for data, in textdb().execute("select data from cards where standard_pool=1 and collectible=1 and type='MINION'"):
        row=json.loads(data)
        key=row['nameEn']
        values=tuple(row.get(k) for k in ('cost','attack','health'))
        if all(isinstance(x,int) for x in values): lookup[key].add(values)
        cn[key]=row['name']
    return lookup,cn

def visible_only(inp):
    ctx=inp['context']
    assert ctx['phase']=='choice' and ctx['activeSide']=='self'
    entities={r['ref']:r for r in ctx['entities']}
    return [tuple(entities[ref][k] for k in ('name','cost','atk','health')) for ref in ctx['offers']]

def identify(faces,lookup):
    # Input has no IDs, text, hidden tags, reference or RNG. Reject ambiguous names or changes.
    mismatch=[]
    for j,(name,cost,atk,hp) in enumerate(faces):
        if len(lookup.get(name,()))!=1:return None
        normal=next(iter(lookup[name]))
        delta=tuple(a-b for a,b in zip((cost,atk,hp),normal))
        if not any(delta):continue
        if delta not in {(-1,0,0),(0,1,0),(0,0,1)}:return None
        mismatch.append(j)
    return mismatch[0] if len(mismatch)==1 else None

def inspect(b,st,lookup,cn,human=False):
    inp=public(b,st)
    faces=visible_only(inp)
    choice=identify(faces,lookup)
    for order in permutations(range(len(faces))):
        j=identify([faces[i] for i in order],lookup)
        assert (order[j] if j is not None else None)==choice
    report=dict(screen=[[cn.get(f[0],f[0]),*f[1:]] for f in faces],
                printed=[sorted(lookup.get(f[0],())) for f in faces],
                chosen_slot=(choice+1 if choice is not None else None),order_invariant=True)
    # Audit AFTER freezing the answer. Answer is not given to identify().
    ctx=inp['context']
    cards={m['ref']:m for m in ctx['entities']}
    tags=[j for j,ref in enumerate(ctx['offers']) if cards[ref]['id']=='JAIL_EVENT_100t']
    report['explicit_id_visible']=len(tags)==1
    report['correct']=(tags==[choice] if choice is not None and len(tags)==1 else None)
    if human and choice is not None:
        target=ctx['offers'][choice]
        options=[i for i,x in enumerate(inp['legal_actions']) if x['kind']=='choose' and x['selected']==[target]]
        assert len(options)==1
        after=b.send(dict(command='act',revision=st['revision'],index=options[0]))
        assert after['current']==st['current']
        report['after_pick']=visible(public(b,after)['context'])
    return report

def take_row(b,raw,row):
    check((raw['turn'],raw['revision'])==(row['turn'],row['revision']),'turn')
    js=[i for i,x in enumerate(raw['actions']) if x==row['engine_action']]
    check(len(js)==1,'log action')
    return b.send(dict(command='act',revision=raw['revision'],index=js[0]))

def enumerate_seeds(b,state,path):
    """Use only the three x three random outcomes configured by Dreadseeds.cs."""
    initial=digest(b.send(dict(command='ai_state')))
    root=public(b,state)
    start=score(root['context'])[0]
    leaves=[]
    def visit(tape):
        resp=b.send(dict(command='ai_turn_preview',revision=state['revision'],path=path,randomChoices=tape))
        if resp['status']=='chance':
            check(len(tape)<2 and resp['bound']==3,'unexpected randomness')
            for i in range(3):visit(tape+[i])
            return
        check(resp['status']=='progress' and resp['state']['current']==state['current'] and resp['state']['turn']==state['turn'],'unresolved projection')
        nxt=public(b,resp['state'])['context']
        check(nxt['phase']=='action' and len(tape)==2,'extra decision')
        board=[e['id'] for e in nxt['entities'] if e['zone']=='field' and e['owner']=='self' and e.get('dormant')]
        check(len(board)==2 and set(board)<={'EDR_840t','EDR_840t1','EDR_840t2'},'wrong bodies')
        leaves.append(dict(tape=tape,board=board,delta=score(nxt)[0]-start))
    visit([])
    assert len(leaves)==9 and len({tuple(e['board']) for e in leaves})==9
    assert initial==digest(b.send(dict(command='ai_state')))
    return dict(outcomes=leaves,weight='1/9 in r302',unchanged=True,
                immediate_mean=sum(x['delta'] for x in leaves)/9,
                at_least_one_awake_next=sum('EDR_840t1' in row['board'] for row in leaves),
                expected_awake_next=sum(row['board'].count('EDR_840t1') for row in leaves)/9)

def main():
    models,_,backend=load_pilot()
    from play_burn_mage import deck_spec
    lookup,cn=printings()
    assert 'Omen' in lookup
    report={'post_hoc':True,'selector_inputs':['displayed name','cost','attack','health'],'using_private_id_for_selection':False,'logged_offers':[]}
    with quiet_bridge(backend.DOTNET) as b:
        # Separate fork for expert's unobserved root choice, never used to select that first action.
        d=RUN/'Q01';a=read(d/'A.json')
        root,v=restore(b,models,d,a)
        i=read(d/'lookup.json')['H']
        assert '蛙生' in describe(v,v['legal_actions'][i])
        st=b.send(dict(command='act',revision=root['revision'],index=i))
        report['Q01_after_expert_play']=inspect(b,st,lookup,cn,True)
    with quiet_bridge(backend.DOTNET) as b:
        # No rollout. Reuse only the prefix of the actual Q02 game through the next decision.
        d=RUN/'Q02';a=read(d/'A.json')
        state,v=restore(b,models,d,a)
        rows=[json.loads(s) for s in (d/'A.jsonl').read_text(encoding='utf8').splitlines()]
        k=a['root_step']
        assert '燃薪咒符' in describe(v,v['legal_actions'][a['selected']])
        while state['turn']<a['turn']+2:
            state=take_row(b,state,rows[k]);k+=1
        assert state['current']==root_player(a, state)
        n=public(b,state)
        report['Q02_next']=dict(visible=visible(n['context']),actions=[describe(n,act) for act in n['legal_actions']],actual=rows[k]['engine_action']['label'])
        for j,act in enumerate(n['legal_actions']):
            if act['branch']=='EDR_820a':
                report['Q02_next']['summon']=enumerate_seeds(b,state,[j])
            if act['branch']=='EDR_820b':
                hit=b.send(dict(command='ai_turn_preview',revision=state['revision'],path=[j],randomChoices=[]))
                check(hit['status']=='progress' and hit['state']['current']==state['current'],'damage')
                report['Q02_next']['aoe']=visible(public(b,hit['state'])['context'])
        assert {'summon','aoe'}<=report['Q02_next'].keys()
    with quiet_bridge(backend.DOTNET) as b:
        d=RUN/'Q04';a=read(d/'A.json')
        state,_=restore(b,models,d,a)
        missing=[p for p in a['search']['paths'] if p.get('unknown')]
        assert len(missing)==1 and missing[0]['action']['branch']=='EDR_820a'
        report['Q04_only_missing']=enumerate_seeds(b,state,missing[0]['path'])
    for f in sorted(RUN.glob('Q*/A.jsonl')):
        a=read(f.with_suffix('.json'))
        rows=[json.loads(s) for s in f.read_text(encoding='utf8').splitlines()]
        wanted=[i for i,row in enumerate(rows) if row['model'] and row['engine_action'].get('kind')=='play' and row['engine_action'].get('card')=='JAIL_EVENT_100']
        if not wanted:continue
        with quiet_bridge(backend.DOTNET) as b:
            decks=[deck_spec(models[x])[0] for x in ['dh','blood']]
            if a['seat']==2:decks.reverse()
            s=b.send(dict(command='new',seed=a['seed'],decks=decks))
            for i in range(max(wanted)+1):
                s=take_row(b,s,rows[i])
                if i in wanted:
                    probe=inspect(b,s,lookup,cn)
                    probe.update(case=f.parent.name,step=i)
                    report['logged_offers'].append(probe)
    save(OUT/'human_probe.json',report)
    print(json.dumps(report,ensure_ascii=False))
def root_player(a,state):
    return state['players'][a['seat']-1]['entity']
if __name__=='__main__':main()
