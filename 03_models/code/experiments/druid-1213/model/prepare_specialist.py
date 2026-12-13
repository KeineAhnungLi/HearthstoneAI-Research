"""Freeze current-patch C'Thun Druid matches locally, then export only train+validation.
All part assignments depend only on match identity. Inspect needs no model / test labels."""
from collections import Counter,defaultdict
from pathlib import Path
from datetime import datetime,timezone
import argparse,hashlib,json,subprocess,sys,tempfile
from types import SimpleNamespace
from export_bc import source_games
from export_bc import WORK,CORPUS,HERE,OLD,SS,IDS,MIN_GAMES,MIN_MULL,read,write,sha,aliases,marks,post_patch
sys.path.append(str(WORK/'strict'))
from strict_druid import deck_evidence

SALT='bc1213-cthun-15pct-v1:'
def membership(path):
    parts,_=source_games(SimpleNamespace(scope='specialist',strict=path,exclude=[],smoke=False))
    parts['test']=[g for g in read(path)['replays'] if g['split']=='test']
    used=set();out={}
    for name,games in parts.items():
        members=set()
        for g in games:
            keys=aliases(g)
            assert len(keys)==4 and used.isdisjoint(keys),'A match alias is present more than once'
            used.update(keys)
            members.add(tuple(sorted(keys)))
        out[name]=members
    assert sum(map(len,out.values()))==len(read(path)['replays'])
    return out
def membership_digest(parts):
    return {k:hashlib.sha256(json.dumps(sorted(m)).encode('utf8')).hexdigest() for k,m in parts.items()}
def is_test(key):
    # Stable when new matches arrive. No policy, outcome, or label is read to pick these games.
    return int(hashlib.sha256((SALT+key).encode()).hexdigest(),16)*100 < (1<<256)*15

