"""Independently verify Firestone missing-target nodes against 37.2.2+r302.

No changes to frozen rows. Only restores the observed prefix. No actions taken.
python -B enhance.py --limit 5
python -B enhance.py --workers 3
"""
from pathlib import Path
import time,sys,os,tempfile,json,hashlib,collections,argparse
import xml.etree.ElementTree as ET
from concurrent.futures import ProcessPoolExecutor,as_completed
from collections import Counter,defaultdict
HERE=Path(__file__).resolve().parent
VER=HERE.parents[1]/'repair-1212/v3722r302'
PY=VER/'hearthstone/solostone'
sys.path.insert(0,str(PY))
sys.path.append(str(PY.parent))
os.environ.update(DOTNET_CLI_TELEMETRY_OPTOUT='1',DOTNET_SKIP_FIRST_TIME_EXPERIENCE='1',
                  DOTNET_CLI_HOME=str(HERE.parent/'temp'),TEMP=str(HERE.parent/'temp'),TMP=str(HERE.parent/'temp'))
import backend
from replay_training import Observation,export
from replay_sequence_check import compare
from replay_candidate_repair import signature
from ai_contract import project,canonical_engine_action,VERSION
from lethal_replay import prepare
from clean_burn_mage_choices import verify_choices
import public_replay_import as imp
import fetch_hsguru as ingest
from fetch_hsguru import read,write,sha
assert Path(imp.__file__).resolve().is_relative_to(PY)
DEST=HERE/('legacy_plus' if os.getenv('BURN_HISTORY')=='1' else 'enhanced')
SRC=HERE/('legacy' if os.getenv('BURN_HISTORY')=='1' else 'active')
RULE='37.2.2-standard-260263-candidate1'
CORE=sha((VER/'bridge/SabberStoneCore.dll').read_bytes())
BRIDGE=sha((VER/'bridge/Bridge.dll').read_bytes())
assert CORE=='7fc7ec27a614b76961fa7027e2b349a4caab15f0418631f50370b545e278509f'
REV='target-r302-1'
if os.getenv('BURN_DIAMOND')=='1':SRC=HERE/'diamond';DEST=HERE/'diamond_plus'
def init():
    global db,aliases,b
    db=ingest.database()
    aliases={cid:base for base in ('GAME_005','CS2_101t') for cid,c in db.cards.items()
             if all(c.get(k)==db.cards[base].get(k) for k in ['name','text','type','cost','attack','health'])}
    backend.ROOT=DEST
    b=backend.Bridge(VER/'bridge/Bridge.dll',timeout=20)
