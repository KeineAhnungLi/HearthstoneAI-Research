"""Cross-turn verification fixtures. Contains later reveals; NEVER training/search input."""
import copy
import json
from pathlib import Path
from lethal_replay import ROOT, bridge, SupportDirectory
from replay_training import Observation
from replay_engine import semantic
from replay_sequence_check import compare
from ai_contract import canonical_engine_action

CASES = {
    'warrior_opening': ('b6807d2e4db059dc48b7778e26445c18',315,904),
    'warrior_location_ducks': ('b6807d2e4db059dc48b7778e26445c18',1486,2120),
    'warrior_weapon_damage': ('b6807d2e4db059dc48b7778e26445c18',3829,4422),
    'warrior_next_owner_reset': ('b6807d2e4db059dc48b7778e26445c18',4539,4678),
    'prepare_and_draw': ('e0cdc8fb416d84b41aa31a3b2565dd71',659,1428),
    'ritual_and_combat': ('e0cdc8fb416d84b41aa31a3b2565dd71',1559,2486),
    'ritual_midclock': ('e0cdc8fb416d84b41aa31a3b2565dd71',2083,2486),
    'ritual_completed_checkpoint': ('e0cdc8fb416d84b41aa31a3b2565dd71',2326,2486),
    'post_random_deathrattle': ('771dad8cdd88ea789e619e99cb267973',5286,5562),
    'thaw_and_spell_lock': ('771dad8cdd88ea789e619e99cb267973',4802,5562),
    'slime_end_triggers': ('771dad8cdd88ea789e619e99cb267973',5876,6206),
    'late_combat_and_choices': ('771dad8cdd88ea789e619e99cb267973',6206,7351),
    'late_frozen_combat': ('771dad8cdd88ea789e619e99cb267973',6384,7036),
    'terminal_end_chain': ('771dad8cdd88ea789e619e99cb267973',7221,7351),
    'late_damage_and_freeze': ('771dad8cdd88ea789e619e99cb267973',6591,7036),
    'early_turn_chain': ('771dad8cdd88ea789e619e99cb267973',836,1338),
    'slime_execution_and_next_turn': ('771dad8cdd88ea789e619e99cb267973',3045,3655),
    'priest_prepare_return': ('771dad8cdd88ea789e619e99cb267973',3793,3988),
    'ritual_rush_combat': ('771dad8cdd88ea789e619e99cb267973',1117,1857),
    'visible_prepare_dedup': ('e0cdc8fb416d84b41aa31a3b2565dd71',1046,1110),
    'rush_attacks_and_end': ('771dad8cdd88ea789e619e99cb267973',1338,1857),
    'rush_attacks_after_choice': ('771dad8cdd88ea789e619e99cb267973',1409,1857),
}


