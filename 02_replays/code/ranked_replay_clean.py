"""Use observed replay outcomes and the two SoloStone tools to remove bad turns."""
from collections import Counter, defaultdict
from pathlib import Path
import json

from lethal_replay import prepare
from ranked_replay_sources import LOCAL, read


def decision_turn(row):
    m = row['meta']
    return m.get('observation_epoch', 0), m['turn']


def observed_results(artifact):
    """Read only public result tags for labels, never for simulation inputs."""
    entities, players, current, epoch, turn, game = {}, {}, None, -1, 0, None
    last = {}
    outcomes = {}
    root = None
    depth = 0
    for event in artifact['events']:
        op = event['op']
        if op in ('create_game', 'reset_game'):
            epoch += 1
            game = event['game']['entity']
            turn = int(event['game']['tags'].get('20', 0))
            players = {p['entity']: p['playerId'] for p in event['players']}
            entities = {p['entity']: dict(p['tags']) for p in event['players']}
            current = next((p for p in players if entities[p].get('23')==1),None)
        elif op in ('full_entity','show_entity','change_entity'):
            entities.setdefault(event['entity'],{}).update(event.get('tags',{}))
        elif op=='block_start':
            if depth==0:
                root = (event['blockType'], current)
            depth += 1
        elif op=='block_end':
            depth = max(0, depth-1)
            if depth==0:
                root = None
        elif op=='tag_change' and not event.get('definitionChange'):
            e, tag, value = event['entity'], event['tag'], event['value']
            entities.setdefault(e,{})[str(tag)] = value
            if e==game and tag==20:
                turn=value
            if e in players and tag==23 and value==1:
                current=e
            if e in players and tag==17 and value in (4,5,6,8):
                hero=entities.get(entities[e].get('27'),{})
                health=hero['45']-hero.get('44',0) if '45' in hero else None
                outcomes[(epoch,players[e])] = {'turn':turn,'result':value,'health':health,
                    'self_action': bool(root and root[0] in (1,7,13) and root[1]==e and current==e),
                    'current':players.get(current), 'event':event['index']}
        last[epoch]=max(turn,last.get(epoch,0))
    return last,outcomes


def comparable(position, context, owner, aliases):
    if position['turn']!=context['turn'] or position['current']!=position['turnOwner'] or position['current']!=owner:
        return False
    cards={c['ref']:c for c in context['entities']}
    actual=sorted(position['players'],key=lambda p:p['entity']!=owner)
    def stats(c, field):
        keys=('health','armor') if field=='hero' else (
            ('id','atk','durability') if field=='weapon' else
            ('id','durability') if c.get('type')=='LOCATION' else
            ('id','atk','health','taunt','frozen','shield','dormant','exhausted','windfury','rush','charge','attacksThisTurn'))
        return tuple(aliases.get(c.get(k),c.get(k)) if k=='id' else c.get(k) for k in keys) if c else None
    for raw,recorded in zip(actual,context['players']):
        if any(raw.get(k)!=recorded.get(k) for k in ('mana','maxMana','deck','handCount','secretCount')):
            return False
        for field in ('hero','weapon'):
            if stats(raw[field],field)!=stats(cards.get(recorded[field]),field):
                return False
        for field in ('field','hand'):
            if field=='hand' and raw['entity']!=owner:
                continue
            values=(lambda c:stats(c,'field')) if field=='field' else (lambda c:(aliases.get(c.get('id'),c.get('id')),c.get('cost')))
            if [values(c) for c in raw[field] if c]!=[values(cards[k]) for k in recorded[field]]:
                return False
    return True


