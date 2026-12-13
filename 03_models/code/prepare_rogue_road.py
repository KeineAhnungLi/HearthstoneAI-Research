"""Freeze the verified public Aya corpus for the disconnected 5080 run."""
import gzip
import hashlib
import json
import os
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from train_deck_policy import digest, encode, write_json

ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / 'local'
OUT = LOCAL / 'coin-rogue-road'
OLD = LOCAL / 'policies/1119-family80-v3/rogue-db8af6b1ec62'
SURVEY = LOCAL / 'coin-rogue-search-1124/survey.json'
AYA = 'JAIL_504'
COINS = {AYA + suffix for suffix in ('t','t2','t3')}


def read(p):
    return json.loads(p.read_text('utf8'))


def partition(games):
    recorders = defaultdict(list)
    for game in games:
        recorders[game['recorder']].append(game)
    bins = dict(train=[], validation=[], test=[])
    targets = dict(train=.8*len(games), validation=.1*len(games), test=.1*len(games))
    for recorder, rows in sorted(recorders.items(), key=lambda pair:(-len(pair[1]), hashlib.sha256(('road1124'+pair[0]).encode()).hexdigest())):
        split = max(targets, key=lambda s:targets[s] - len(bins[s]))
        bins[split].extend(sorted(rows, key=lambda g:g['match_key']))
    assert all(bins.values())
    return bins


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    snapshot = read(SURVEY)
    legacy_sources = [r for s in read(OLD/'split-manifest.json')['splits'].values() for r in s['sources']]
    legacy_ids = {r['replay_id'] for r in legacy_sources}
    legacy_hashes = {r['source_sha256'] for r in legacy_sources}
    date_limit = '2026-11-19'  # Date of already-trained 1119 checkpoint, Beijing date.
    # A full per-game, independently verified legacy date table can tighten this cutoff.
    legacy_path = OUT/'legacy-dates.json'
    if legacy_path.exists():
        dates = read(legacy_path)
        if set(dates) == legacy_ids and all(len(date)==10 and date <= date_limit for date in dates.values()):
            date_limit = max(dates.values())
    candidates = {g['replay_id']:g for g in snapshot['matches']}
    paths = subprocess.check_output(['rg','--files','--hidden','--no-ignore',str(LOCAL),'-g','*standard-dataset-index.json'],encoding='utf8').splitlines()
    exports = {}
    for p in sorted(paths):
        for r in read(Path(p)).get('replays',[]):
            rid = r['replay_id']
            if rid in candidates and r.get('training_scope')=='standard' and r.get('class_name')=='rogue' and r.get('status')=='exported':
                f = Path(r['samples_path'])
                if f.is_file() and (rid not in exports or r['samples'] > exports[rid][0]):
                    exports[rid] = r['samples'],f
    used_hashes, matches = set(),set()
    skips, games = Counter(), []
    for rid, entry in sorted(candidates.items()):
        if rid not in exports:
            skips['missing_export'] += 1
            continue
        summary = read(LOCAL/'replay-batch'/rid/'summary.json')
        source = summary['source']
        key = source.get('matchKey')
        source_hash = source.get('sha256')
        recorder = source.get('recorderKey')
        if rid in legacy_ids or source_hash in legacy_hashes:
            skips['legacy_id_or_hash'] += 1
            continue
        if entry['beijing_date'] <= date_limit:
            skips['legacy_temporal_quarantine'] += 1
            continue
        if not (key and recorder and source_hash and key == entry['match_key']):
            skips['missing_verified_match_or_recorder'] += 1
            continue
        if key in matches or source_hash in used_hashes:
            skips['repeat'] += 1
            continue
        matches.add(key); used_hashes.add(source_hash)
        deck = [{'id':c['cardId'],'count':c['count']} for c in summary['recordedDeck']]
        games.append(dict(replay_id=rid,match_key=key,recorder=recorder,source_sha256=source_hash,
                          known_deck=deck,day=entry['beijing_date'],path=exports[rid][1]))
    splits = partition(games)
    data, reporting = {}, {}
    manifest = dict(seed=1124,splits={},old_match_exclusion_after=date_limit,
                    old_manifest_sha256=digest(OLD/'split-manifest.json'),source_survey_sha256=digest(SURVEY))
    for split, members in splits.items():
        kept, sources, excluded, counts = [],[],Counter(),Counter()
        for game in members:
            g = dict(game)
            path = g.pop('path')
            sources.append(dict(g,samples_sha256=digest(path)))
            seen = set()
            for line in path.open(encoding='utf8'):
                row = json.loads(line)
                inp = row['input']; meta=row['meta']; actions=inp['legal_actions']
                mask = inp.get('legal_mask',[True]*len(actions)); idx=row['target']['action_index']
                evidence=meta.get('label_evidence',{})
                cid=meta['decision_id']
                if cid in seen or meta.get('training_scope')!='standard' or meta.get('replay_id')!=g['replay_id']:
                    excluded['duplicate_or_wrong_provenance']+=1;continue
                if len(mask)!=len(actions) or not 0 <= idx < len(actions) or not mask[idx] or sum(mask)<2:
                    excluded['forced_or_invalid']+=1;continue
                if inp['context']['phase']=='mulligan' and not evidence.get('zone_returns_verified'):
                    excluded['unverified_mulligan']+=1;continue
                if evidence.get('label_method')=='observed_end_step_not_explicit_client_click':
                    excluded['inferred_end']+=1;continue
                try:
                    encode(inp,{},idx)
                except (ValueError,TypeError,KeyError):
                    excluded['unresolved_refs']+=1;continue
                seen.add(cid)
                inp=dict(inp,context=dict(inp['context'],knownDeck=g['known_deck']))
                kept.append(dict(input=inp,label=idx,replay_id=g['replay_id'],decision_id=cid))
                act=actions[idx]; phase=inp['context']['phase']
                ents={e['ref']:e.get('id') for e in inp['context']['entities']}
                counts[phase]+=1
                if act['kind']=='play' and ents.get(act.get('source'))==AYA:
                    counts['played_aya']+=1
                for ref in act.get('selected') or []:
                    if phase=='choice' and ents.get(ref) in COINS:
                        counts[ents[ref]]+=1
        data[split]=kept
        manifest['splits'][split]=dict(games=len(members),independent_matches=len(members),usable_decisions=len(kept),
                                       sources=sources,excluded=dict(excluded))
        reporting[split]=dict(games=len(members),recorders=len({g['recorder'] for g in members}),rows=len(kept),
                              phases=dict(counts),excluded=dict(excluded))
    group=read(OLD/'deck.json')
    group['games']=[dict(replay_id=g['replay_id'],split=s) for s,v in splits.items() for g in v]
    group['grouping']='V1 current public Aya 80% fixed anchor a2a9ce41b6a1; evaluation deck matches old specialized policy'
    report=dict(survey_games=len(candidates),skips=dict(skips),legacy_latest_possible_beijing_date=date_limit,
                per_split=reporting,scope='Pre-existing exported decisions only; exact unique selected mask, validated mulligan, inferred end excluded. Unmapped raw choices not used. Legacy 27 excluded by date including warm-start training and frozen holdouts.')
    path=OUT/'rogue-v1.json.gz'
    pending=OUT/'rogue-v1.partial'
    with gzip.open(pending,'wt',encoding='utf8',compresslevel=2) as file:
        json.dump(dict(group=group,prepared=[data,manifest]),file,ensure_ascii=False,separators=(',',':'))
    os.replace(pending,path)
    report.update(bytes=path.stat().st_size,sha256=digest(path))
    write_json(OUT/'cleaning-v1.json',report)
    print(json.dumps(report,ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
