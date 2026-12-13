"""Small continuous replay checks: one restore per segment, never per action."""
import copy
import json
from pathlib import Path
from lethal_replay import ROOT, bridge, prepare, SupportDirectory
from replay_training import Observation
from replay_engine import semantic
from ai_contract import canonical_engine_action

RID = 'e0cdc8fb416d84b41aa31a3b2565dd71'


def compare(obs, state, owner, mapping, aliases, *, native_weapon_health=False, native_resources=False):
    diffs = []
    def same(path, a, b):
        if a != b: diffs.append([path, a, b])
    def card(a, b, path):
        if a is None or b is None:
            same(path, bool(a), bool(b)); return
        card_id = aliases.get(a['id'], a['id'])
        # The native metadata shell retains the Shaman hero's cosmetic identity.
        # Its health, armor, weapon and actual hero power are compared separately.
        if a['type']=='HERO' and a['id']=='HERO_02cd_meta' and b['id'] in ('HERO_02','HERO_02cd'):
            card_id = b['id']
        cosmetic_base = {
            'HERO_11be_necro': 'HERO_11be', 'HERO_11behp_necro': 'HERO_11behp',
            'HERO_08cc': 'HERO_08cb', 'HERO_10as': 'HERO_10am',
        }.get(a['id'])
        if cosmetic_base and b['id'] in (cosmetic_base, aliases.get(cosmetic_base)):
            card_id = b['id']
        size = obs.entities.get(a['entity'], {}).get('observedJadeSize')
        if size and a['id'].startswith('JAIL_504tt'):
            card_id = f'CFM_712_t{size:02d}'
        if b.get('verificationStormComponents') and obs.tag(a['entity'],781)==46119 and obs.tag(a['entity'],782)==14:
            recipe=[obs.tag(a['entity'],tag) for tag in (471,472)]
            creator=obs.entities.get(obs.tag(a['entity'],313),{})
            if recipe==b['verificationStormComponents'] and all(recipe) and creator.get('cardId')=='TLC_EVENT_400':
                card_id=b['id']
        same(path+'.id', card_id, b['id'])
        if a['entity'] in mapping: same(path+'.entity', mapping[a['entity']], b['entity'])
        # New engine and native entities have independent allocators. Bind only
        # after matching identity and ordered visible zone, never by future action.
        if card_id == b['id'] and a['entity'] not in mapping:
            mapping[a['entity']] = b['entity']
        keys = ['cost','atk','damage','armor','taunt','shield','frozen','dormant','spellpower','attacksThisTurn','objectiveRemaining']
        if '.hand.' in path:keys+=['prepared','preparing']
        if a['type'] in ('HERO','MINION'): keys += ['health','maxHealth']
        if a['type'] in ('WEAPON','LOCATION'): keys += ['durability']
        sleeper_bonus, effective_stats = 0, {}
        if a.get('dormant') and b.get('dormant'):
            attached = [row for row in obs.entities.values() if row.get('tags', {}).get('40') == a['entity']
                        and not row['hidden'] and row['tags'].get('49') not in (4,5)]
            timers = {row['tags'].get('313') for row in attached if row['cardId']=='JAIL_850e'}
            if any(row['cardId']=='JAIL_850e2' and row['tags'].get('313') in timers for row in attached):
                sleeper_bonus = 3
                cached = obs.entities[a['entity']].get('dormantCachedTags', {})
                if '47' in cached:
                    effective_stats['atk'] = cached['47']
                if '45' in cached:
                    effective_stats.update(maxHealth=cached['45'], health=cached['45']-a['damage'])
        for k in keys:
            if k in a:
                observed = effective_stats.get(k, a[k] + sleeper_bonus if k in ('atk','health','maxHealth') else a[k])
                if k=='durability' and a['type']=='WEAPON' and native_weapon_health:
                    tags = obs.entities[a['entity']]['tags']
                    if '187' not in tags and '45' in tags:
                        observed = tags['45'] - a['damage']
                if k=='attacksThisTurn' and a['id'] in ('BE_784','BE_013','BE_017','BE_009') and obs.tag(a['entity'],444)>0 \
                        and obs.entities[a['entity']].get('lastOldGodAbilityTurn')==obs.tag(obs.game,20):
                    observed=max(0,observed-1)
                if (k == 'cost' and '.publicObjectives.' in path and a['id'] == 'TTN_851'
                        and obs.tag(a['entity'], 48, None) == observed == b.get('verificationObjectivePaidCost')):
                    # The active native aura retains the price paid on play.
                    # The engine keeps the printed cost once its hand discount expires.
                    continue
                same(path+'.'+k, observed, b.get(k))
    for a,b in zip(obs.view(verify_hero_powers=True)['players'],state['players']):
        path=str(a['playerId'])
        if state.get('over'):
            outcome={2:'WON',3:'LOST',4:'WON',5:'LOST',6:'TIED'}.get(obs.tag(a['entity'],17))
            same(path+'.result',outcome,b.get('result'))
        for k in ['mana','maxMana','deck','handCount','overloadLocked','overloadPending']:
            if k in b:
                expected=a.get(k)
                if k=='mana' and native_resources:
                    expected=max(0,a['maxMana']+obs.tag(a['entity'],295)-obs.tag(a['entity'],25))
                same(path+'.'+k,expected,b[k])
        for k in ['hero','power','weapon']:card(a.get(k),b.get(k),path+'.'+k)
        if 'secondaryPower' in b:
            card(a.get('secondaryPower'),b.get('secondaryPower'),path+'.secondaryPower')
        # Public tasks/objectives share the secret zone but are visible to both sides.
        public=[c for c in a['secrets'] if c.get('id') and not c.get('secret')]
        actual=[c for c in b.get('secrets',[]) if not c.get('secret')]
        same(path+'.publicObjectives.count',len(public),len(actual))
        actual_by_id={c['entity']:c for c in actual}
        mapped_objectives=[mapping.get(c['entity']) for c in public]
        known={eid for eid in mapped_objectives if eid is not None}
        if (len(mapped_objectives)==len(actual) and known<=actual_by_id.keys()
                and len(known)==sum(eid is not None for eid in mapped_objectives)):
            new_objectives=iter(c for c in actual if c['entity'] not in known)
            actual=[actual_by_id[eid] if eid is not None else next(new_objectives) for eid in mapped_objectives]
        for i,(l,r) in enumerate(zip(public,actual)):card(l,r,path+'.publicObjectives.'+str(i))
        for zone in ['field'] + (['hand'] if a['playerId']==owner else []):
            left=[x for x in a[zone] if x];right=[x for x in b[zone] if x]
            same(path+'.'+zone+'.count',len(left),len(right))
            for i,(l,r) in enumerate(zip(left,right)):card(l,r,path+'.'+zone+'.'+str(i))
    return diffs