def timeline(artifact, start, end, support):
    obs=Observation(artifact);actions=[];draws=[];reveals={};frame=None
    effect_stack=[]
    block_starts=[]
    cast_on_draw_depths=set()
    last_draw_packets = {}
    events = artifact['events']
    for position, row in enumerate(events):
        if row['index']>end:break
        eid=row.get('entity',0)
        if row.get('cardId') and row['op'] in ('full_entity','show_entity'):
            reveals.setdefault(eid,{'cardId':row['cardId'],'evidence_event':row['index']})
        previous_zone=obs.tag(eid,49);previous_owner=obs.tag(eid,50)
        if row['op']=='block_start':
            effect_stack.append(row['source'])
            block_starts.append(row['index'])
            if row['blockType']==5 and row.get('triggerKeyword')==1077:
                cast_on_draw_depths.add(len(effect_stack))
        if row['op']=='block_start' and obs.depth==0 and row['blockType'] in (1,7,13) and start<=row['index']<end:
            frame={'event':row['index'],'pre':row['index']-1,'turn':obs.tag(obs.game,20),'player':obs.current(),
                   'source':row['source'],'target':row.get('target') or None,'block':row['blockType'],
                   'source_type':obs.kind(row['source']),'source_zone':obs.tag(row['source'],49),
                   'placement':None,'branch':row.get('subOption',-1)}
            origin = obs.entities.get(row['source'], {})
            if not origin.get('hidden', True):
                frame['opening_card'] = origin.get('cardId')
            if row['blockType'] == 7 and obs.pending_clock_retry == row['source']:
                frame['unconfirmed_rewind_replay'] = True
        if frame and row['op']=='tag_change' and eid==frame['source']:
            if frame['block']==13 and row['tag']==4459 and row['value']>0:
                frame['deck_action']='prepare'
            if frame['block']==13 and row['tag']==49 and row['value']==2 and previous_zone==3:
                frame.setdefault('deck_action','trade')
            if row['tag']==267 and row['value']:frame['target']=row['value']
            if row['tag']==263 and row['value']>0 and frame['placement'] is None:frame['placement']=row['value']-1
        if frame and frame['block']==7 and obs.depth==1 and eid==frame['source']:
            if (row['op']=='show_entity' and row.get('cardId') and row['tags'].get('50')==frame['player']
                    and not frame.get('transformed_during_play')):
                frame.setdefault('played_definition', row['cardId'])
        if frame and row['op'] == 'change_entity' and eid == frame['source']:
            frame['transformed_during_play'] = True
        if row['op']=='tag_change' and eid==obs.game and row['tag']==19 and row['value']==12 and obs.depth==0 and start<=row['index']<end:
            actions.append({'event':row['index'],'pre':row['index']-1,'turn':obs.tag(obs.game,20),'player':obs.current(),
                            'action':{'kind':'end_turn'},'name':'结束回合'})
        obs.apply(row)
        zone=obs.tag(eid,49)
        if (row['op']=='show_entity' and previous_zone==2 and zone==4 and start<=row['index']<end
                and row['tags'].get('50')==previous_owner):
            source=row['tags'].get('2747')
            if (source and source==row['tags'].get('18') and source in effect_stack
                    and obs.entities.get(source,{}).get('cardId')=='CORE_ICC_407'
                    and obs.tag(source,50)==3-previous_owner):
                # This receipt identifies the removed top entity before the next draw.
                draws.append(dict(entity=eid,owner=previous_owner,event=row['index'],
                                  mode='top_removal',source=source))
        if row['op']=='tag_change' and row['tag']==2166 and eid in obs.players.values():
            last_draw_packets[eid] = (row['value'], row['index'], tuple(effect_stack), tuple(block_starts))
        owner_entity = obs.players.get(previous_owner)
        draw_receipt = last_draw_packets.get(owner_entity)
        overdraw_confirmation = None
        if (row['op']=='show_entity' and previous_zone==2 and zone==4 and draw_receipt
                and draw_receipt[0]==eid and draw_receipt[3]==tuple(block_starts)
                and effect_stack):
            # Overdraw triggers can publish a nested block between LAST_DRAWN
            # and the physical reveal. The following counter can be separated
            # from the reveal by attachment or card-definition packets.
            for packet in events[position+1:position+9]:
                if (packet['index']>=end or packet['op'] in ('block_start','block_end','reset_game')
                        or (packet.get('tag')==2166 and packet.get('entity')==owner_entity)
                        or (packet['op'] in ('show_entity','tag_change')
                            and packet.get('entity')!=eid and obs.tag(packet.get('entity'),49)==2)):
                    break
                if packet.get('tag')==1709 and packet.get('entity')==owner_entity:
                    if packet['value']==obs.tag(owner_entity,1709)+1:
                        overdraw_confirmation = packet['index']
                    break
        delayed_burn = overdraw_confirmation is not None
        burned = (previous_zone==2 and zone==4 and draw_receipt is not None
                  and draw_receipt[0]==eid and (0<row['index']-draw_receipt[1]<=12 or delayed_burn)
                  and draw_receipt[2]==tuple(effect_stack) and obs.tag(eid,50)==previous_owner)
        if eid and previous_zone!=zone and row['index']>=start and (
                (previous_zone,zone) in ((2,3),(2,6),(6,3)) or burned):
            active={obs.entities.get(source,{}).get('cardId') for source in effect_stack}
            if previous_zone==2:
                drawer=next((src for src in reversed(effect_stack)
                             if obs.entities.get(src,{}).get('cardId') in
                             {'BE_EVENT_100','BE_EVENT_101','TIME_875t1','TIME_750','TLC_432','WW_425',
                              'EDR_485','EDR_251','TIME_020t1','TIME_005t1','RLK_708','BE_801',
                              'BE_208','DINO_411','JAIL_866','FIR_929','TLC_226','EDR_256'}),None)
                recipe=obs.entities[drawer].get('cardId') if drawer is not None else None
                if recipe=='RLK_708' or recipe=='TIME_750' and obs.tag(drawer,50)!=previous_owner:
                    drawer,recipe=None,None
                if recipe in ('BE_208','DINO_411','JAIL_866','FIR_929','TLC_226') and (cast_on_draw_depths or obs.tag(drawer,50)!=previous_owner):
                    drawer,recipe=None,None
                if recipe=='EDR_256' and (
                    cast_on_draw_depths or drawer!=effect_stack[-1] or obs.tag(drawer,50)!=previous_owner
                    or not draw_receipt or draw_receipt[0]!=eid
                    or not 0<row['index']-draw_receipt[1]<=12
                    or draw_receipt[2]!=tuple(effect_stack)):
                    drawer,recipe=None,None
                if (recipe is None and frame and frame['source'] in effect_stack
                        and frame['source_zone']==1 and frame['branch']==3
                        and obs.entities.get(frame['source'],{}).get('cardId')=='BE_009'):
                    # Cards that cast when drawn issue their ordinary replacement inside a separate trigger.
                    if not cast_on_draw_depths:
                        drawer,recipe=frame['source'],'BE_009t4'
                # Keep Dragonscale's recorded physical order for earlier
                # checkpoint fixtures; its own resolution can still use the
                # typed draw evidence when a slot has no visible definition.
                mode='filtered' if recipe and recipe!='EDR_251' else 'ordinary'
                if zone==3 or 'JAIL_719' not in active:
                    fresh_draw_tag = obs.players.get(previous_owner)
                    exact = (obs.tag(fresh_draw_tag,2166)==eid and obs.tag(eid,50)==previous_owner)
                    draws.append(dict(entity=eid,owner=previous_owner,event=row['index'],mode=mode,
                                      recipe=recipe,source=drawer,exact_last_drawn=exact)
                                 | ({'same_block_receipt': True} if draw_receipt and
                                     draw_receipt[0]==eid and (0<row['index']-draw_receipt[1]<=12 or delayed_burn)
                                     and draw_receipt[2]==tuple(effect_stack) else {})
                                 | ({'delayed_overdraw_receipt': {
                                     'last_drawn': draw_receipt[1], 'scope': block_starts[-1],
                                     'counter': overdraw_confirmation}}
                                     if burned and delayed_burn and row['index']-draw_receipt[1]>12 else {})
                                 | ({'burned': True} if burned else {}))
            elif 'JAIL_719e2' in active:
                draws.append(dict(entity=eid,owner=previous_owner,event=row['index'],mode='void_return'))
        if row['op']=='block_end' and effect_stack:
            cast_on_draw_depths.discard(len(effect_stack))
            effect_stack.pop()
            block_starts.pop()
        if row['op']=='reset_game':
            effect_stack.clear()
            block_starts.clear()
            cast_on_draw_depths.clear()
            last_draw_packets.clear()
        if frame and row['op']=='block_end' and obs.depth==0:
            cid=obs.entities.get(frame['source'],{}).get('cardId','');definition=support.cards.get(cid,{})
            typ=frame['source_type'] or obs.kind(frame['source'])
            kind='attack' if frame['block']==1 else frame.get('deck_action','prepare') if frame['block']==13 else 'hero_power' if typ==10 else 'activate' if typ==39 and frame['source_zone']==1 else 'play'
            played_definition = frame.pop('played_definition', None)
            opening_card = frame.pop('opening_card', None)
            if kind == 'play':
                # A visible hand card can transform during its own resolution.
                # For a hidden source, the direct play reveal is the first proof.
                cid = opening_card or played_definition or ('' if frame.get('transformed_during_play') else cid)
                definition = support.cards.get(cid, {})
            frame['name']=definition.get('name',cid)
            frame['cardId']=cid
            if (kind=='play' and frame['branch']<0 and cid in ('JAIL_461','JAIL_455','CAP_004')
                    and obs.tag(frame['source'],49)==1 and obs.tag(frame['source'],50) in (1,2)):
                frame['branch']=int(obs.tag(frame['source'],50)!=frame['player'])
            frame['action']={'kind':kind,'source':frame['source'],'target':frame['target'],
                             'placement':frame['placement'] if kind=='play' and typ in (4,39) else None,
                             'branch':frame['branch'] if frame['branch']>=0 else None}
            frame['root_end']=row['index'];actions.append(frame);frame=None
    return sorted(actions,key=lambda a:a['event']),draws,reveals


