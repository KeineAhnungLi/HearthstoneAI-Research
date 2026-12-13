"""Build a local-only deck registry and the anonymous training subset. Nothing here is uploaded except the explicit bundle."""
from pathlib import Path
from collections import Counter,defaultdict
import json,sys,os,sqlite3,hashlib
HERE=Path(__file__).resolve().parent
R=HERE.parent
sys.path[:0]=[str(R/'model'),str(R/'strict')]
from hearthstone.deckstrings import Deck
def read(path):return json.loads(Path(path).read_bytes())
def sig(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(path,x):
    p=path.with_suffix('.tmp');p.write_text(json.dumps(x,indent=2,ensure_ascii=False),encoding='utf8');os.replace(p,path)
def deck(g):
    a=tuple(sorted(e['id'] for e in g['known_deck']for _ in range(int(e['count']))))
    assert len(a)==30
    return a
def targets():
    refs=read(R/'source/lists.json')
    guide={tuple(sorted(x['cards'])):k for k,x in refs.items()}
    listed=list(guide)
    rows={k:read(R/'strict'/k/'approved.json')['replays']for k in ['enhanced','diamond_plus','legacy_plus']}
    rows['more']=read(HERE/'extra/approved.json')['replays']
    for a in rows.values():
        for d,n in Counter(map(deck,a)).most_common():
            if d not in listed:listed.append(d)
    ids={d:'m%02d'%(i+1) for i,d in enumerate(listed)}
    names=['单林地双舞者','双林地双舞者','双林地单舞者','宝珠冰轮','寒冰箭双宝珠血法','双融冰','活体烈焰图书管理员','镜像维度','双灼烧双宝珠血法','钥匙冰轮','钥匙舞者','血法舞者','双融冰血法','暴风雪法力风暴','双林地无灼烧','血法钥匙','双融冰双宝珠','圆盘法力风暴','蓝龙誓言石','双宝珠魔翼鸦','圆盘舞者','双镜像寒冰箭','寒冰箭单宝珠血法','寒冰箭冰轮','双私运者','圆盘寒冰箭','暴风雪双灼烧','寒冰箭双舞者','双冰轮无魔翼鸦','活体烈焰单弹幕','寒冰箭镜像无泰坦','活体烈焰无弹幕']
    assert len(names)==len(ids)==32
    mem=read(R/'model/specialist-pack-membership.json')
    split={g['replay_id']:sp for sp,rs in mem.items() for g in rs}
    groups=defaultdict(list);seen=set()
    identity=('source_sha256','match_key','provider_id','replay_id')
    for k,rs in rows.items():
        for g in rs:
            keys={(f,g[f].lower())for f in identity}
            assert not keys&seen and len(keys)==4 and g.get('recorder_key') and g['quality_gate']=='approved'
            seen.update(keys)
            if k=='legacy_plus':sp=split[g['replay_id']]
            elif k=='more':sp='personal' if g.get('separate_recorder_branch') else 'train'
            else:sp='fresh'
            groups[sp].append(g)
    rec={k:{g['recorder_key']for g in gs} for k,gs in groups.items()}
    assert not (rec['train'] & (rec['valid']|rec['fresh']|rec['personal']))
    assert not (rec['valid'] & (rec['personal']|rec['fresh']))
    assert rec['personal']<=rec['fresh']
    with sqlite3.connect((R.parent/'repair-1212/v3722r302/hearthstone/data/catalog.sqlite').as_uri()+'?mode=ro',uri=True) as c:
        db={x['id']:x for (s,) in c.execute('select data from cards') for x in [json.loads(s)]}
    def diff(d,t):return [db[k]['name']for k in (Counter(d)-Counter(t)).elements()]
    pop=[];main=listed[0]
    for i,d in enumerate(listed):
        guide_key=guide.get(d)
        deckcode=Deck();deckcode.heroes=[637];deckcode.format=2
        deckcode.cards=sorted((db[k]['dbfId'],int(v)) for k,v in Counter(d).items())
        code=deckcode.as_deckstring
        if isinstance(code,bytes):code=code.decode()
        if guide_key:code=refs[guide_key]['code']
        assert sorted(Deck.from_deckstring(code).cards)==sorted(deckcode.cards)
        sets={k:[g for g in gs if deck(g)==d]for k,gs in groups.items()}
        tr=sets['train']+sets['personal']
        item=dict(id=ids[d],name=names[i],cards=list(d),code=code,plus=diff(d,main),minus=diff(main,d),
           guide=bool(guide_key),reference=guide_key,train=len(tr),valid=len(sets['valid']),fresh=len(sets['fresh']),
           recorders=len({g['recorder_key']for g in tr}),personal=('FIR_929' in d and 'TLC_226' in d),
           legal_flags=[k for k in set(d)if not db[k].get('standardLegal')])
        pop.append(item)
    return pop,groups,ids
def encode(pop,groups,ids):
    import export_bc as bc
    import deck_policy
    import torch,numpy as np
    from strict_mage import blocked,protected_fields
    sys.path.append(str(bc.SS));torch.set_num_threads(1)
    exclusions=protected_fields()
    vocab=read(R/'model/specialist-pack/vocab.json')
    assert all('card:'+k in vocab for t in pop for k in t['cards'])
    all_rep=read(bc.OLD/'turn-replacements.json')
    dest=HERE/'private_pack';dest.mkdir(exist_ok=True)
    stats=Counter();entries=[];chunks=[];batch=[];group=[];phases=Counter()
    def flush():
        chunks.append(bc.pack(batch,dest/f'train-{len(chunks):02d}.npz'));batch.clear()
    for g in groups['train']+groups['personal']:
        assert not blocked(g,exclusions) and sig(Path(g['samples_path']))==g['samples_sha256']
        a=ids[deck(g)]
        rep={'excluded':all_rep.get(g['replay_id'],{}).get('excluded',[])}
        n=0
        for v,label in bc.game_rows(g,rep,stats):
            try:row=deck_policy.encode(v,vocab,label,consequences=True)
            except (TypeError,KeyError,ValueError):stats['unresolved_input']+=1;continue
            phases[v['context']['phase']]+=1
            batch.append(row);n+=1;group.append(len(entries))
            if len(batch)==2048:flush()
        if n:entries.append((a,n,g['recorder_key']))
    if batch:flush()
    assert not stats['oracle_rows']
    # Each game contributes a single anonymous integer; no recorded game IDs, actors, dates or original labels are sent.
    counts=Counter(k for k,n,r in entries)
    for t in pop:
        a=t['id']
        t['train']=counts[a]
        t['recorders']=len({r for k,n,r in entries if k==a})
        t['exact_actions']=sum(n for k,n,r in entries if k==a)
    out=[]
    for t in pop:
        cards=Counter(t['cards'])
        other={u['id']:sum((cards&Counter(u['cards'])).values())for u in pop if u['personal']==t['personal']}
        selected=[i for i,(k,n,r)in enumerate(entries)if other.get(k,0)>=24]
        assert selected,t
        affinities=[other.get(k,0) if i in selected else 0 for i,(k,n,r) in enumerate(entries)]
        # Counterbalance prolific recorders within the same source list.
        owner_counts=Counter((k,rec) for k,n,rec in entries)
        inv=[round(1/owner_counts[k,rec]**.5,6) if affinities[i] else 0 for i,(k,n,rec)in enumerate(entries)]
        out.append(dict(id=t['id'],cards=sorted(cards.items()),affinity=affinities,scale=inv))
        t.update(donors=len(selected),rows=sum(entries[j][1]for j in selected),max_match=max(affinities))
    dump(dest/'profiles.json',dict(groups=group,chunks=chunks,targets=out,counts=dict(counts)))
    dump(HERE/'targets.json',pop)
    summary=dict(train_games=len(entries),decisions=len(group),phases=phases,filters=stats,splits={k:len(v)for k,v in groups.items()},
        lists=len(pop),exact=sum(t['train']>0 for t in pop),transfer=sum(t['train']==0 for t in pop),personal=sum(t['personal'] for t in pop))
    dump(HERE/'train_summary.json',summary)
    print(summary,flush=True)
if __name__=='__main__':
    data,groups,ids=targets()
    print([(t['id'],t['train'],t['fresh'],t['legal_flags']) for t in data],flush=True)
    if '--lists' in sys.argv:dump(HERE/'preview.json',data)
    else:encode(data,groups,ids)
