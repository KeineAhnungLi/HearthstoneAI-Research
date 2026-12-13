"""Select historical development matches only. Never change or open sealed labels."""
from pathlib import Path
from collections import Counter
import json,sys
import fetch_hsguru as ingest
from fetch_hsguru import read,write,sha,st,OUT,LOCAL,LEGACY
from concurrent.futures import ProcessPoolExecutor,as_completed
DEST=OUT/'legacy'
def select():
    raw=read(st.CORPUS/'raw-inventory.json')
    index={r['source_sha256']:r for r in raw}
    inv=read(st.CORPUS/'ssr-inventory.json')
    old=read(LEGACY/'general-policy-1122/corpus.json')['games']
    protected=st.protected_fields()
    def aliases(r):return {(key,str(r[key]).lower()) for key in ingest.PRIVATE if r.get(key)}
    locked={(key,str(x).lower()) for key,arr in protected.items() for x in arr}
    for r in old:
        if r['split']!='train':locked.update(aliases(r))
    links=[aliases(r) for r in raw+inv+old]
    while True:
        n=len(locked)
        for z in links:
            if z&locked:locked.update(z)
        if len(locked)==n:break
    seen=set();picked=[];counts=Counter()
    for g in old:
        if g['split']!='train' or g['class_name']!='mage':continue
        deck={c['id']:c['count'] for c in g['known_deck']}
        de=st.deck_evidence(deck)
        if not (de['full_deck'] and de['overlap_max']>=24 and de['barrage'] and de['burn_engine']):
            counts['family_mismatch']+=1;continue
        x=index.get(g['source_sha256'],{})
        a=aliases(g)|aliases(x)
        if len(a)!=4 or a&locked or seen&a:
            counts['identity_or_reserved']+=1;continue
        xml=st.local(x['path'])
        assert sha(xml.read_bytes())==g['source_sha256']
        row=dict(g,provider_id=x['provider_id'],xml_path=str(xml),client=str(x['client']),overlap=de['overlap_max'],played_at=x['played_at'],status='ready',quality_gate='approved',player_legend_rank=None,recorded_deck=deck,samples_sha256=sha(Path(g['samples_path']).read_bytes()),patch_evidence='historical_legacy_train')
        picked.append(row);seen.update(a)
    assert not locked&seen
    print('training source games',len(picked),counts,'protected hits retained',len(seen&locked),flush=True)
    return picked
def add_december(selected):
    old=read(LOCAL/'four-lanes-1202/ingest/live/new-replays.json')['replays']
    locked=st.protected_fields()
    for g in selected:
        for k in ingest.PRIVATE:locked.setdefault(k,set()).add(g[k])
    db=ingest.database()
    for x in old:
        if x.get('deck')!='Burn Mage' or x.get('mode')!='Ranked Standard':continue
        ext=x['external_id']
        p=LOCAL/f'four-lanes-1202/ingest/live/downloads/firestone/{ext}/firestone/{ext}/source.xml'
        meta=read(p.with_name('download.json'))['metadata'];h,_=st.xml_header(p,meta);deck=h['deck']
        de=st.deck_evidence(deck)
        row=dict(provider_id='firestone:'+ext,source_sha256=x['source_sha256'],replay_id=x['replay_id'],match_key=h['match_key'],xml_path=str(p),client=h['client'],player_id=h['player_id'],recorded_deck=deck,played_at=h['played_at'],overlap_max=de['overlap_max'],rank_status=x['rank'],player_legend_rank=None,patch_evidence='historical_1202_not_current')
        assert h['player_class']=='mage' and h['game_type']=='7' and h['format']=='2'
        assert sha(p.read_bytes())==row['source_sha256'] and h['match_key']==x['match_key']
        if st.blocked(row,locked) or not (de['full_deck'] and de['overlap_max']>=24 and de['barrage'] and de['burn_engine']):continue
        r=ingest.clean(row,db,DEST/'base')
        if r['status']!='ready':continue
        selected.append(dict(r,xml_path=str(p),recorded_deck=deck,origin='december_2',split='train'))
        for k in ingest.PRIVATE:locked.setdefault(k,set()).add(r[k])
    return selected
if __name__=='__main__':
    data=add_december(select())
    write(DEST/'candidates.json',dict(replays=data))
    write(DEST/'approved.json',dict(replays=data))
    print('all',len(data),Counter((r['client'],r['provider_id'].split(':')[0]) for r in data),flush=True)
