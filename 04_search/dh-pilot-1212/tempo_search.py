"""Fixed two-action diagnostic, for r302. load_pilot() sets the runtime path.
All scoring and ordering consume only the actor-relative projection.
"""
from __future__ import annotations
import collections, hashlib, json, sqlite3
from functools import lru_cache
from time import perf_counter
from pilot_entry import RUNTIME, VERSION

COEFF = {'atk':2,'hp':1,'body':1,'own_hero':0.75,'enemy_hero':-1,'hand':1.5,'sigil':5}
MAX_SECOND = 64

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def public(bridge,state):
    from ai_contract import EngineSession
    if state['ruleset'] != VERSION:
        raise ValueError('wrong ruleset')
    obs=EngineSession(bridge).observe(snapshot=state)
    miss=obs['turn_layer']['context_limitations']
    if miss:
        raise ValueError(f'incomplete visible state: {miss}')
    inp=obs['input']
    # Remove nonpublic metadata even on our own cards. Do not use raw engine entities to break ties.
    for c in inp['context']['entities']:
        for k in ['effects','assembleRecipe','illusionStatus']:
            c.pop(k,None)
    return inp

def panels(ctx):
    cards={x['ref']:x for x in ctx['entities']}
    players={p['side']:p for p in ctx['players']}
    boards={s:[cards[i] for i in p['field']] for s,p in players.items()}
    return cards,players,boards

def score(ctx):
    cards,p,b=panels(ctx)
    def value(side):
        return sum(COEFF['atk']*m['atk']+m['health']+COEFF['body'] for m in b[side]
                   if m['type']=='MINION' and not m.get('dormant'))
    def life(side):
        h=cards[p[side]['hero']]
        return h['health']+(h.get('armor') or 0)
    sigils=sum(h.get('kind')=='play' and h.get('card')=='CATA_528' and h['turn']==ctx['turn']
               and h['side']=='self' for h in ctx['history'])
    terms={'board':value('self')-value('opponent'),
           'hero':COEFF['own_hero']*life('self')+COEFF['enemy_hero']*life('opponent'),
           'hand':COEFF['hand']*p['self']['handCount'],
           'delayed':COEFF['sigil']*min(sigils,max(0,7-len(b['self'])))}
    return sum(terms.values()),terms

def eligible(inp):
    ctx=inp['context']
    if ctx['phase']!='action' or ctx['activeSide']!='self' or not 2 <= (ctx['turn']+1)//2 <= 4:
        return False
    _,_,b=panels(ctx)
    return (any(c['type']=='MINION' and not c.get('dormant') for c in b['opponent'])
            and sum(a['kind']!='end_turn' for a in inp['legal_actions'])>=2)

@lru_cache(maxsize=1)
def textdb():
    path=RUNTIME/'data/catalog.sqlite'
    return sqlite3.connect(path.as_uri()+'?immutable=1&mode=ro',uri=True)

@lru_cache(maxsize=512)
def cn(cardid):
    if not cardid:return ''
    r=textdb().execute('SELECT data FROM cards WHERE id=?',(cardid,)).fetchone()
    return json.loads(r[0]).get('name') if r else ''

def describe(inp,a):
    cards={c['ref']:c for c in inp['context']['entities']}
    def obj(ref):
        c=cards.get(ref,{})
        if not c:return ''
        if c['zone']=='hero':return '己方英雄' if c['owner']=='self' else '对方英雄'
        pref={'self':'己方','opponent':'对方'}[c['owner']]
        n=c.get('position')
        loc=('手牌' if c['zone']=='hand' else pref+'场上')+str(n+1)+'·' if n is not None else ''
        return loc+(cn(c['id']) or c.get('name') or c['id'])
    if a['kind']=='hero_power':return '使用英雄技能'+(' → '+obj(a['target']) if a['target'] else '')
    if a['kind']=='end_turn':return '结束回合'
    verb={'attack':'攻击','play':'打出','trade':'交易','activate':'使用','prepare':'预备'}.get(a['kind'],a['kind'])
    t=(verb+' '+obj(a['source'])) if a['kind']!='attack' else (obj(a['source'])+' 攻击')
    if a.get('branch'):t+='（'+(cn(a['branch']) or str(a['branch']))+'）'
    if a['target']:t+=' → '+obj(a['target'])
    if a.get('placement') is not None:t+=f"（从左第{a['placement']+1}位）"
    return t

