"""Q01, post-hoc scripted board responses. Do not search the opponent's private options."""
from turn_diagnostic import quiet_bridge, restore, check, load_pilot, OUT, RUN, public, visible
from summarize import read,save
from human_probe import printings,visible_only,identify
from tempo_search import digest

def act(b,raw,index):
    return b.send(dict(command='act',revision=raw['revision'],index=index))
def take(b,raw,kind,u=None,v=None):
    view=public(b,raw)
    refs={m['ref']:m['id'] for m in view['context']['entities'] if m['zone'] in ('field','hero','power')}
    cand=[i for i,a in enumerate(view['legal_actions']) if a['kind']==kind and (u is None or refs.get(a['source'])==u)
           and (v is None or refs.get(a['target'])==v)]
    check(len(cand)==1, (kind,u,v,len(cand)))
    return act(b,raw,cand[0])
def board(b,raw,owner):
    x=visible(public(b,raw)['context'])
    return {('dh' if ((s=='self')==(raw['current']==owner)) else 'dk'):
            {k:v for k,v in p.items() if k in ('hp','armor','board','mana')} for s,p in x.items()}
def line(b,models,lookup,pick,spend):
    d=RUN/'Q01'; a=read(d/'A.json')
    state,_=restore(b,models,d,a)
    owner=state['current']
    state=act(b,state,read(d/'lookup.json')['I' if pick=='priest' else 'H'])
    body='CORE_SCH_713' if pick=='priest' else 'JAIL_EVENT_100'
    if pick!='priest':
        menu=public(b,state)
        pos=identify(visible_only(menu),lookup)
        check(pos is not None,'cannot distinguish')
        if pick=='miss':pos=(pos+1)%3
        target=menu['context']['offers'][pos]
        choices=[i for i,a in enumerate(menu['legal_actions']) if a['selected']==[target]]
        check(len(choices)==1,'missing menu')
        state=act(b,state,choices[0])
    start=board(b,state,owner)
    state=take(b,state,'end_turn')
    check(state['current']!=owner,'turn switch')
    state=take(b,state,'attack','JAIL_460',body)
    after_cake=board(b,state,owner)
    if spend:
        state=take(b,state,'hero_power')
        # Sole active attacking minion on the opponent's board after cake dies.
        field=[e['id'] for e in public(b,state)['context']['entities'] if e['owner']=='self'
               and e['zone']=='field' and e['atk']==1 and e['health']==1 and e['charge']]
        check(len(field)==1,'missing ghoul')
        state=take(b,state,'attack',field[0],body)
    before_end=board(b,state,owner)
    state=take(b,state,'end_turn')
    check(state['current']==owner,'switch back')
    after_end=board(b,state,owner)
    return dict(play=pick,dk_uses_power=spend,start=start,after_cake=after_cake,before_end=before_end,after_end=after_end)
if __name__=='__main__':
    models,_,backend=load_pilot()
    lookup,_=printings()
    answers=[]
    for pick,spend in [('hit',False),('hit',True),('miss',False),('priest',False)]:
        with quiet_bridge(backend.DOTNET) as b:
            res=line(b,models,lookup,pick,spend)
            print(pick,spend,res['start']['dh']['board'],res['before_end']['dh']['board'],res['after_end']['dh']['board'],flush=True)
            answers.append(res)
    save(OUT/'Q01_exchange.json',dict(post_hoc=True,opponent_script='cake trades, optional 2-mana ghoul trades, pass. No hand actions.',lines=answers))