def clean(game, bridge, aliases, max_ms, *, verified_rows=None, checkpoints=None):
    rid=game['replay_id']
    artifact=read(LOCAL/'replays'/f'{rid}.ssr.json')
    last,outcomes=observed_results(artifact)
    turns=defaultdict(list)
    owner=artifact['source']['decisionPlayerId']
    source_path=Path(game['samples_path'])
    if verified_rows is None:
        with source_path.open(encoding='utf-8') as f:
            verified_rows=[json.loads(line) for line in f]
    for row in verified_rows:
        ctx=row['input']['context']
        if ctx['phase']!='mulligan' and ctx['activeSide']=='self':
            turns[decision_turn(row)].append(row)
    rejected=[]
    audit=Counter()
    for (epoch,turn), rows in sorted(turns.items()):
        result=outcomes.get((epoch,owner),{})
        opponents=[s for (ep,p),s in outcomes.items() if ep==epoch and p!=owner]
        enemy_won_here=any(o['result']==4 and o['turn']==turn for o in opponents)
        self_lost_here=result.get('result')==5 and result.get('turn')==turn
        if (self_lost_here and enemy_won_here and result.get('current')==owner
            and result['health'] is not None and result['health']<=0
            and (result.get('self_action') or any(row['meta']['context_cutoff_event']<result['event'] for row in rows))):
            rejected.append({'epoch':epoch,'turn':turn,'reason':'recorded_self_lethal','event':result['event']})
            continue
        own_won_here=result.get('result')==4 and result['turn']==turn
        full_turn=last.get(epoch,0)>turn or self_lost_here
        ordered=sorted(rows,key=lambda r:r['meta']['context_cutoff_event'])
        actions=[row for row in ordered if row['input']['context']['phase']=='action']
        ends=[row for row in actions if row['input']['legal_actions'][row['target']['action_index']]['kind']=='end_turn']
        checks={}
        if full_turn and actions and not own_won_here:
            checks[actions[0]['meta']['decision_id']] = (actions[0],True)
        if ends and not own_won_here:
            checks[ends[-1]['meta']['decision_id']] = (ends[-1],full_turn)
        for row,check_lethal in checks.values():
            meta=row['meta']; ev=meta['context_cutoff_event']
            if checkpoints is None:
                cp_path=source_path.parent/meta['checkpoint'] if meta.get('checkpoint') else None
                checkpoint=read(cp_path) if cp_path and cp_path.exists() else None
            else:
                checkpoint=checkpoints.get(ev)
            if checkpoint is None:
                audit['no_checkpoint']+=1
                continue
            cp=prepare(checkpoint,artifact,game['recorded_deck'],ev,owner,aliases)
            try:
                state=bridge.send({'command':'ai_restore','checkpoint':cp,'seed':1122})
                native_owner=cp['players'].get(str(owner),cp['players'].get(owner))
                entity=state['restore']['entityMap'].get(str(native_owner),native_owner)
                if not comparable(state,row['input']['context'],entity,aliases):
                    audit['state_mismatch']+=1
                    continue
                if check_lethal:
                    result=bridge.send({'command':'ai_lethal','liveTurn':True,
                        'burnMageTurn':game['class_name']=='mage','knownRemainingDeck':False,
                        'maxMs':max_ms,'maxNodes':80,'maxDepth':12,'maxChance':12})
                    audit['lethal:'+result['status']]+=1
                    if result['status']=='model_certain_lethal':
                        rejected.append({'epoch':epoch,'turn':turn,'reason':'missed_certain_lethal','event':ev,'proof':result['policy']})
                        break
                if ends and row is ends[-1]:
                    end=[i for i,a in enumerate(state['actions']) if a['player']==entity and a['kind']=='end']
                    if len(end)!=1:
                        audit['guard:no_unique_end']+=1
                        continue
                    guard=bridge.send({'command':'ai_guard','revision':state['revision'],'path':end})
                    audit['guard:'+guard['status']+':'+guard.get('reason',guard.get('threat',{}).get('status',''))]+=1
                    if guard['status']=='self_loss':
                        rejected.append({'epoch':epoch,'turn':turn,'reason':'self_lethal_on_end','event':ev})
                        break
                    if guard.get('threat',{}).get('status')=='model_certain_lethal':
                        rejected.append({'epoch':epoch,'turn':turn,'reason':'public_next_turn_lethal','event':ev,'proof':guard['threat']['policy']})
                        break
            except (KeyError,ValueError,RuntimeError) as e:
                audit['probe_error:'+type(e).__name__]+=1
    return {'rejected':rejected,'coverage':dict(audit),'turns':len(turns)}