def evaluate(bridge,state):
    """Collect all immediate actions, then rotate through their legal continuations."""
    t=perf_counter()
    inp=public(bridge,state)
    ctx=inp['context']
    assert ctx['phase']=='action' and ctx['activeSide']=='self'
    root_score,root_terms=score(ctx)
    root_digest=digest(inp)
    if digest(public(bridge,bridge.send({'command':'ai_state'})))!=root_digest:
        raise ValueError('root no longer current')
    before=digest(bridge.send({'command':'ai_state'}))
    paths=[]; second=collections.deque()
    def probe(path,parent,previous=None):
        a=parent['legal_actions'][path[-1]]
        rec=dict(path=path,keys=(previous['keys'] if previous else [])+[a['key']],
                 labels=(previous['labels'] if previous else [])+[describe(parent,a)],
                 action=a)
        paths.append(rec)
        reply=bridge.send({'command':'ai_turn_preview','revision':state['revision'],'path':path,'randomChoices':[]})
        status=reply['status']
        rec['status']=status
        if status in ('win','self_loss','tie'):
            rec.update(value={'win':1000000,'self_loss':-1000000,'tie':0}[status],terms=None)
            return
        if status=='ended':
            # No opponent-turn observation, including its initial draw, reaches scoring.
            leaf=parent['context']
        elif status=='progress':
            raw=reply['state']
            if raw.get('current')!=state['current'] or raw['turn']!=state['turn']:
                rec['unknown']='crossed_turn';return
            if raw.get('choice') or any(a['kind']=='choice' for a in raw['actions']):
                rec['unknown']='choice_pending';return
            try:child=public(bridge,raw)
            except ValueError:
                rec['unknown']='missing_public_view';return
            leaf=child['context']
            if leaf['activeSide']!='self' or not child['legal_actions']:
                rec['unknown']='pending_resolution';return
            if len(path)==1:
                ordered=sorted(range(len(child['legal_actions'])),key=lambda i:child['legal_actions'][i]['key'])
                second.append((rec,child,collections.deque(ordered)))
        else:
            rec['unknown']=reply.get('reason') or status
            if status=='chance':rec['bound']=reply.get('bound')
            return
        total,terms=score(leaf)
        rec.update(value=total-root_score,terms={k:terms[k]-root_terms[k] for k in terms})
        if status=='progress':
            rec['next_visible']=digest(child)
    ordered=sorted(range(len(inp['legal_actions'])),key=lambda i:inp['legal_actions'][i]['key'])
    for i in ordered:probe([i],inp)
    first=paths.copy()
    time1=perf_counter()
    for _ in range(MAX_SECOND):
        if not second:break
        prev,child,idxs=second.popleft()
        probe(prev['path']+[idxs.popleft()],child,prev)
        if idxs:second.append((prev,child,idxs))
    leftover=sum(len(q) for _,_,q in second)
    if before!=digest(bridge.send({'command':'ai_state'})):
        raise RuntimeError('authoritative state mutated by preview')
    def winner(pool):
        valid=[p for p in pool if 'value' in p]
        if not valid:return None
        return min(valid,key=lambda p:(-p['value'],p['keys'][0],len(p['keys']),p['keys'][-1]))
    b=winner(first);c=winner(paths)
    reasons=[dict(collections.Counter(p['unknown'] for p in paths if 'unknown' in p and len(p['path'])==level))
             for level in (1,2)]
    nknown=sum('value' in x for x in first)
    # End-turn effects are not priced by the pre-handoff snapshot.
    _,_,boards=panels(ctx)
    omitted_end=any('end of your turn' in (m.get('text') or '').lower() and not m.get('silenced')
                    for m in boards['self'])
    complete=not any(reasons) and not leftover and not omitted_end
    row=dict(root_key=root_digest,base_terms=root_terms,paths=paths,B=b,C=c,
             known=nknown,first_count=len(first),second_count=len(paths)-len(first),
             reasons=reasons,not_evaluated=leftover,omitted_end=omitted_end,
             complete=complete,comparable=nknown>=2,unchanged=True)
    row['audit_key']=digest(row)
    row['ms']=round((perf_counter()-t)*1000,2)
    row['first_ms']=round((time1-t)*1000,2)
    return row
