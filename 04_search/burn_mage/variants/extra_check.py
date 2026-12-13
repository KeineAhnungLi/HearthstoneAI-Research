"""Independent historical diagnostic for the 0-Barrage deck only. No changes to frozen lists, splits or models."""
from pathlib import Path
import sys,os,collections,json
from extend import HERE,ROOT,LEGACY,st,read,write,sha,en,aliases
from fetch_hsguru import clean
from collections import Counter
def run():
    targets=read(HERE/'targets.json')
    archived=read(LEGACY/'general-policy-1122/corpus.json')['games']
    raw=read(st.CORPUS/'raw-inventory.json');inv=read(st.CORPUS/'ssr-inventory.json')
    index={g['source_sha256']:g for g in raw}
    fixed=sum((read(ROOT/'strict'/p/'approved.json')['replays']for p in ('legacy_plus','diamond_plus','enhanced')),[])+read(HERE/'extra/approved.json')['replays']
    blocked={(k,str(v).lower())for k,a in st.protected_fields().items()for v in a}
    for g in fixed+archived:blocked.update(aliases(g))
    links=[aliases(g)for g in inv+raw+archived]
    while True:
        n=len(blocked)
        for r in links:
            if r&blocked:blocked.update(r)
        if n==len(blocked):break
    people={g['recorder_key'] for g in fixed}
    dest=HERE/'check_m32';dest.mkdir(exist_ok=True)
    en.DEST=dest;en.init();items=[]
    try:
        for row in inv:
            if row.get('family')!='Burn Mage' or row['status']!='ready' or len(aliases(row))!=4 or aliases(row)&blocked or not row.get('recorder_key')or row['recorder_key']in people:continue
            if row['provider']!='firestone' or str(row['format'])!='2' or str(row['game_type'])!='7':continue
            source=index[row['source_sha256']];p=st.local(source['path'])
            assert sha(p.read_bytes())==row['source_sha256']
            h,_=st.xml_header(p,read(p.with_name('download.json'))['metadata'])
            if h['deck']!=dict(Counter(targets[31]['cards'])):continue
            assert h['match_key']==row['match_key']and h['player_class']=='mage'
            g=dict(row,xml_path=str(p),player_id=h['player_id'],recorded_deck=h['deck'],overlap_max=30,rank_status='historical_unranked_evidence',player_legend_rank=None,patch_evidence='archived_only')
            a=clean(g,en.db,dest/'export')
            assert a['recorder_key']==row['recorder_key']and a['quality_gate']=='approved'
            b=en.work((a,g))['entry'];items.append(b);blocked.update(aliases(g))
        write(dest/'manifest.json',dict(replays=items))
    finally:en.b.close()
    if not items:
        print('no eligible extra evidence');return
    sys.path.insert(0,str(ROOT/'model'))
    from export_bc import game_rows
    from deck_policy import PolicyRunner
    import torch
    torch.set_num_threads(1)
    baseline=PolicyRunner(ROOT/'kaggle/specialist/result/bc/best.pt')
    new=PolicyRunner(HERE/'weights/m32/best.pt')
    totals=Counter(games=len(items),recorders=len({g['recorder_key']for g in items}))
    for g in items:
        for v,y in game_rows(g,{},Counter()):
            totals['n']+=1;totals['old']+=int(baseline.choose(v)['action_index']==y)
            totals['adapted']+=int(new.choose(v)['action_index']==y)
    print(totals,flush=True);write(dest/'result.json',dict(totals))
if __name__=='__main__':run()
