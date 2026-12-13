"""Build and train the three nested rank cohorts per fixed SoloStone deck."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import hashlib
import json
import os
import sys

from ranked_replay_sources import LOCAL, public_listings, read, replay_key, tier

MODELS = {
    'mage': ('burn-mage-443-runs/training/mage-5a9a08f21b53',),
    'demonhunter': ('standard-families-1121/v2-demonhunter/demonhunter-33b9e1385a35',
                    'standard-families-1121/demonhunter/demonhunter-33b9e1385a35'),
    'deathknight': ('standard-families-1121/v2-deathknight/deathknight-55d4ff1e9e4f',
                    'standard-families-1121/deathknight/deathknight-55d4ff1e9e4f'),
}
INDEXES = ('public-replays-1121/combined/combined-standard-dataset-index.json',
           'public-replays-1121-late/combined-standard-dataset-index.json')
COHORTS = {'top1000': {'top1000'}, 'legend': {'top1000','legend'},
           'all': {'top1000','legend','other','unknown'}}


def write(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n','utf-8')
    tmp.replace(path)


def rows(path):
    with Path(path).open(encoding='utf-8') as file:
        return [json.loads(line) for line in file]


def index_games(out, extra):
    decks = {cls:read(LOCAL/paths[0]/'deck.json') for cls,paths in MODELS.items()}
    counts={cls:Counter({c['cardId']:c['count'] for c in deck['cards']}) for cls,deck in decks.items()}
    _,ranks=public_listings([out/'acquisition/fresh'])
    chosen = {}
    protected = {}
    for cls, paths in MODELS.items():
        for path in paths:
            for split,part in read(LOCAL/path/'split-manifest.json')['splits'].items():
                for row in part['sources']:
                    if split!='train':
                        protected.setdefault(row['match_key'],split)
                    chosen.setdefault(row['replay_id'],(cls,row,'existing'))
    baseline = set(chosen)
    for p in [*(LOCAL/path for path in INDEXES),*extra]:
        for entry in read(p)['replays']:
            if entry.get('training_scope')=='standard' and entry.get('class_name') in decks:
                chosen.setdefault(entry['replay_id'],(entry['class_name'],entry,'new' if p in extra else 'existing'))
    unique={}
    for rid,(cls,entry,origin) in chosen.items():
        summary=read(LOCAL/'replay-batch'/rid/'summary.json')
        src=summary['source']; match=src.get('matchKey')
        path=Path(entry['samples_path'])
        if not match or not path.is_file() or not src.get('playedAt'):
            continue
        played=datetime.fromisoformat(src['playedAt'].replace('Z','+00:00'))
        if not played.tzinfo or not '2026-10-23' <= played.astimezone(timezone(timedelta(hours=8))).date().isoformat() < '2026-11-23':
            continue
        actual=Counter({c['cardId']:c['count'] for c in summary['recordedDeck']})
        anchor=counts[cls]
        if 5*(actual&anchor).total()<4*max(actual.total(),anchor.total()):
            continue
        if cls=='demonhunter' and not {'JAIL_719','BE_013'}<=actual.keys():
            continue
        k=replay_key(src); labels=ranks.get(k,set())
        split=protected.get(match,'train')
        if split not in ('train','validation','test'):
            continue
        record={'class_name':cls,'replay_id':rid,'match_key':match,'source_sha256':src['sha256'],
                'samples_path':str(path),'recorded_deck':summary['recordedDeck'],
                'known_deck':[{'id':c,'count':n} for c,n in sorted(actual.items())],
                'rank_label':next(iter(labels)) if len(labels)==1 else None,'rank_tier':tier(labels),
                'split':split,'origin':origin,'source_key':k,'protected_sample':rid in baseline}
        # One recorder perspective per family and match. Prefer the frozen source
        # and then one with a known leaderboard rank.
        old=unique.get((cls,match))
        quality=lambda g:(g['protected_sample'],bool(g['rank_label']),g['source_key'][0]=='hsreplay' if g['source_key'] else False)
        if old is None or quality(record)>quality(old):
            unique[(cls,match)]=record
    games=list(unique.values())
    write(out/'corpus.json',{'games':games,'decks':decks,'ranks':{cls:dict(Counter(
        (g['split']+'/'+g['rank_tier']) for g in games if g['class_name']==cls)) for cls in MODELS}})
    return games


_bridge=None
_aliases=None
def initialize(dll):
    global _bridge,_aliases
    sys.path.append(str(LOCAL.parent.parent))
    from backend import Bridge
    from support_directory import SupportDirectory
    _bridge=Bridge(dll,timeout=20)
    cards=SupportDirectory().cards
    _aliases={cid:base for base in ('GAME_005','CS2_101t') for cid,c in cards.items() if all(
        c.get(k)==cards[base].get(k) for k in ('name','text','type','cost','attack','health'))}


def audit(game, out, max_ms):
    from ranked_replay_clean import clean
    path=out/'audit'/f"{game['replay_id']}.json"
    fingerprint=hashlib.sha256(Path(game['samples_path']).read_bytes()).hexdigest()
    if path.exists():
        prior=read(path)
        if prior['sample_sha256']==fingerprint and (prior.get('audit_version')==2
            or not prior['coverage'].get('state_mismatch')):
            return prior
    result=clean(game,_bridge,_aliases,max_ms)
    report={'replay_id':game['replay_id'],'class_name':game['class_name'],'sample_sha256':fingerprint,'audit_version':2,**result}
    write(path,report)
    return report


def run_audit(games,out,dll,workers,ms):
    from functools import partial
    todo=[g for g in games if g['split']=='train']
    with ProcessPoolExecutor(max_workers=workers,initializer=initialize,initargs=(dll,)) as pool:
        results=[]
        for i,result in enumerate(pool.map(partial(audit,out=out,max_ms=ms),todo,chunksize=1),1):
            results.append(result)
            if i%30==0 or i==len(todo):
                rejected=Counter(r['reason'] for v in results for r in v['rejected'])
                print(json.dumps({'audited':i,'total':len(todo),'rejected':rejected}),flush=True)
    summary={}
    for cls in MODELS:
        subset=[r for r in results if r['class_name']==cls]
        coverage=Counter()
        for row in subset:coverage.update(row['coverage'])
        summary[cls]={'games':len(subset),'turns':sum(r['turns'] for r in subset),
                      'excluded_turns':dict(Counter(x['reason'] for r in subset for x in r['rejected'])),
                      'coverage':dict(coverage)}
    write(out/'cleaning-summary.json',summary)


def fit(out, cls, epochs, threads):
    import torch
    from clean_mulligan_dataset import clean_rows
    from ranked_replay_clean import decision_turn
    from train_deck_policy import prepare, train_one
    torch.set_num_threads(threads)
    corpus=read(out/'corpus.json')
    deck=corpus['decks'][cls]
    games=[]
    for game in corpus['games']:
        if game['class_name']!=cls:
            continue
        data=rows(game['samples_path'])
        if game['split']=='train':
            report=read(out/'audit'/f"{game['replay_id']}.json")
            bad={(r['epoch'],r['turn']) for r in report['rejected']}
            data=[r for r in data if r['input']['context']['phase']=='mulligan' or decision_turn(r) not in bad]
        if any(r['input']['context']['phase']=='mulligan' and not r['meta'].get('label_evidence',{}).get('zone_returns_verified') for r in data):
            art=read(LOCAL/'replays'/f"{game['replay_id']}.ssr.json")
            data,_=clean_rows(data,art)
        games.append(dict(game,rows=data))
    all_parts={s:sorted(g['match_key'] for g in games if g['split']==s) for s in ('train','validation','test')}
    print(json.dumps({'deck':cls,'games':{s:len(p) for s,p in all_parts.items()}}),flush=True)
    for cohort,allowed in COHORTS.items():
        output=out/'models'/cohort
        destination=output/f"{cls}-{deck['fingerprint']}"
        if (destination/'metrics.json').exists():
            continue
        selected=[g for g in games if g['split']!='train' or g['rank_tier'] in allowed]
        partitions=dict(all_parts,train=sorted(g['match_key'] for g in selected if g['split']=='train'))
        group={'class_name':cls,'fingerprint':deck['fingerprint'],'cards':deck['cards'],
               'rank_cohort':cohort,'raw_samples':sum(len(g['rows']) for g in selected),'games':selected}
        prepared=prepare(group,1122,fixed_partitions=partitions)
        args=SimpleNamespace(output=output,seed=1122,epochs=epochs,batch_size=48,
                             width=64,layers=2,device='cpu')
        print(json.dumps({'cohort':cohort,'class_name':cls,'train_games':len(partitions['train'])}),flush=True)
        train_one(group,args,prepared=prepared)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('step',choices=('index','audit','fit'))
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--index',type=Path,action='append',default=[])
    p.add_argument('--bridge',type=Path)
    p.add_argument('--workers',type=int,default=6)
    p.add_argument('--max-ms',type=int,default=30)
    p.add_argument('--epochs',type=int,default=5)
    p.add_argument('--threads',type=int,default=4)
    p.add_argument('--class',dest='cls',choices=list(MODELS))
    a=p.parse_args()
    out=a.output.resolve()
    if a.step=='index':
        index_games(out,a.index)
    elif a.step=='audit':
        dll=(a.bridge or out/'bridge/Bridge.dll').resolve()
        run_audit(read(out/'corpus.json')['games'],out,dll,a.workers,a.max_ms)
    else:
        fit(out,a.cls,a.epochs,a.threads)


if __name__=='__main__':
    main()
