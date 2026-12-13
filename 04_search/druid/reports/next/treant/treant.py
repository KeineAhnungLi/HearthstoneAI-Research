"""One visible-action suggestion. Only enable the experimental rule via the
owner-only treantRule emitted by the matching optional bridge and projection.
No imports, logging, private game data, verification tags or rollout access.
"""
BASHANA='MEND_046'
TREE='MEND_046t'
TYPHOON='EDR_232'
SHALADRASSIL='EDR_846'
DREAM='DREAM_04'
LAB='treant-lab-1'

def choose(view,pick):
    """Return (legal_action_index, reason) for a change, else None.
    Call after lethal/forced continuation checks and re-evaluate after each step.
    A route is not a commitment across generated or random cards.
    """
    ctx=view.get('context',{})
    moves=view.get('legal_actions') or ()
    if (ctx.get('phase')!='action' or ctx.get('activeSide')!='self'
        or not isinstance(pick,int) or not 0<=pick<len(moves)):
        return None
    own,enemy=ctx['players']
    if enemy.get('secretCount'):return None
    mask=view.get('legal_mask',[True]*len(moves))
    ents={c['ref']:c for c in ctx['entities']}
    hand=own['hand']
    field=own['field']
    if own.get('handCount')!=len(hand):return None
    # Reject opaque states. Never infer a specific carving from hand position.
    refs=hand+field+enemy['field']+[own['hero'],enemy['hero']]
    if any(not ents.get(r,{}).get('id') for r in refs):return None
    if not any(ents[r]['id'] in (BASHANA,TREE) for r in hand+field):return None
    move=moves[pick]
    src=ents.get(move.get('source'),{}).get('id')
    passing=move.get('kind')=='end_turn'
    if not passing and not (move.get('kind')=='play' and src in (DREAM,TREE,BASHANA)):
        return None
    def body(p):
        return [ents[r]for r in p['field'] if ents[r].get('type')=='MINION'
                and not ents[r].get('dormant') and (ents[r].get('health') or 0)>0]
    def stat(cs,key):
        return sum(max(0,c.get(key) or 0) for c in cs)
    ours,theirs=body(own),body(enemy)
    def life(p):return stat([ents[p['hero']]],'health')+stat([ents[p['hero']]],'armor')
    # Preserve the caller's attacks/finishers. Never auto-pass instead of hitting.
    allowed=[(i,x)for i,x in enumerate(moves)if mask[i]]
    attacks=[m for _,m in allowed if m['kind']=='attack']
    if any(m.get('target')==enemy['hero'] for m in attacks):return None
    plays=[(i,m,ents[m['source']])for i,m in allowed
           if m['kind']=='play' and m.get('source') in hand]
    def get(cid,target=None,carve=None):
        for i,m,c in plays:
            if c['id']!=cid or m.get('target')!=target:continue
            if carve and c.get('carvedSpellId')!=carve:continue
            return i,c
        return None,None
    def offer(index,reason):
        if index is None or pick==index:return None
        current=moves[pick];proposal=moves[index]
        if all(current.get(k)==proposal.get(k)for k in ('kind','source','target','branch')):return None
        return index,reason
    def lab(c):return c and c.get('treantRule')==LAB
    def active(cs):return [c for c in cs if not c.get('frozen')]
    def damage(cs):return sum((c.get('atk')or 0)*(4 if c.get('megaWindfury') else 2 if c.get('windfury')else 1)for c in active(cs))
    # A board-pressure heuristic only. No belief about enemy hand or random effects.
    power=damage(theirs)
    friendly=damage(ours)
    hostile=power+max(0,ents.get(enemy.get('weapon'),{}).get('atk') or 0)
    danger=hostile>=life(own) and power>0
    behind=(power>=7 and power>=friendly+4 and stat(theirs,'health')>=stat(ours,'health')+3)
    wipe=bool(theirs) and (behind or danger and power>friendly)
    boss,bcard=get(BASHANA)
    storm,scard=get(TREE,carve=TYPHOON)
    if wipe and (passing or src==TREE):
        if storm is not None:return offer(storm,'treant_visible_typhoon')
        # Only the opt-in build has a tested single-slot rule. Require the
        # actual follow-up to be affordable and a free slot after Bashana.
        if (passing and lab(bcard) and len(hand)==10 and len(field)<=5
            and own['mana']>=(bcard.get('cost') or 0)+1):
            return offer(boss,'treant_full_hand_setup')
    if danger or behind:return None
    # Do not bounce a defensive body, spend a needed attack or override a
    # removal target. A silenced tree no longer retains a spell.
    if passing or (src==DREAM and move.get('target') in field):
        for c in ours:
            if (c['id']!=TREE or not lab(c) or c.get('carvedSpellId')!=SHALADRASSIL
                or c.get('silenced') or c.get('taunt') or c.get('reborn')
                or c.get('shield') or c.get('effects') or (c.get('atk') or 0)>2
                or any(m.get('source')==c['ref'] for m in attacks)):continue
            bounce,_=get(DREAM,target=c['ref'])
            if bounce is not None and (not theirs or friendly>=power+2 and life(own)>hostile+5):
                return offer(bounce,'treant_recover_shaladrassil')
    if not passing or attacks:return None
    shala,_=get(TREE,carve=SHALADRASSIL)
    # Replaying spends one hand slot and adds five randomly ordered dreams.
    # Allow room for the next draw and avoid forcing a fourth/fifth overflow.
    if shala is not None and len(hand)<=5:
        return offer(shala,'treant_refill_dreams')
    if (boss is not None and len(hand)<=7 and len(field)<=3
        and life(own)>hostile+3):
        return offer(boss,'treant_develop_board')
    # Unknown carvings might clear both boards or start an unpriced choice.
    # Let the model pick those on v2; no inference from hand position.
    return None
