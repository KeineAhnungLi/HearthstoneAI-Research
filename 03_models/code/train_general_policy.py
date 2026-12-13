"""Replace rejected turns with verified engine routes and fit a shared policy."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from ai_contract import EngineSession
from lethal_replay import prepare as prepare_checkpoint
from ranked_replay_clean import decision_turn
from train_ranked_policies import LOCAL, audit, initialize, read, rows, write
import train_ranked_policies as previous

OLD = LOCAL/'ranked-policies-1122'
BASE_INDEXES = [
    LOCAL/'public-replays-1121/combined/combined-standard-dataset-index.json',
    LOCAL/'public-replays-1121-late/combined-standard-dataset-index.json',
    OLD/'acquisition/verified-choices/index.json',
    OLD/'acquisition/ingested/standard-dataset-index.json',
]


def stable_fraction(value):
    return int(hashlib.sha256(value.encode()).hexdigest()[:8],16)/2**32


def load_index(new):
    existing=read(OLD/'corpus.json')['games']
    protected={}
    entries={}
    authoritative={}
    for g in existing:
        entries[g['replay_id']]=g
        authoritative[g['match_key']]=g['split']
        if g['split']!='train':
            protected[g['match_key']]=g['split']
    mage=LOCAL/'burn-mage-443-runs/training/mage-5a9a08f21b53/split-manifest.json'
    for g in read(mage)['splits']['choice_holdout']['sources']:
        protected[g['match_key']]='test'
        entries[g['replay_id']]=dict(g,class_name='mage')
    for r in read(LOCAL/'swiss-baseline-10/config.json')['roster'].values():
        manifest=Path(r['checkpoint']).parent/'split-manifest.json'
        if not manifest.exists():
            continue
        for label,split in read(manifest)['splits'].items():
            if label=='train':
                continue
            for item in split['sources']:
                if item.get('match_key'):
                    protected.setdefault(item['match_key'], 'validation' if label=='validation' else 'test')
                # Older saved manifests omit match_key. The replay summary can
                # still recover the anonymized match identity for the holdout.
                elif (f:=LOCAL/'replay-batch'/item['replay_id']/'summary.json').is_file():
                    match=read(f)['source'].get('matchKey')
                    if match:
                        protected.setdefault(match, 'validation' if label=='validation' else 'test')
    fresh_ids={g['replay_id'] for g in read(new)['replays']}
    for f in [*BASE_INDEXES,new]:
        for g in read(f)['replays']:
            if g.get('training_scope')=='standard' and g.get('class_name'):
                entries.setdefault(g['replay_id'],g)
    unique={}
    for rid,g in entries.items():
        source=LOCAL/'replay-batch'/rid/'summary.json'
        path=Path(g['samples_path'])
        if not source.exists() or not path.exists():
            continue
        doc=read(source); meta=doc['source']
        match,recorder=meta.get('matchKey'),meta.get('recorderKey')
        if not match or not recorder or meta.get('format')!='2' or meta.get('gameType')!='7':
            continue
        v=stable_fraction(match)
        split=protected.get(match,authoritative.get(match,'test' if v<.10 else 'validation' if v<.20 else 'train'))
        origin='new' if rid in fresh_ids and g.get('origin')!='new' and 'recorded_deck' not in g else 'existing'
        key=(match,recorder)
        record=dict(replay_id=rid,class_name=g['class_name'],match_key=match,recorder_key=recorder,
                    source_sha256=meta['sha256'],samples_path=str(path),split=split,origin=origin,
                    recorded_deck=doc['recordedDeck'],
                    known_deck=[{'id':c['cardId'],'count':c['count']} for c in doc['recordedDeck']])
        unique.setdefault(key,record)
    return list(unique.values())


def make_replacement(game, rejected):
    rid=game['replay_id']
    sample_file=Path(game['samples_path'])
    raw=next(r for r in rows(sample_file) if r['meta']['context_cutoff_event']==rejected['event'])
    artifact=read(LOCAL/'replays'/f'{rid}.ssr.json')
    owner=raw['meta']['player']
    cp=prepare_checkpoint(read(sample_file.parent/raw['meta']['checkpoint']),artifact,game['recorded_deck'],
                          rejected['event'],owner,previous._aliases)
    bridge=previous._bridge
    state=bridge.send({'command':'ai_restore','checkpoint':cp,'seed':1122})
    session=EngineSession(bridge)
    node=rejected['proof']
    path=[]
    output=[]
    while node and node.get('kind')=='decision':
        outcomes=node['outcomes']
        if len(outcomes)!=1 or outcomes[0]['randomChoices'] or node.get('outcomesTruncated'):
            return []
        action=node['action']['actionView']
        if action not in state['actions']:
            return []
        index=state['actions'].index(action)
        obs=session.observe(snapshot=state)
        if obs['turn_layer']['context_limitations']:
            return []
        pos=len(path)
        path.append(index)
        output.append({'input':obs['input'],'target':{'action_index':index},
                       'meta':{**raw['meta'],'decision_id':f'{rid}:{rejected["event"]}:oracle:{pos}',
                               'label_evidence':{'label_method':'solostone_verified_certain_lethal',
                                                 'parent_recorded_event':rejected['event'],'route_index':pos},
                               'candidate_source':'engine_visible'}})
        response=bridge.send({'command':'ai_guard','revision':state['revision'],'path':path})
        node=outcomes[0]['next']
        if response['status']=='win' and node.get('kind')=='lethal':
            return output
        if response['status']!='progress':
            return []
        state=response['state']
    return []


def clean_and_replace(games, out, dll, workers):
    old_dir=OLD/'audit'
    new_dir=out/'audit'
    new=[g for g in games if g['origin']=='new' and g['split']=='train' and not (old_dir/f"{g['replay_id']}.json").exists()]
    with ProcessPoolExecutor(max_workers=workers,initializer=initialize,initargs=(dll,)) as pool:
        for i,_ in enumerate(pool.map(partial(audit,out=out,max_ms=35),new),1):
            if i%20==0 or i==len(new):
                print('new_replays_audited',i,'/',len(new),flush=True)
    initialize(dll)
    counter=Counter()
    reports={}
    try:
        for g in games:
            if g['split']!='train':
                continue
            rid=g['replay_id']
            candidates=[f for base in (new_dir,old_dir) if (f:=base/f'{rid}.json').exists()]
            if not candidates:
                continue
            a=next((p for p in map(read,candidates) if p['sample_sha256']==hashlib.sha256(Path(g['samples_path']).read_bytes()).hexdigest()),None)
            if a is None:
                counter['audit_input_changed']+=1
                continue
            counter['audited_games']+=1
            rejected=a['rejected']
            if not rejected:
                continue
            added=[]
            for r in rejected:
                counter[r['reason']]+=1
                if r['reason']=='missed_certain_lethal':
                    try:
                        replacement=make_replacement(g,r)
                    except (ValueError,KeyError,RuntimeError,StopIteration) as exc:
                        print('oracle_rejected',rid,type(exc).__name__,flush=True)
                        replacement=[]
                    added.extend(replacement)
                    counter['replaced_turns']+=bool(replacement)
            counter['oracle_decisions']+=len(added)
            reports[rid]={'excluded':[[r['epoch'],r['turn']] for r in rejected],
                          'reasons':[r['reason'] for r in rejected],'replacement':added}
    finally:
        previous._bridge.close()
    write(out/'turn-replacements.json',reports)
    write(out/'cleaning-summary.json',dict(counter))
    return reports


def compact(row):
    inp=row['input']
    for entity in inp['context']['entities']:
        entity.pop('name',None)
        entity.pop('text',None)
        for effect in entity.get('effects') or []:
            if isinstance(effect,dict):
                effect.pop('name',None)
                effect.pop('text',None)
    return row


def fit(games, reports, out, epochs, threads):
    import torch
    from clean_mulligan_dataset import clean_rows
    from train_deck_policy import prepare, train_one
    torch.set_num_threads(threads)
    partitions={split:sorted({g['match_key'] for g in games if g['split']==split})
                for split in ('train','validation','test')}
    class_by_replay={}
    for g in games:
        data=rows(g['samples_path'])
        artifact=LOCAL/'replays'/f"{g['replay_id']}.ssr.json"
        if artifact.is_file() and any(r['input']['context']['phase']=='mulligan' and
                 not r['meta'].get('label_evidence',{}).get('zone_returns_verified') for r in data):
            data,_=clean_rows(data,read(artifact))
        report=reports.get(g['replay_id'])
        if report and g['split']=='train':
            bad={tuple(t) for t in report['excluded']}
            data=[r for r in data if r['input']['context']['phase']=='mulligan' or decision_turn(r) not in bad]
            data.extend(r for r in report['replacement'])
        g['rows']=[compact(r) for r in data]
        class_by_replay[g['replay_id']]=g['class_name']
    group={'class_name':'all','fingerprint':'standard-shared','cards':[],
           'policy_scope':'recorded_deck_conditioned','supported_classes':sorted(set(class_by_replay.values())),
           'games':games}
    prepared=prepare(group,1122,fixed_partitions=partitions)
    raw,manifest=prepared
    # Encoded training records keep references only to approved model inputs.
    for game in games:
        game.pop('rows',None)
    summary={'matches':{k:len(v) for k,v in partitions.items()},
             'classes':{s:dict(Counter(class_by_replay[r['replay_id']] for r in values)) for s,values in raw.items()},
             'oracle_train_decisions':sum(':oracle:' in r['decision_id'] for r in raw['train']),
             'new_training_matches':len({g['match_key'] for g in games if g['origin']=='new' and g['split']=='train'}),
             'distinct_training_deck_lists':len({tuple(sorted((d['id'],d['count']) for d in g['known_deck']))
                                                 for g in games if g['split']=='train'})}
    write(out/'dataset-summary.json',summary)
    print(json.dumps(summary),flush=True)
    result=train_one(group,SimpleNamespace(output=out/'models',seed=1122,epochs=epochs,batch_size=72,
                                          width=64,layers=1,device='cpu'),prepared=prepared)
    pred=out/'models/all-standard-shared/test-predictions.jsonl'
    total,correct=Counter(),Counter()
    with pred.open(encoding='utf-8') as f:
        for line in f:
            row=json.loads(line); cls=class_by_replay[row['replay_id']]
            total[cls]+=1;correct[cls]+=row['correct']
    write(out/'results.json',{'checkpoint':result['checkpoint'],'data':summary,'test_top1':result['test']['top1'],
           'test_by_class':{k:{'count':n,'correct':correct[k],'top1':correct[k]/n} for k,n in sorted(total.items())}})


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--index',type=Path,required=True)
    p.add_argument('--bridge',type=Path,required=True)
    p.add_argument('--workers',type=int,default=7)
    p.add_argument('--epochs',type=int,default=2)
    p.add_argument('--threads',type=int,default=8)
    a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=True)
    games=load_index(a.index)
    write(a.output/'corpus.json',{'games':games})
    reports=clean_and_replace(games,a.output.resolve(),a.bridge.resolve(),a.workers)
    fit(games,reports,a.output.resolve(),a.epochs,a.threads)
