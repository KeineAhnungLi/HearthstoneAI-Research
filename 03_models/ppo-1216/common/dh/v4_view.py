"""Bind public aliases to one plan so a later attack can kill the source.
Never rewrite events that were already present when this plan was made.
"""
from v4_fair import fair_public,WATFIN
from hybrid_proof import public

def markers(s):
    return [(e.get('turn'),e.get('player'),e.get('source'),e.get('kind'),e.get('card'))
            for e in s.get('events',[]) if e.get('kind') in ('play','attack','power','end')]

class PlanView:
    def __init__(self,b,s,v):
        self.actor,self.turn=s['current'],s['turn']
        self.before=markers(s)
        self.alias={}
        actor=next(p for p in s['players'] if p['entity']==self.actor)
        selected=[x for x in v['context']['entities'] if x['owner']=='self' and x['zone'] in ('hand','field') and x['id']==WATFIN]
        if selected:
            ids={c['ref']:c['id'] for c in fair_public(b,s)['context']['entities']}
            for x in selected:
                source=actor[x['zone']][x['position']]
                if source['id']!=WATFIN:raise ValueError('No unique public source')
                if ids[x['ref']]!=WATFIN:self.alias[source['entity']]=ids[x['ref']]
    def view(self,b,s):
        if self.actor!=s['current'] or self.turn!=s['turn']:raise ValueError('Plan expired')
        v=public(b,s)
        projected=fair_public(b,s)
        events=markers(s)
        # The bridge exposes a rolling 30-event window. Locate a unique
        # retained suffix and refuse all ambiguous joins or missing context.
        cut=len(self.before)
        if events[:cut]!=self.before:
            matches=[n for n in range(2,min(cut,len(events))+1) if self.before[-n:]==events[:n]]
            if len(matches)!=1 or len(s.get('events',[]))!=30:raise ValueError('Plan prefix lost')
            cut=matches[0]
        rows=v['context']['history']
        if len(rows)!=len(events[-30:]):raise ValueError('Unexpected history length')
        projected['context']['history']=rows
        for j,h in enumerate(rows,len(events)-len(rows)):
            if j<cut:continue
            t,p,src,kind,cid=events[j]
            if src not in self.alias or cid!=WATFIN or kind not in ('play','attack'):continue
            if (t,p)!=(self.turn,self.actor) or (h['turn'],h['side'],h['kind'],h.get('card'))!=(t,'self',kind,cid):
                raise ValueError('Event does not match the visible source')
            h['card']=self.alias[src]
        return projected