def restore(artifact,obs,node,cp,entry,meta):
    owner=artifact['source']['decisionPlayerId']
    if (owner!=obs.current() or owner!=node['player'] or cp['eventIndex']!=node['event'] or
        cp['observationEpoch']!=obs.epoch or cp['decisionPlayer']!=owner):
        return None,'cut_mismatch',None
    control=artifact['events'][node['event']]['control']
    raw,issues=obs.native_options(control)
    if set(issues)!={'target_legality_metadata_missing'}:return None,'unexpected_packet',issues[:2]
    if [e['native_action'] for e in node['edges']]!=raw:return None,'candidate_reparse_diff',None
    picked=[e['native_action'] for e in node['edges'] if e['selected']]
    if len(picked)!=1:return None,'no_unique_human_selection',None
    chosen=signature(picked[0])
    if sum(signature(r)==chosen for r in raw)!=1:return None,'ambiguous_native_selection',None
    cp=prepare(cp,artifact,artifact['recordedDeck'],node['event'],owner,aliases)
    state=b.send(dict(command='ai_restore',checkpoint=cp,seed=1213))
    if state.get('ruleset')!=RULE:return None,'ruleset',state.get('ruleset')
    if not state['restore']['ready']:return None,'restore_limited',state['restore']['limitations'][:2]
    if state.get('over') or state['current']!=obs.players[owner]:return None,'wrong_side',None
    views=dict(aliases)
    for r in state['restore']['restored']:
        if ':hero_skin_alias:' in r or ':hero_power_skin_alias:' in r:
            eid,_,base=r.split(':',2)
            views[next(e['cardId'] for e in cp['entities'] if e['entity']==int(eid))]=base
    mapping={e['entity']:e['entity'] for e in cp['entities']}
    diffs=compare(obs,state,owner,mapping,views,native_weapon_health=True,native_resources=True)
    if diffs:return None,'visible_diff',diffs[:2]
    legal=[canonical_engine_action(a) for a in state['actions']]
    known={signature(a) for a in legal}
    rawkeys={signature(a) for a in raw}
    if len(known)!=len(legal):return None,'ambiguous_engine_actions',None
    if extras:=known-rawkeys:return None,'engine_action_not_in_xml',list(extras)[:2]
    indexed={o.get('nativeIndex',i):o for i,o in enumerate(control['options'])}
    guaranteed=set()
    for r in raw:
        option=indexed[r['nativeOption']]
        part=option.get('main') or {}
        if ((option['type']==2) or (not option.get('subOptions') and part.get('errorName') is not None
            and part.get('playError')==0 and (not part.get('targets') or any(
                t['entity']==r.get('target') and t.get('errorName') is not None and not t['playError']
                for t in part.get('targets',[]))))):
            guaranteed.add(signature(r))
    if missing:=guaranteed-known:return None,'xml_known_legal_missing',list(missing)[:2]
    if chosen not in known:return None,'recorded_action_not_in_engine',chosen
    if len(known)<2:return None,'forced_action',None
    # Filter in native order, never add a simulator-only action.
    selected=[a for a in raw if signature(a) in known]
    if len(selected)!=len(known):return None,'duplicate_native_action',None
    history=[dict(h,side='self' if h['player']==owner else 'opponent') for h in obs.history]
    inp,issues,_=project(obs.view(),obs.players[owner],selected,history=history)
    if issues:return None,'project_issues',issues[:2]
    # Ensure reprojecting the same native packet preserves its public references.
    original=inp['context']
    if inp['legal_actions']!=[e['action'] for e in node['edges'] if signature(e['native_action']) in known]:
        return None,'prefix_reference_mismatch',None
    inp['context']['knownDeck']=entry['known_deck']
    label=next(i for i,r in enumerate(selected) if signature(r)==chosen)
    if any(e['owner']=='opponent' and e['zone'] in ('hand','deck','secret','offer') for e in original['entities']):
        return None,'private_zone',None
    meta.update(training_scope='standard',provider=entry['provider_id'].split(':')[0],candidate_source='native_mapped_r302_target_filter',
        label_source='unique_recorded_human',engine_restoration_ready=True,native_candidate_set_verified=False,
        target_proof=dict(native=len(raw),filtered=len(selected),engine=RULE,cutoff=node['event']))
    meta.pop('checkpoint',None)
    return {'schema_version':VERSION,'meta':meta,'input':inp,'target':{'action_index':label}},'ok',chosen
