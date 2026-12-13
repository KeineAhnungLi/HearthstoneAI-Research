"""Supplement the narrow 1213 shortlist. Do not modify any original replay, sample or split."""
from pathlib import Path
import os,sys,json,hashlib,collections
from concurrent.futures import ProcessPoolExecutor, as_completed
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/'strict'))
import enhance as en
from fetch_hsguru import read,write,sha,st,LEGACY,PRIVATE
DEST=HERE/'extra'
def init():
    en.DEST=DEST
    en.init()
def aliases(g):return {(k,str(g[k]).strip().lower()) for k in PRIVATE if g.get(k)}
def fingerprint(d):return sha(json.dumps(d,sort_keys=True,separators=(',',':')).encode())
EXTRA={'4828aca23f753588ab1aaf231ba63252968031dcaa342e2be92c75ce7455a48a':'mirrornotitans',
'8516ade8831e53aa7005b0850bbbf0b1d17fa7d86bb9b74138dfa3a76ea254ad':'livingone',
'0f7ce5e25b329f263f31168f2ef31067e061c7dea62aae2418a8a4f7b70f22c8':'livingzero'}
def select():
    archive=read(LEGACY/'general-policy-1122/corpus.json')['games']
    raw=read(st.CORPUS/'raw-inventory.json')
    inv=read(st.CORPUS/'ssr-inventory.json')
    index={r['source_sha256']:r for r in raw}
    held=[r for p in ['diamond_plus','enhanced'] for r in read(ROOT/'strict'/p/'approved.json')['replays']]
    old=read(ROOT/'strict/legacy_plus/approved.json')['replays']
    member=read(ROOT/'model/specialist-pack-membership.json')
    dev={r['replay_id']for r in member['valid']}
    no_rec={x['recorder_key'] for x in old if x['replay_id'] in dev}
    external_rec={r['recorder_key'] for r in held}
    locked={(k,str(v).strip().lower())for k,vs in st.protected_fields().items()for v in vs}
    for r in [g for g in archive if g['split']!='train']+held+old:locked.update(aliases(r))
    links=[aliases(g) for g in raw+inv+archive]
    while True:
        n=len(locked)
        for group in links:
            if not group.isdisjoint(locked):locked.update(group)
        if n==len(locked):break
    selected=[];counts=collections.Counter()
    for g in archive:
        if g['split']!='train' or g['class_name']!='mage':continue
        d={x['id']:int(x['count']) for x in g['known_deck']}
        if fingerprint(d) not in EXTRA:continue
        extra=EXTRA[fingerprint(d)]
        x=index[g['source_sha256']]
        row=dict(g,provider_id=x['provider_id'],client=str(x['client']),recorded_deck=d,
                 played_at=x['played_at'],status='ready',quality_gate='approved',
                 player_legend_rank=None,overlap=st.deck_evidence(d)['overlap_max'],
                 patch_evidence='historical_legacy_train',extra_family=extra)
        z=aliases(row)
        if not g.get('recorder_key') or g['recorder_key'] in no_rec or len(z)!=4 or not z.isdisjoint(locked):
            counts['blocked']+=1;continue
        row['separate_recorder_branch']=g['recorder_key'] in external_rec
        if row['separate_recorder_branch']:
            assert extra in ('livingone','livingzero')
            counts['living_personal_only']+=1
        path=st.local(x['path']);assert sha(path.read_bytes())==g['source_sha256']
        row.update(xml_path=str(path),samples_sha256=sha(Path(g['samples_path']).read_bytes()))
        counts[extra]+=1;selected.append(row);locked.update(z)
    print(counts,flush=True)
    assert len(selected)>0
    return selected
if __name__=='__main__':
    DEST.mkdir(parents=True,exist_ok=True)
    games=select()
    write(DEST/'candidates.json',{'replays':games})
    stats=collections.Counter();results=[]
    with ProcessPoolExecutor(max_workers=3,initializer=init) as pool:
        tasks=[pool.submit(en.work,(g,g)) for g in games]
        for future in as_completed(tasks):
            rr=future.result()
            results.append(rr['entry']);stats.update(rr['report'])
            print(len(results),dict(stats),flush=True)
    write(DEST/'approved.json',{'replays':sorted(results,key=lambda g:g['replay_id']),'stats':dict(stats)})