def fixture(cp,draws,reveals):
    proof=[];unresolved=[]
    physical_void=set()
    returns=[d for d in draws if d.get('mode')=='void_return']
    for marker in cp['entities']:
        if marker.get('cardId')!='JAIL_719e2' or marker['tags'].get('49')!=1:
            continue
        retained=marker.get('retainedEntities')
        if retained is None:
            continue
        physical_void.update(retained)
        observed=list(dict.fromkeys(d['entity'] for d in returns if d['entity'] in retained))
        remaining=[eid for eid in retained if eid not in observed]
        marker['retainedEntities']=observed+remaining
    for e in cp['entities']:
        if (e['tags'].get('49') not in (2,3) and e['entity'] not in physical_void) or e['tags'].get('202')==6:continue
        if not e.get('hidden') and e.get('cardId'):continue
        found=reveals.get(e['entity'])
        cid=found['cardId'] if found else 'CS2_182'
        e['hidden']=True;e['imputedCardId']=cid
        if found:proof.append({'entity':e['entity'],**found})
        else:unresolved.append(e['entity'])
    # Generic draws use the top (last element). This fixture preserves the
    # observed sequence of physical deck entities, not a guessed official seed.
    for owner in (1,2):
        deck=[e for e in cp['entities'] if e['tags'].get('49')==2 and e['tags'].get('50')==owner and e['tags'].get('202')!=6]
        sequence=list(dict.fromkeys(d['entity'] for d in draws if d['owner']==owner
                                    and d.get('mode','ordinary') in ('ordinary','top_removal')))
        ids={e['entity'] for e in deck};sequence=[i for i in sequence if i in ids]
        order=[e['entity'] for e in deck if e['entity'] not in sequence]+list(reversed(sequence))
        for e in deck:e['tags']['263']=order.index(e['entity'])+1
    return {'contains_recorded_future':True,'training_eligible':False,'reveals':proof,
            'recorded_draws':draws,'unresolved_placeholder_entities':unresolved}


