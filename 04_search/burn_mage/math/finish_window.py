"""Restricted search for a face attack behind taunts. For offline diagnosis only.
Searches executable fixed sequences over *all* supported secondary outcomes. A
sequence is a witness within this model, not permission to play unseen actions.
"""
from dataclasses import replace
from burn_planner import Search,FACE,RULESET,FIREBALLS,FLAMES,FROSTBOLTS
# Enemy death or damage cannot heal, summon, shield or change our damage.
# Adjacency attack changes cannot affect a face-only attacking line.
STATIC_ENEMIES={'CATA_565','CATA_565t','CORE_NEW1_018','CORE_GIL_531','DINO_411'}
FRIENDS={'TLC_226','CORE_DRG_107','DRG_107','EX1_012','CORE_EX1_012','CATA_458'}
DIRECT=FIREBALLS|FROSTBOLTS|{'CATA_485','CATA_489t','FIR_910'}
def finish(obs,budget=400):
    v=obs['input']; c=v['context']
    if (c.get('ruleset')!=RULESET or c['phase']!='action' or c['activeSide']!='self'
        or obs['turn_layer'].get('context_limitations')):return None
    q=Search(c,v['legal_actions'],v['legal_mask'],turns=1,max_nodes=budget,max_random_states=96,
        known_foreign_refs=(),known_original_refs=(),assume_board_survives=False,opponent_extra_health=0)
    st=q.initial
    if st.enemy_health<=0 or st.hero_health<=0:return None
    for p in (q.own,q.opponent):
        hero=q.entities[p['hero']]
        if (p.get('secretCount') or p.get('secondaryPower') or hero.get('effects') or hero.get('immune')
            or hero.get('dormant')):return None
        if p.get('weapon'):
            w=q.entities[p['weapon']]
            if p is q.own or w.get('id')!='BE_349' or w.get('effects'):return None
    for u in st.friends+st.enemies:
        e=q.entities[u.ref]
        if any(e.get(x) for x in ('effects','reborn','dormant','immune','poisonous','lifesteal',
                                  'stealth','assembled','darkGifts','illusionStatus','rush')):return None
        if not u.minion or u.health<=0:return None
        if u in st.enemies and u.id not in STATIC_ENEMIES and not u.silenced:return None
        if u in st.friends and u.id not in FRIENDS:return None
    # Only friendly attacks to face. This excludes intentionally triggering a
    # draw, so no importance is assigned to a card until it is actually seen.
    st=replace(st,friends=tuple(replace(u,safe=True) for u in st.friends),
               enemies=tuple(replace(u,safe=True) for u in st.enemies))
    q.initial=st
    allowed=tuple(q.root_moves())
    def eligible(m):
        card=q.entities.get(m.source,{}).get('id')
        if m.kind=='attack' and m.target==FACE:return 0
        if m.kind=='play' and card in FLAMES and any(u.taunt and m.target==u.ref for u in st.enemies):return 1
        if m.kind=='play' and m.target==FACE and card in DIRECT:return 4 if card=='FIR_910' else 2
        if m.kind=='hero_power' and m.target==FACE:return 3
        return 99
    nodes=0
    def walk(states,root):
        nonlocal nodes
        if nodes>=budget:return None
        nodes+=1
        def options(s):
            return {(m.kind,m.source,m.target):m for m in (allowed if root else q.generated_moves(s)) if eligible(m)<99}
        moves=[options(s) for s in states]
        for k,m in sorted(moves[0].items(),key=lambda pair:eligible(pair[1])):
            if not all(k in d for d in moves):continue
            # Cast only original legal spells at original legal targets. A face
            # attack becomes possible after taunts die, and is checked anew live.
            if m.kind!='attack' and not any((a.kind,a.source,a.target)==k for a in allowed):continue
            nxt=set()
            for s in states:
                outcomes=q.apply(s,m)
                if not outcomes:break
                nxt.update(x for x in outcomes if x.enemy_health>0)
                if len(nxt)>96:break
            else:
                step=dict(kind=m.kind,source=q.entities[m.source]['id'],target=q.entities[
                    q.opponent['hero'] if m.target==FACE else m.target]['id'],root_index=m.index)
                if not nxt:return [step]
                rest=walk(sorted(nxt,key=repr),False)
                if rest:return [step,*rest]
        return None
    line=walk([st],True)
    return dict(line=line,nodes=nodes,status='model_witness' if line else 'unknown')