def run(starts=(573,1831,2486), output='local/sequence-check-1119', recorded_draws=False):
    out=ROOT/output;out.mkdir(exist_ok=True,parents=True)
    artifact=json.loads((ROOT/'local/replays'/f'{RID}.ssr.json').read_text('utf8'))
    tree=json.loads((ROOT/'local/training-overnight-all-1119'/RID/'decision-tree.json').read_text('utf8'))
    deck=json.loads((ROOT/'local/replay-batch'/RID/'summary.json').read_text('utf8'))['recordedDeck']
    support=SupportDirectory();aliases={}
    for base in ('GAME_005','CS2_101t'):
        for cid,c in support.cards.items():
            if all(c.get(k)==support.cards[base].get(k) for k in ('name','text','type','cost','attack','health')):aliases[cid]=base
    reports=[];b=bridge()
    try:
        for start in starts:
            first=next(n for n in tree['nodes'] if n['event']==start)
            nodes=[n for n in tree['nodes'] if n['event']>=start and n['turn']==first['turn'] and n['epoch']==first['epoch']]
            obs=Observation(artifact);cursor=0
            def advance(event):
                nonlocal cursor
                while cursor<len(artifact['events']) and artifact['events'][cursor]['index']<=event:
                    obs.apply(artifact['events'][cursor]);cursor+=1
            advance(start)
            cp=prepare(obs.checkpoint(),artifact,deck,start,first['player'],aliases)
            fixture=[]
            if recorded_draws:
                # Explicit diagnostic fixture, using later recorded observations.
                # These identities never go into prepare(), training or search.
                future=Observation(artifact)
                for ev in artifact['events']:
                    future.apply(ev)
                    if ev['index']>=2635:break
                deck_rows=[e for e in cp['entities'] if e['tags'].get('50')==first['player'] and e['tags'].get('49')==2 and e['tags'].get('202')!=6]
                for eid in (28,30):
                    expected=future.entities[eid]['cardId'];target=next(e for e in deck_rows if e['entity']==eid)
                    donor=next(e for e in deck_rows if e.get('imputedCardId')==expected)
                    donor['imputedCardId'],target['imputedCardId']=target['imputedCardId'],donor['imputedCardId']
                    fixture.append({'entity':eid,'cardId':expected,'evidence_event':2635})
            state=b.send({'command':'ai_restore','checkpoint':cp,'seed':1119})
            mapping={e['entity']:e['entity'] for e in cp['entities']}
            for entry in state['restore']['restored']:
                if ':hero_skin_alias:' in entry or ':hero_power_skin_alias:' in entry:
                    eid,kind,base=entry.split(':',2)
                    aliases[next(e['cardId'] for e in cp['entities'] if e['entity']==int(eid))]=base
            report={'start':start,'turn':first['turn'],'restore':state['restore'],'steps':[],'restores':1,'verification_fixture':fixture,'training_eligible':False}
            reports.append(report)
            if not state['restore']['ready']:report['status']='restore_limited';continue
            initial=compare(obs,state,first['player'],mapping,aliases)
            if initial:report.update(status='initial_difference',differences=initial);continue
            for index,node in enumerate(nodes):
                chosen=next((e['native_action'] for e in node['edges'] if e['selected']),None)
                if not chosen or chosen['kind']=='end_turn':report['status']='segment_complete_before_opponent_turn';break
                wanted=copy.deepcopy(chosen)
                for key in ('source','target'):
                    if wanted.get(key):wanted[key]=mapping.get(wanted[key],wanted[key])
                wanted['selected']=[mapping.get(x,x) for x in wanted.get('selected',[])]
                hits=[i for i,a in enumerate(state['actions']) if semantic(canonical_engine_action(a))==semantic(wanted)]
                row={'event':node['event'],'action':chosen,'name':obs.definition(chosen.get('source')).get('name'),
                     'before_mana':state['players'][first['player']-1]['mana']}
                report['steps'].append(row)
                if len(hits)!=1:row['status']='action_mapping_failed';report['status']=row['status'];break
                before=obs.checkpoint()
                if recorded_draws and node['event']==2542:
                    result=b.send({'command':'ai_verify_recorded_draws','revision':state['revision'],'index':hits[0],
                                   'recordedDrawEntities':[28,30]})
                    state=result['state'];row['recorded_random_inputs']=fixture
                else:state=b.send({'command':'act','revision':state['revision'],'index':hits[0]})
                if index+1<len(nodes):cutoff=nodes[index+1]['event']
                else:
                    # Final lethal has no following options. Observe only its root resolution.
                    depth=0;cutoff=None
                    for event in artifact['events'][cursor:]:
                        if event['op']=='block_start':depth+=1
                        elif event['op']=='block_end':
                            depth-=1
                            if depth==0:cutoff=event['index'];break
                    if cutoff is None:row['status']='no_observed_resolution_boundary';report['status']=row['status'];break
                if index==len(nodes)-1 and state.get('over'):cutoff=artifact['events'][-1]['index']
                advance(cutoff)
                differences=compare(obs,state,first['player'],mapping,aliases)
                row.update(status='aligned' if not differences else 'difference',after_event=cutoff,differences=differences,
                           after_mana=state['players'][first['player']-1]['mana'],
                           enemy_health=state['players'][2-first['player']]['hero']['health'],
                           enemy_armor=state['players'][2-first['player']]['hero']['armor'])
                (out/f'{start}-{node["event"]}-engine.json').write_text(json.dumps(state,ensure_ascii=False,indent=2),'utf8')
                if differences:
                    report['status']='difference';break
                if index==len(nodes)-1:report['status']='segment_complete'
            print(json.dumps({'start':start,'status':report['status'],'steps':len(report['steps'])}),flush=True)
    finally:b.close()
    (out/'report.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2),'utf8')
    return reports


if __name__=='__main__':
    import sys
    fixture='--recorded-draws' in sys.argv
    starts=tuple(int(x) for x in sys.argv[1:] if not x.startswith('--')) or ((2486,) if fixture else (573,1831,2486))
    run(starts,output='local/sequence-fixture-1119' if fixture else 'local/sequence-check-1119',recorded_draws=fixture)