def eligible(path):
    raw=read(path)['replays']
    old=read(OLD/'corpus.json')['games']
    flags=read(CORPUS/'protected-aliases.json')
    inv=read(CORPUS/'ssr-inventory.json')
    locked={(k,str(v).strip().lower()) for k in IDS for v in flags[k]}
    for r in old:locked.update(aliases(r))
    for r in inv:
        if r.get('status')=='protected':locked.update(aliases(r))
    links=[aliases(g) for g in inv+raw]
    while True:
        size=len(locked)
        for keys in links:
            if keys & locked:locked.update(keys)
        if size==len(locked):break
    rejected=Counter();seen=set();rows=[]
    for r in sorted(raw,key=lambda r:str(r.get('replay_id'))):
        keys=aliases(r)
        if len(keys)!=len(IDS):rejected['incomplete_identity']+=1;continue
        if keys & locked:rejected['old_corpus_or_frozen']+=1;continue
        if keys & seen:rejected['duplicate_match_or_view']+=1;continue
        if (not post_patch(r) or r.get('class_name')!='druid' or
            r.get('status')!='ready' or r.get('quality_gate')!='approved' or
            not 1<=int(r.get('player_legend_rank',0))<=1000):
            rejected['status_or_rank']+=1;continue
        try:
            stamp=datetime.fromisoformat(r.get('played_at','').replace('Z','+00:00'))
            valid_stamp=(stamp.tzinfo is not None and datetime(2026,12,11,tzinfo=timezone.utc)<=stamp<datetime(2026,12,14,tzinfo=timezone.utc))
        except (ValueError,AttributeError,TypeError):
            valid_stamp=False
        if not valid_stamp:
            rejected['outside_verified_window']+=1;continue
        deck=Counter()
        for card in r['known_deck']:deck[card['id']]+=int(card['count'])
        e=deck_evidence(deck)
        if not (e['cthun'] and e['arcane_seal'] and e['full_deck'] and e['overlap_max']>=24):
            rejected['wrong_family']+=1;continue
        src=Path(r['samples_path']).resolve(strict=True)
        if not src.is_relative_to(WORK):raise ValueError('Specialist source must use current D: project')
        if r.get('samples_sha256')!=sha(src):raise ValueError('Raw decision checksum failed')
        assignment='test' if is_test(r['match_key']) else 'train'
        if r.get('split',assignment)!=assignment:raise ValueError('Unexpected prior split, review enrollment')
        rows.append(dict(r,split=assignment,overlap=e['overlap_max'],client=str(r['client']),samples_digest=sha(src)))
        seen.update(keys)
    users={part:Counter(g['recorder_key'] for g in rows if g['split']==part and g.get('recorder_key')) for part in ('test','train')}
    return rows,dict(raw=len(raw),excluded=dict(rejected),games=len(rows),test=sum(r['split']=='test' for r in rows),
                     test_recorders=len(users['test']),development_recorders=len(users['train']),
                     shared_recorders=len(set(users['test'])&set(users['train'])),
                     test_games_from_development_recorders=sum(n for k,n in users['test'].items() if k in users['train']),
                     largest_development_recorder_games=max(users['train'].values(),default=0),
                     development=sum(r['split']=='train' for r in rows),holdout_alias_hits_after_filter=0,
                     old_and_protected_alias_union=len(locked),salt=SALT,active_file_sha256=sha(path),
                     clients=Counter(r['client'] for r in rows),patch_evidence=Counter(r.get('patch_evidence','native_build') for r in rows))

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--approved',type=Path,default=WORK/'strict/active/approved.json')
    a.add_argument('--export',action='store_true')
    a.add_argument('--run',type=Path,default=HERE/'split-local')
    a.add_argument('--out',type=Path,default=HERE/'specialist-pack')
    a.add_argument('--reference',type=Path,help='Previous frozen split.json. All four keys and all three partitions must match.')
    args=a.parse_args()
    rows,summary=eligible(args.approved)
    print(json.dumps(summary),flush=True)
    if not args.export:return
    dev_mull=sum(bool(g.get('phases',{}).get('mulligan')) for g in rows if g['split']=='train')
    if summary['development']<MIN_GAMES or summary['test']<1 or dev_mull<MIN_MULL:
        raise SystemExit('Not enough development matches after reserving independent test matches')
    run=args.run.resolve();out=args.out.resolve()
    if not (run.is_relative_to(WORK) and out.is_relative_to(WORK)):
        raise ValueError('Local outputs must remain in the D: project')
    if run.is_relative_to(out) or out.is_relative_to(run):raise ValueError('Never mix private split records and upload pack')
    if (out/'meta.json').exists():raise ValueError('Refusing to overwrite a completed pack')
    run.mkdir(exist_ok=True,parents=True)
    frozen=run/'split.json'
    if frozen.exists():
        prev=read(frozen)
        if prev.get('replays')!=rows:raise ValueError('Inputs changed; choose a separate run directory')
    else:
        write(frozen,dict(summary=summary,replays=rows))
    parts=membership(frozen)
    if args.reference:
        if membership(args.reference)!=parts:raise RuntimeError('Enhanced games do not match the exact original partition')
    write(run/'membership.json',dict(games={k:len(v) for k,v in parts.items()},digest=membership_digest(parts),
                                    reference_sha256=sha(args.reference) if args.reference else None))
    subprocess.run([sys.executable,'-B',str(HERE/'export_bc.py'),'--scope','specialist','--strict',str(frozen),'--out',str(out)],check=True)
    from verify_pack import verify
    check=verify(out)
    if any(check['parts'][k]['games']!=len(parts[k]) for k in ('train','valid')):
        raise RuntimeError('Eligible games and encoded games differ')
    assert sum(p['games'] for p in check['parts'].values())>=MIN_GAMES
    assert sum(p['mulligan_games'] for p in check['parts'].values())>=MIN_MULL
    write(run/'verified.json',dict(**check,frozen_sha256=sha(frozen)))
    print(json.dumps(check),flush=True)
if __name__=='__main__':main()