def work(job):
    entry,record=job
    rid=entry['replay_id'];dest=DEST/'data'/rid
    dest.mkdir(exist_ok=True,parents=True)
    old=Path(entry['samples_path'])
    assert sha(old.read_bytes())==entry['samples_sha256']
    assert entry['source_sha256']==record['source_sha256']
    path=Path(record['xml_path'])
    assert sha(path.read_bytes())==entry['source_sha256']
    # Reconnected clients can emit the same Options ID on the two sides of
    # a new GameEntity snapshot. Never use either copy as a new label.
    options=Counter(int(x.get('id')) for x in ET.parse(path).find('Game').findall('Options'))
    repeated=sorted(k for k,v in options.items() if v>1)
    out=dest/'samples.jsonl'
    if out.exists() and (dest/'summary.json').exists():
        prev=read(dest/'summary.json')
        if prev.get('repeated',[])==repeated and prev['revision']==REV and sha(out.read_bytes())==prev['entry']['samples_sha256'] and prev['base']==entry['samples_sha256']:
            return prev
    rows=[json.loads(line) for line in old.read_bytes().splitlines() if line.strip()]
    rows=[r for r in rows if (r['meta'].get('label_evidence') or {}).get('options_id') not in repeated]
    existing={x['meta']['decision_id'] for x in rows}
    report=Counter();add=Counter();notes=[];examples=defaultdict(list)
    with tempfile.TemporaryDirectory(dir=HERE.parent/'temp',prefix='resolve-') as t:
        d=Path(t)/'result'
        meta=read(path.with_name('download.json'))
        a=imp.convert(path,entry['provider_id'].split(':')[0],entry['provider_id'].split(':')[1],meta.get('metadata') or {},db,artifact_root=t)
        assert a['source']['matchKey']==entry['match_key'] and a['replayId']==rid
        if entry['provider_id'].startswith('firestone:'):verify_choices(a)
        export(rid,d,artifact=a)
        bad={r['meta']['decision_id']:r for r in map(json.loads,(d/'rejected.jsonl').read_bytes().splitlines())}
        nodes=read(d/'decision-tree.json')['nodes'];obs=Observation(a);cursor=0
        for node in nodes:
            if node['id'] in existing or node['kind']!='normal' or node['status']!='limited' or set(node['issues'])!={'target_legality_metadata_missing'}:continue
            if node['evidence']['options_id'] in repeated:
                report['repeated_options_after_reconnect']+=1
                continue
            while cursor<=node['event']:
                event=a['events'][cursor]
                if event['op']=='block_start' and obs.depth==0 and event['blockType'] in (1,7,13):
                    eid=event['source']; entity=obs.entities.get(eid,{})
                    public=obs.tag(eid,49)==1 or (not obs.tag(eid,219) and not entity.get('hidden',True))
                    obs.history.append({'kind':'attack' if event['blockType']==1 else 'play',
                         'card':entity.get('cardId','') if public else None,'turn':obs.tag(obs.game,20),'player':obs.tag(eid,50)})
                obs.apply(event);cursor+=1
            cp=read(d/node['checkpoint'])
            row,reason,detail=restore(a,obs,node,cp,entry,bad[node['id']]['meta'])
            report[reason]+=1
            if len(examples[reason])<2:examples[reason].append([node['event'],detail])
            if row:
                rows.append(row);add[detail[0]]+=1
                notes.append({'event':node['event'],'action':detail,'proof':row['meta']['target_proof']})
    rows.sort(key=lambda x:x['meta']['context_cutoff_event'])
    assert len({x['meta']['decision_id'] for x in rows})==len(rows)
    tmp=out.with_suffix('.tmp')
    tmp.write_text(''.join(json.dumps(x,ensure_ascii=False,separators=(',',':'))+'\n' for x in rows),'utf-8')
    os.replace(tmp,out)
    res=dict(entry,samples_path=str(out.resolve()),samples_sha256=sha(out.read_bytes()),samples=len(rows),
             phases=dict(Counter(r['input']['context']['phase'] for r in rows)),added=dict(add))
    summary={'entry':res,'base':entry['samples_sha256'],'revision':REV,'report':report,'examples':examples,'added_proof':notes,'repeated':repeated}
    write(dest/'summary.json',summary)
    return summary
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--limit',type=int,default=0)
    p.add_argument('--workers',type=int,default=3,choices=[1,2,3])
    args=p.parse_args()
    DEST.mkdir(exist_ok=True)
    rows=read(SRC/'approved.json')['replays'];source={r['replay_id']:r for r in read(SRC/'candidates.json')['replays']}
    rows=rows[:args.limit] if args.limit else rows
    assert len(rows)==len({r['match_key'] for r in rows})
    start=time.time()
    results={};counter=Counter();added=Counter();errors={}
    with ProcessPoolExecutor(max_workers=args.workers,initializer=init) as pool:
        fs={pool.submit(work,(r,source[r['replay_id']])):r for r in rows}
        for i,task in enumerate(as_completed(fs),1):
            rid=fs[task]['replay_id']
            try:res=task.result()
            except Exception as exc:
                if args.limit:raise
                errors[rid]=[type(exc).__name__,str(exc)[:100]]
                continue
            results[rid]=res['entry'];counter.update(res['report']);added.update(res['entry']['added'])
            if args.limit or i%20==0:
                print(i,'elapsed',round(time.time()-start),dict(counter),dict(added),flush=True)
    summary=dict(total=len(rows),enhanced=len(results),base_sha256=sha((SRC/'approved.json').read_bytes()),
         errors=errors,decisions=counter,added=added,seconds=round(time.time()-start,2),core=CORE,bridge=BRIDGE,ruleset=RULE,revision=REV)
    if args.limit:write(DEST/'preview.json',summary)
    else:
        write(DEST/'summary.json',summary)
        if not errors:
            write(DEST/'approved.json',{'replays':[results[r['replay_id']] for r in rows]})
    print(json.dumps(summary,ensure_ascii=False),flush=True)
if __name__=='__main__':main()
