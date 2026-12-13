"""Run bounded SoloStone lethal search on existing visible replay checkpoints.

No future observations or recorded deck order enter the probability model.
Exports analysis only, never overwrites imitation labels or gameplay state.
"""
import argparse
from collections import Counter
import copy
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parent
sys.path.append(str(ROOT.parent))
import backend
from support_directory import SupportDirectory


def bridge():
    backend.DLL=ROOT/'local/lethal-build/Bridge.dll'
    return backend.Bridge()


def prepare(checkpoint, artifact, deck, cutoff, owner,aliases=None):
    from replay_rule_history import upgrade_checkpoint
    checkpoint=upgrade_checkpoint(checkpoint,artifact,cutoff)
    cp=copy.deepcopy(checkpoint);first={};changed=set();zones={};reentered=set();turn=0
    from replay_void import infer_own_void
    infer_own_void(cp,artifact,deck,owner,cutoff)
    for e in artifact['events']:
        if e['index']>cutoff:break
        if e.get('cardId') and e.get('entity'):
            if e['op']=='change_entity' and not (e['cardId'] in ('CATA_489','CATA_489t','CATA_489t2') and first.get(e['entity'])=='CATA_489'):
                changed.add(e['entity'])
            first.setdefault(e['entity'],'CATA_489' if e['cardId'] in ('CATA_489t','CATA_489t2') else e['cardId'])
        if e['op']=='tag_change':
            tag=str(e.get('tag'));value=e.get('value');eid=e.get('entity')
            if tag=='20' and eid==1:turn=value
            if tag=='49':
                if value==2 and zones.get(eid) not in (None,2) and turn>1:reentered.add(eid)
                zones[eid]=value
        elif e.get('entity') and '49' in e.get('tags',{}):zones[e['entity']]=e['tags']['49']
    initial=[e for e in cp['entities'] if e.get('initialDeckOwner')==owner]
    own_deck=[e for e in cp['entities'] if e['tags'].get('50')==owner and e['tags'].get('49')==2 and e['tags'].get('202')!=6]
    reasons=[];left=Counter({c['cardId']:c['count'] for c in deck})
    if len(initial)!=sum(left.values()):reasons.append('incomplete_initial_entity_roster')
    if any(e.get('initialDeckOwner')!=owner for e in own_deck):reasons.append('generated_or_stolen_deck_cards')
    if changed.intersection(e['entity'] for e in initial):reasons.append('initial_card_transformation')
    if reentered.intersection(e['entity'] for e in initial):reasons.append('deck_reentry_or_reordering')
    deck_ids={e['entity'] for e in own_deck}
    if any(e['tags'].get('40') in deck_ids and e['tags'].get('202')==6 and e['tags'].get('49') not in (4,5) for e in cp['entities']):
        reasons.append('deck_enchantment_assignment_unresolved')
    for e in initial:
        if e['entity'] in deck_ids:continue
        cid=first.get(e['entity']) or (e.get('imputedCardId') if e['tags'].get('49')==6 else None)
        if cid is None:reasons.append('unrevealed_spent_initial_card');continue
        left[cid]-=1
    if any(n<0 for n in left.values()) or sum(left.values())!=len(own_deck):reasons.append('remaining_multiset_mismatch')
    known=not reasons
    cp['initialDeckMembershipVerified']=len(initial)==sum(c['count'] for c in deck)
    cp['initialDeckMembershipPlayer']=owner
    pool=iter(sorted(cid for cid,n in left.items() for _ in range(max(0,n))))
    # Only synthetic placeholders enter hidden opponent zones. Any action that
    # changes those zones is explicitly unresolved by the searcher.
    for e in cp['entities']:
        t=e['tags']
        if t.get('202')==6:continue
        if t.get('49')==2 and t.get('50')==owner:
            e['hidden']=True;e['imputedCardId']=next(pool) if known else 'CS2_182'
            # Never preserve an actual unseen card's hidden stat tags/order.
            e['tags']={k:v for k,v in t.items() if k in ('49','50','53')};e['definitionTags']={}
        elif t.get('50')!=owner and t.get('49') in (2,3):
            e['hidden']=True;e['cardId']='';e['imputedCardId']='CS2_182';e['tags']={k:v for k,v in t.items() if k in ('49','50','53')};e['definitionTags']={}
        if e.get('cardId') in (aliases or {}):
            e['cardId']=aliases[e['cardId']]
    private_ids={e['entity'] for e in cp['entities'] if e['tags'].get('50')!=owner and e['tags'].get('49') in (2,3)}
    cp['entities']=[e for e in cp['entities'] if not (e['tags'].get('202')==6 and e['tags'].get('40') in private_ids)]
    for fact in cp.get('ruleHistory',{}).get('facts',[]):
        if fact.get('cardId') in (aliases or {}):fact['cardId']=aliases[fact['cardId']]
    cp['lethalEvidence']={'remainingDeckKnown':known,'remainingDeck':dict(+left) if known else None,'limitations':sorted(set(reasons)),
                          'voidPools':cp.get('voidEvidence',[]),
                          'prior':'uniform remaining multiset without replacement; no actual order or RNG'}
    return cp