def run(case, output='local/cross-turn-1120'):
    rid,start,end=CASES[case];out=ROOT/output/case;out.mkdir(parents=True,exist_ok=True)
    artifact=json.loads((ROOT/'local/replays'/f'{rid}.ssr.json').read_text('utf8'));support=SupportDirectory()
    actions,draws,reveals=timeline(artifact,start,end,support)
    obs=Observation(artifact);cursor=0
    def advance(cut):
        nonlocal cursor
        while cursor<len(artifact['events']) and artifact['events'][cursor]['index']<=cut:
            obs.apply(artifact['events'][cursor]);cursor+=1
    advance(start);cp=obs.checkpoint();proof=fixture(cp,draws,reveals)
    deck=json.loads((ROOT/'local/replay-batch'/rid/'summary.json').read_text('utf8'))['recordedDeck']
    cp['initialDeckMembershipVerified']=sum(e.get('initialDeckOwner')==1 for e in cp['entities'])==sum(c['count'] for c in deck)
    cp['initialDeckMembershipPlayer']=1
    report={'case':case,'replay_id':rid,'start':start,'end':end,'restores':1,'fixture':proof,'steps':[]}
    aliases={}
    for base in ('GAME_005','CS2_101t'):
        for cid,c in support.cards.items():
            if all(c.get(k)==support.cards[base].get(k) for k in ('name','text','type','cost','attack','health')):aliases[cid]=base
    for e in cp['entities']:
        if e.get('cardId') in aliases:e['cardId']=aliases[e['cardId']]
        if e.get('imputedCardId') in aliases:e['imputedCardId']=aliases[e['imputedCardId']]
    for fact in cp.get('ruleHistory',{}).get('facts',[]):
        if fact.get('cardId') in aliases:fact['cardId']=aliases[fact['cardId']]
    mapping={e['entity']:e['entity'] for e in cp['entities']};b=bridge()
    try:
        state=b.send({'command':'ai_restore','checkpoint':cp,'seed':1119,'verificationFixture':True})
        report['restore']=state['restore']
        for entry in state['restore']['restored']:
            if ':hero_skin_alias:' in entry or ':hero_power_skin_alias:' in entry:
                eid,_,base=entry.split(':',2);aliases[next(e['cardId'] for e in cp['entities'] if e['entity']==int(eid))]=base
        if not state['restore']['ready']:report['status']='restore_limited';return report
        initial=compare(obs,state,1,mapping,aliases)
        if initial:report.update(status='initial_difference',differences=initial);return report
        for i,item in enumerate(actions):
            wanted=copy.deepcopy(item['action'])
            for k in ('source','target'):
                if wanted.get(k):wanted[k]=mapping.get(wanted[k],wanted[k])
            matches=[j for j,a in enumerate(state['actions']) if semantic(canonical_engine_action(a))==semantic(wanted)]
            row={k:item[k] for k in ('event','turn','player','name','action')};report['steps'].append(row)
            if not matches and item['action'].get('source') not in mapping and item.get('cardId'):
                # A generated opposing hand card was hidden until this play. Its
                # transport ID differs from our allocator; bind only a unique legal
                # card+action match at this boundary, never an arbitrary duplicate.
                candidates=[]
                for j,a in enumerate(state['actions']):
                    if a.get('card')!=aliases.get(item['cardId'],item['cardId']):continue
                    candidate=copy.deepcopy(wanted);candidate['source']=a.get('source')
                    if semantic(canonical_engine_action(a))==semantic(candidate):candidates.append(j)
                if len(candidates)==1:
                    matches=candidates;actual=state['actions'][matches[0]]['source']
                    mapping[item['action']['source']]=actual
                    row['source_binding']={'native':item['action']['source'],'engine':actual,'evidence':'unique_revealed_legal_action'}
            if len(matches)!=1:
                row.update(status='action_mapping_failed',available=state['actions']);report['status']=row['status'];break
            row['before_mana']=[p['mana'] for p in state['players']]
            state=b.send({'command':'act','revision':state['revision'],'index':matches[0]})
            cutoff=actions[i+1]['pre'] if i+1<len(actions) else end
            advance(cutoff)
            # Opponent choice packets are not public; resolve only an unambiguous
            # selected result that the same root action visibly created in hand/SECRET.
            resolved=[];consumed=set()
            recorded=[(ev['index'],obs.entities.get(eid,{}).get('cardId'))
                      for ev in artifact['events'] if item['event']<=ev['index']<=cutoff and ev['op']=='entities_chosen'
                      for eid in ev['control'].get('entities',[])]
            while state.get('choice') and len(resolved)<32:
                offered={c['id']:c for c in state['choice']['cards']}
                produced={e.get('cardId') for eid,e in obs.entities.items() if eid not in consumed and e.get('cardId') in offered
                          and obs.tag(eid,313)==item['action'].get('source') and obs.tag(eid,49) in (3,7)
                          and any(ev.get('entity')==eid and ev['op']=='full_entity' and item['event']<=ev['index']<=cutoff
                                  for ev in artifact['events'])}
                if recorded:
                    evidence,cid=recorded[0]
                    if cid not in offered:break
                    recorded.pop(0);reason='native_entities_chosen:'+str(evidence)
                else:
                    if len(produced)!=1:break
                    cid=produced.pop();reason='visible_result_of_recorded_root_action'
                option=offered[cid]['entity']
                picks=[j for j,a in enumerate(state['actions']) if a.get('option')==option]
                if len(picks)!=1:break
                resolved.append({'cardId':cid,'evidence':reason})
                consumed.update(eid for eid,e in obs.entities.items() if e.get('cardId')==cid and obs.tag(eid,313)==item['action'].get('source'))
                state=b.send({'command':'act','revision':state['revision'],'index':picks[0]})
            if resolved:row['recorded_choices']=resolved
            if state.get('choice'):
                # A paused choice is not a completed spell; do not misreport its
                # missing hand entries / after-cast triggers as engine damage bugs.
                row.update(status='choice_branch_boundary',after_event=cutoff,
                           recorded_pending_choices=recorded,
                           offered=[c['id'] for c in state['choice']['cards']])
                report['status']=row['status']
                (out/f'{item["event"]}-engine.json').write_text(json.dumps(state,ensure_ascii=False,indent=2),'utf8')
                break
            differences=compare(obs,state,1,mapping,aliases)
            if state['turn']!=obs.tag(obs.game,20):differences.append(['turn',obs.tag(obs.game,20),state['turn']])
            if state.get('turnOwner')!=obs.players.get(obs.current()):differences.append(['turnOwner',obs.players.get(obs.current()),state.get('turnOwner')])
            row.update(status='aligned' if not differences else 'difference',after_event=cutoff,differences=differences,
                       after_mana=[p['mana'] for p in state['players']],hero_health=[p['hero']['health'] for p in state['players']])
            (out/f'{item["event"]}-engine.json').write_text(json.dumps(state,ensure_ascii=False,indent=2),'utf8')
            if differences:report['status']='difference';break
        else:report['status']='segment_complete'
    except Exception as ex:report.update(status='error',error=str(ex))
    finally:
        b.close();(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
    return report


if __name__=='__main__':
    import sys
    for name in sys.argv[1:] or CASES:
        r=run(name);print(json.dumps({'case':name,'status':r['status'],'steps':len(r['steps']),
                                     'limits':r.get('restore',{}).get('limitations',[])}),flush=True)
