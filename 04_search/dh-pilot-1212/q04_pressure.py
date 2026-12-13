"""Q04 public next-turn threats: test a counterkill using only cards known before turn 10 ended."""
from q04_public_lines import *
def follow(b,models,move):
    st=run_dh(b,models,LINE['A'])
    st=take(b,st,'end')
    st=dk_move(b,st,'power',None)
    for src,tgt in [(OLD,move),('hero','face'),('ghoul','face')]:
        st=dk_move(b,st,src,tgt)
    st=dk_move(b,st,'end',None)
    start=state(st)
    assert not st['over']
    for token in ('lash','power','face','buff'):
        st=take(b,st,token)
    # All three minions have been under the player's control since last turn.
    after_buff=state(st)
    hits=[]
    while not st['over']:
        view=public(b,st)
        e={x['ref']:x for x in view['context']['entities']}
        choices=[(i,e[a['source']]) for i,a in enumerate(view['legal_actions'])
                 if a['kind']=='attack' and e[a['target']]['zone']=='hero' and e[a['source']]['zone']=='field']
        if not choices:break
        i,m=choices[0]
        hits.append((m['id'],m['atk']))
        st=step(b,st,i)
    return dict(dk_knight_target=move,start=start,known_sequence=['lash','power','face','buff'],after_buff=after_buff,
                hits=hits,finish=state(st))
def prob(hp,field,n):
    @lru_cache(None)
    def dp(hp,field,n):
        if hp<=0:return Fraction(1)
        if n<hp:return Fraction(0)
        v=dp(hp-1,field,n-1)
        for i,z in enumerate(field):
            new=list(field);new.pop(i)
            if z>1:new.append(z-1)
            v+=dp(hp,tuple(sorted(new)),n-1)
        return v/(1+len(field))
    return dp(hp,tuple(sorted(field)),n)
def main():
    m,_,be=load_pilot()
    p=prob(10,[12,2,5,2,2],12)
    print('Two volleys after hitting face for 2:',str(p),float(p),1/float(p),flush=True)
    assert prob(6,[],6)==1 and prob(7,[],6)==0 and prob(3,[5],3)==Fraction(1,8)
    out=dict(assumptions='Six damage per external volley. Source r302 CthunRules and Balance3702. Remove dead targets after each hit. No hand or draw inference.', 
             two_volleys=dict(target_hp=10,hits=12,exact=str(p),probability=float(p)), branches=[])
    with quiet_bridge(be.DOTNET) as b:
        for tgt in ['face','BE_566']:
            v=follow(b,m,tgt)
            print(tgt,v['start']['dh']['hp'],v['after_buff']['dh']['board'],v['hits'],v['finish']['dk']['hp'],v['finish']['dh']['result'],flush=True)
            out['branches'].append(v)
    save(OUT/'Q04_response'/'pressure.json',out)
if __name__=='__main__':main()