def candidates(limit):
    index=json.loads((ROOT/'local/training-overnight-all-1119/standard-dataset-index.json').read_text('utf-8'))['replays']
    composition=json.loads((ROOT/'local/public-replays-overnight-1119/deck-composition.json').read_text('utf-8'))
    anchor=next(f for f in composition['families'] if f['anchor']=='5a9a08f21b53')['representative_cards']
    base=Counter({c['cardId']:c['count'] for c in anchor});selected=[]
    for r in index:
        if r['class_name']!='mage':continue
        summary=json.loads((ROOT/'local/replay-batch'/r['replay_id']/'summary.json').read_text('utf-8'))
        deck=summary['recordedDeck'];other=Counter({c['cardId']:c['count'] for c in deck})
        if sum((base&other).values())/max(sum(base.values()),sum(other.values()))<.8:continue
        turns={}
        for line in Path(r['samples_path']).read_text('utf-8').splitlines():
            s=json.loads(line);c=s['input']['context'];p,o=c['players']
            if c['phase']!='action' or c['activeSide']!='self' or p['mana']<3:continue
            enemy=next(e for e in c['entities'] if e['ref']==o['hero'])
            turns.setdefault(c['turn'],(s,enemy['health']+enemy.get('armor',0)))
        if turns:
            s,hp=min(turns.values(),key=lambda x:(x[1],-x[0]['input']['context']['players'][0]['mana']))
            selected.append((r,summary,s,hp))
    # One pre-action boundary per game; prioritize realistic lethal windows.
    selected.sort(key=lambda x:(x[3],-x[2]['input']['context']['players'][0]['mana'],x[0]['replay_id']))
    return selected[:limit]


def run(limit,ms,nodes,output,replay_id=None,chance=96):
    out=Path(output);out.mkdir(parents=True,exist_ok=True);b=bridge();results=[];start=time.monotonic()
    support=SupportDirectory();aliases={}
    for base in ('GAME_005','CS2_101t'):
        ref=support.cards[base]
        for cid,c in support.cards.items():
            if all(c.get(k)==ref.get(k) for k in ('name','text','type','cost','attack','health')):aliases[cid]=base
    try:
        selected=candidates(10000 if replay_id else limit)
        if replay_id:selected=[x for x in selected if x[0]['replay_id']==replay_id]
        for r,summary,s,hp in selected:
            meta=s['meta'];folder=Path(r['samples_path']).parent
            cp=json.loads((folder/meta['checkpoint']).read_text('utf-8'))
            artifact=json.loads((ROOT/'local/replays'/f"{r['replay_id']}.ssr.json").read_text('utf-8'))
            cp=prepare(cp,artifact,summary['recordedDeck'],meta['context_cutoff_event'],meta['player'],aliases)
            row=dict(replay_id=r['replay_id'],decision_id=meta['decision_id'],event=meta['context_cutoff_event'],turn=meta['turn'],
                     enemy_effective_health=hp,mana=s['input']['context']['players'][0]['mana'],evidence=cp['lethalEvidence'])
            try:
                state=b.send({'command':'ai_restore','checkpoint':cp,'seed':1119})
                row['restore']=state['restore']
                row['search']=b.send({'command':'ai_lethal','maxMs':ms,'maxNodes':nodes,'maxChance':chance,'knownRemainingDeck':cp['lethalEvidence']['remainingDeckKnown']})
            except (ValueError,RuntimeError) as exc:row['search']={'status':'error','reason':str(exc)}
            (out/(r['replay_id']+'.json')).write_text(json.dumps(row,ensure_ascii=False,indent=2),'utf-8')
            results.append(row)
            print(json.dumps({'processed':len(results),'status':row['search']['status'],'bounds':[row['search'].get('probabilityLower'),row['search'].get('probabilityUpper')]}),flush=True)
    finally:b.close()
    report=dict(solver_version='lethal-v1-handpos-fixed',budget={'milliseconds':ms,'nodes':nodes,'chance_branches_per_action':chance},attempted=len(results),statuses=dict(Counter(r['search']['status'] for r in results)),
                known_remaining_decks=sum(r['evidence']['remainingDeckKnown'] for r in results),
                elapsed_seconds=round(time.monotonic()-start,2),total_search_nodes=sum(r['search'].get('nodes',0) for r in results),
                replay_ids=[r['replay_id'] for r in results],
                limits=['Engine-model analysis, not certified official replay continuation.','Hidden opponent hands/decks use inert placeholders; unknown secrets block search.',
                        'One selected decision boundary per replay, not every turn.','Excluded historical cards and unexplored branches remain upper-bound mass.',
                        'Uniform draw prior is an explicit assumption, not actual future card order.'])
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8');return report


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--limit',type=int,default=30);p.add_argument('--ms',type=int,default=2000);p.add_argument('--nodes',type=int,default=1200)
    p.add_argument('--replay-id');p.add_argument('--chance',type=int,default=96)
    p.add_argument('--output',default=str(ROOT/'local/lethal-1119-final'));a=p.parse_args();print(json.dumps(run(a.limit,a.ms,a.nodes,a.output,a.replay_id,a.chance)))
