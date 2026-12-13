"""Extract end-of-turn candidates and optionally change leaf scores AFTER search."""
from contextlib import contextmanager
from hybrid_proof import panels,digest
from turn_rank_features import features
import hybrid_policy
import rank_compare
import math
def legal_stop(v):
    ctx=v['context'];e,p,b=panels(ctx)
    if ctx['phase']!='action' or ctx['offers'] or ctx['activeSide']!='self':return False
    # Never collect a passing line leaving free attacks on the enemy hero.
    if any(a['kind']=='attack' and a.get('target')==p['opponent']['hero'] for a in v['legal_actions']):return False
    if p['self']['mana']>=2 and any(a['kind']=='play' for a in v['legal_actions']):return False
    return any(a['kind']=='end_turn' for a in v['legal_actions'])
def brief(ctx):
    e,p,b=panels(ctx)
    return {k:dict(hp=e[u['hero']]['health']+(e[u['hero']].get('armor') or 0),
        mana=u['mana'],hand=u['handCount'],deck=u['deck'],
        weapon=(e[u['weapon']]['id'],e[u['weapon']]['durability']) if u['weapon'] else None,
        board=[(x['id'],x['atk'],x['health'],bool(x.get('dormant'))) for x in b[k]]) for k,u in p.items()}
def signature(x):
    return tuple(round(v,4) for k,v in x.items() if k!='manual')
def dist(a,b):
    return sum(abs(a['x'][k]-b['x'][k]) for k in a['x'] if k!='manual')
class Panel:
    def __init__(self,root,mode,scorer):
        self.root=root;self.mode=mode;self.scorer=scorer;self.leaves={};self.rows=[];self.eligible=False
        self.audit={}
    def leaf(self,nxt,item,score,fatigue):
        if not legal_stop(nxt):return
        end=nxt['context']
        if self.mode and item['terms'].get('survival_margin',1)<=0:return
        x=features(self.root['context'],end,item['terms'],score,fatigue)
        row=dict(x=x,path=item['path'],actions=[list(k) for k in item['moves']],
              end_key=digest(nxt),end=brief(end),score=item['score'],
              stop_key=next(a['key'] for a in nxt['legal_actions'] if a['kind']=='end_turn'))
        self.leaves[item['path']]=row
    def process(self,finished):
        candidates=sorted(self.leaves.values(),key=lambda x:-x['score'])
        seen=set()
        for row in candidates:
            sig=signature(row['x'])
            if sig in seen:continue
            self.rows.append(row)
            seen.add(sig)
        if len(self.rows)<2:return
        self.eligible=True
        top=self.rows[0];original=max(finished,key=lambda x:x['score'])
        self.audit=dict(n_options=len(self.rows),before=top['score'],stage='closing' if self.mode else 'tempo')
        if self.scorer is None:return
        # Do not displace a non-priced offer, a partial or a random branch
        # using a computation that knows only complete end positions.
        if original['path'] not in self.leaves:
            self.audit['skipped']='manual_leader_not_complete'
            return
        for item in finished:
            r=self.leaves.get(item['path'])
            if r:
                adjustment=self.scorer(r['x'],top['x'],self.mode)
                if not math.isfinite(adjustment):raise ValueError('invalid correction')
                item['score']=round(item['score']+adjustment,5)
        selected=max(finished,key=lambda x:x['score'])
        self.audit.update(changed=original['path']!=selected['path'],
              original=[m[2] for m in original['moves']],reranked=[m[2] for m in selected['moves']],
              after=selected['score'])
    def pair(self):
        if not self.eligible:return None
        a=self.rows[0]
        options=[r for r in self.rows[1:] if dist(r,a)>.3 and a['score']-r['score'] <= (28 if self.mode else 12)]
        if not options:return None
        # Choose a materially different, competitive line before seeing rewards.
        b=max(options,key=lambda r:min(7,dist(r,a))-.22*(a['score']-r['score']))
        return [a,b]
@contextmanager
def capture(scorer=None):
    before=hybrid_policy.compare
    seen=[]
    def wrapped(b,s,v,preferred,void,mode,cap=None):
        panel=Panel(v,mode,scorer)
        choice,report=rank_compare.compare(b,s,v,preferred,void,mode,cap,panel)
        if panel.audit:report['rank_audit']=panel.audit
        seen.append(panel)
        return choice,report
    hybrid_policy.compare=wrapped
    try:yield seen
    finally:hybrid_policy.compare=before
