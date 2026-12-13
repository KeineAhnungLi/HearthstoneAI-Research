"""Small native-state/action alignment batch; no broad regression or search."""
import json
from collections import Counter
from pathlib import Path
from lethal_replay import ROOT,bridge,prepare,SupportDirectory
from replay_training import Observation
from replay_engine import semantic
from ai_contract import canonical_engine_action
from replay_candidate_repair import reconstruct_candidates

IDS=['e0cdc8fb416d84b41aa31a3b2565dd71','771dad8cdd88ea789e619e99cb267973','340184273f170efe03e03602646e55e7']

def run(events=None):
    out=ROOT/'local/replay-alignment-three-cards-1119';out.mkdir(exist_ok=True)
    support=SupportDirectory();aliases={}
    for base in ('GAME_005','CS2_101t'):
        ref=support.cards[base]
        for cid,c in support.cards.items():
            if all(c.get(k)==ref.get(k) for k in ('name','text','type','cost','attack','health')):aliases[cid]=base
    results=[];reconstructed=[]
    if events:
        results=[r for r in json.loads((out/'nodes.json').read_text('utf8')) if r['event'] not in events]
        reconstructed=[r for line in (out/'reconstructed-samples.jsonl').read_text('utf8').splitlines()
                       if (r:=json.loads(line))['meta']['event'] not in events]
    b=bridge()
    try:
        for rid in IDS:
            folder=ROOT/'local/training-overnight-all-1119'/rid
            tree=json.loads((folder/'decision-tree.json').read_text('utf8'))
            artifact=json.loads((ROOT/'local/replays'/f'{rid}.ssr.json').read_text('utf8'))
            deck=json.loads((ROOT/'local/replay-batch'/rid/'summary.json').read_text('utf8'))['recordedDeck']
            normal=[n for n in tree['nodes'] if n['kind']=='normal' and any(e['selected'] for e in n['edges'])]
            # Evenly spaced across the game, maximum eight per replay.
            chosen=[normal[i] for i in sorted({round(i*(len(normal)-1)/7) for i in range(8)})] if len(normal)>8 else normal
            if events:chosen=[n for n in chosen if n["event"] in events]
            obs=Observation(artifact);cursor=0
            for n in chosen:
                while cursor<len(artifact['events']) and artifact['events'][cursor]['index']<=n['event']:
                    obs.apply(artifact['events'][cursor]);cursor+=1
                row={'replay_id':rid,'event':n['event'],'fragment':n['epoch']}
                cp=prepare(obs.checkpoint(),artifact,deck,n['event'],n['player'],aliases)
                try:
                    s=b.send({'command':'ai_restore','checkpoint':cp,'seed':1119})
                    row['restore']=s['restore']
                    if not s['restore']['ready']:
                        row['status']='restore_limited';results.append(row);continue
                    native={semantic(e['native_action']) for e in n['edges']}
                    engine={semantic(canonical_engine_action(a)) for a in s['actions']}
                    selected=semantic(next(e['native_action'] for e in n['edges'] if e['selected']))
                    row.update(selected_present=selected in engine,native_only=list(native-engine),engine_only=list(engine-native))
                    differences=[];view=obs.view()
                    for old,new in zip(view['players'],s['players']):
                        # Native SECRET contains public quests as well. Compare actual secrets only.
                        old['secretCount']=sum(obs.tag(eid,50)==old['playerId'] and obs.tag(eid,49)==7
                            and obs.kind(eid)!=6 and (obs.tag(eid,219,obs.definition(eid).get("tags",{}).get("SECRET",0))>0 or obs.entities[eid].get('hidden')) for eid in obs.entities)
                        for key in ('mana','deck','handCount','secretCount'):
                            if old.get(key)!=new.get(key):differences.append([old['playerId'],key,old.get(key),new.get(key)])
                        for key in ('health','armor'):
                            if old['hero'].get(key,0)!=new['hero'].get(key,0):differences.append([old['playerId'],'hero.'+key,old['hero'].get(key),new['hero'].get(key)])
                        visible={c['entity']:c for c in old['field']+ (old['hand'] if old['playerId']==n['player'] else [])}
                        restored={c['entity']:c for c in new['field']+new['hand'] if c}
                        for eid,c in visible.items():
                            if eid not in restored:differences.append([eid,'entity_missing']);continue
                            for key in ('cost','atk','health','maxHealth','damage','durability','taunt','shield','dormant'):
                                if key in ('health','maxHealth') and c.get('type') not in ('MINION','HERO'):continue
                                if key in c and c[key]!=restored[eid].get(key):differences.append([eid,key,c[key],restored[eid].get(key)])
                    row['state_differences']=differences
                    control=next((e['control'] for e in artifact['events'] if e['index']==n['event'] and e['op']=='all_options'),{})
                    row['source_missing_target_errors']=any(t.get('errorName','native') is None
                        for o in control.get('options',[]) for t in (o.get('main') or {}).get('targets',[]))
                    row['status']='aligned' if not differences and native==engine else 'difference'
                    if native!=engine and row['source_missing_target_errors']:
                        sample,reason=reconstruct_candidates(obs,n,s,differences)
                        row['candidate_reconstruction']=reason or 'exported_with_explicit_engine_provenance'
                        if sample:reconstructed.append(sample)

                except Exception as exc:row.update(status='error',error=str(exc))
                results.append(row)
    finally:b.close()
    (out/'reconstructed-samples.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in reconstructed),'utf8')
    (out/'nodes.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),'utf8')
    summary={'reconstructed_samples':len(reconstructed),'nodes':len(results),'statuses':dict(Counter(r['status'] for r in results)),
             'selected_present':sum(r.get('selected_present',False) for r in results),
             'restore_limits':dict(Counter(x.split(':')[0] for r in results for x in r.get('restore',{}).get('limitations',[]))),
             'scope':'Decision-boundary visible state and legal actions; not complete game resimulation'}
    (out/'summary.json').write_text(json.dumps(summary,indent=2),'utf8');print(json.dumps(summary))

if __name__=='__main__':
    import sys
    run(set(map(int,sys.argv[1:])) or None)
