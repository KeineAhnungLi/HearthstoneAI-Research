"""Build one offline Chinese comparison file. Only reconciled, real outputs can be published."""
from pathlib import Path
from collections import Counter
import sqlite3,zipfile,json,hashlib,argparse
A=Path(__file__).resolve().parent
D=A.parents[1]
R=D/'repair-1212/v3722r302'
def read(p):return json.loads(p.read_text('utf-8-sig'))
def must(flag,msg):
    if not flag:raise ValueError(msg)
def catalog():
    db=(R/'hearthstone/data/catalog.sqlite').resolve()
    with sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1',uri=True) as con:
        names={k:v for k,v in con.execute("SELECT id,json_extract(data,'$.name') FROM cards") if v}
    for deck in read(D/'dh-pilot-1212/diagnostics/meta-1213/lists.json').values():
        names.update(zip(deck['cards'],deck['card_names']))
    names.update({'HERO_06bp':'变形','HERO_10bp':'恶魔之爪','HERO_02bp':'图腾召唤','GAME_005':'幸运币'})
    return names
def compact_game(g,names,words,events,traces,missing):
    def card(cid):
        if not cid:return '未标识卡牌'
        if cid in names:return names[cid]
        if cid.startswith('CORE_') and cid[5:] in names:return names[cid[5:]]
        missing.add(cid)
        return cid
    def line(kind,src,tgt,selected):
        opts='、'.join(map(card,selected))
        target=' → '+card(tgt) if tgt else ''
        if kind=='mulligan':return ('换掉 '+opts if selected else '全部保留')
        if kind=='end_turn':return '结束回合'
        if kind=='attack':return card(src)+' 攻击 '+card(tgt)
        if kind=='choose':return '选择 '+(opts or (card(src) if src else '选项编号见右侧'))
        if kind=='hero_power':return '英雄技能 '+(card(src) if src else '')+target
        verb={'play':'打出','activate':'使用地标','trade':'交易','prepare':'准备'}.get(kind,kind)
        return verb+' '+card(src)+target+(' · '+opts if opts else '')
    rows=[]
    for t,actor,i,n,key,kind,src,tgt,sel in g['trace']:
        what=line(kind,src,tgt,sel)
        word=words.setdefault(what,len(words))
        rec=(t,actor,i,n,word)
        rows.append(events.setdefault(rec,len(events)))
    must(len(rows)==g['steps'],'wrong number of steps')
    must(g['result'] in ['WON','LOST','TIED'],'unfinished match')
    return [g['result'][0],traces.setdefault(tuple(rows),len(traces))]
def compare(a,b):
    must(a['opening']==b['opening'] and a['first']==b['first'] and a['seat']==b['seat'],'Unpaired opening')
    diff=next((i for i,(u,v) in enumerate(zip(a['trace'],b['trace'])) if u!=v),None)
    if diff is None:
        return [-1,'same' if len(a['trace'])==len(b['trace']) and a['result']==b['result'] else 'uncertain']
    u=a['trace'][diff];v=b['trace'][diff]
    if u[1]!=a['seat'] or u[0:2]!=v[0:2] or u[3]!=v[3]:return [diff,'uncertain']
    return [diff,{'mulligan':'mulligan','choose':'choice'}.get(u[5],'action')]
def shrink(offline):
    def cut(section):
        return dict(decisions=section['decisions'],matches=section['matches'],
                    **{dst:section.get(src,{}).get('top1') for src,dst in [('general','general'),('mixed','joint'),('specialist','specialist')]})
    return {'matches':offline['test_matches'],'all':cut(offline['all']),**{k:cut(s) for k,s in offline['by_phase'].items()}}
def build(out,offline,path):
    res=read(out/'results.json'); rev=read(out/'paired-review.json'); clean=read(out/'reconciled.json')
    frozen=read(out/'frozen.json')
    meta=read(out/'protocol.json')
    actions=read(offline)
    must(actions.get('old_holdout_used') is False,'Historical test set is not allowed')
    labels=frozen['labels']
    must({'joint','specialist','general','old'}==set(labels),'Only complete four-arm results can be published')
    must(rev['left']=='joint' and rev['right']=='specialist','Expected primary joint vs specialist')
    for k in ['joint','general','specialist']:
        record=actions['training']['mixed' if k=='joint' else k]
        must(meta['weights'][k]['source_sha256']==record['checkpoint_sha256'],'Mismatched offline checkpoint '+k)
    names=catalog();words={};events={};traces={};missing=set()
    fixed=[];direct=[];failed=[];total=0
    with zipfile.ZipFile(out/'paired-traces.zip') as z:
        members=set(z.namelist())
        must(json.loads(z.read('results.json'))==res,'stale results')
        def get(seed,opp,seat,label):
            fn=f'{seed}-{opp}-{seat}-{label}.json'
            if fn not in members:return None
            row=json.loads(z.read(fn))
            must([row[k] for k in ('seed','rival','seat','label')]==[seed,opp,seat,label],fn)
            return row
        def compact(g):return compact_game(g,names,words,events,traces,missing)
        for seed,opp in frozen['seeds']:
            if opp.startswith('direct_'):
                pair=[get(seed,opp,seat,'specialist') for seat in (1,2)]
                total+=sum(x is not None for x in pair)
                if not all(pair):failed.append([seed,opp]);continue
                must(pair[0]['opening']==pair[1]['opening'] and pair[0]['first']==pair[1]['first'],'Invalid direct pair')
                diff=next((i for i,(u,v) in enumerate(zip(pair[0]['trace'],pair[1]['trace'])) if u!=v),-1)
                phase='same'
                if diff>=0:
                    u=pair[0]['trace'][diff];v=pair[1]['trace'][diff]
                    phase={'mulligan':'mulligan','choose':'choice'}.get(u[5],'action') if u[:2]==v[:2] and u[3]==v[3] else 'uncertain'
                elif pair[0]['steps']!=pair[1]['steps']:phase='uncertain'
                direct.append([seed,pair[0]['first'],compact(pair[0]),compact(pair[1]),[diff,phase]]);continue
            pair=[{k:get(seed,opp,seat,k) for k in labels} for seat in (1,2)]
            total+=sum(bool(g) for games in pair for g in games.values())
            if not all(g for games in pair for g in games.values()):failed.append([seed,opp]);continue
            for games in pair:
                g=games['joint']
                diff={k:compare(games[k],games['specialist']) for k in labels if k!='specialist'}
                fixed.append([seed,opp,g['seat'],g['first'],{k:compact(h) for k,h in games.items()},diff])
    must(total==clean['complete'],'Receipt mismatch')
    must(len(fixed)==res['all']['joint']['games'],'Missing fixed-opponent pairs')
    must(2*len(direct)==res['head_to_head_only']['games'],'Missing mirror pairs')
    flips=sum({p[4]['joint'][0],p[4]['specialist'][0]}=={'L','W'} and p[5]['joint'][1]!='uncertain' for p in fixed)
    must(flips==sum(rev['flips'].values()),'Flip count mismatch')
    summary={'results':res,'offline':shrink(actions),'review':{k:rev[k] for k in ('all','first_divergence','by_opponent','head_to_head_specialist_minus_half')},
             'version':meta['version'],'fixed':fixed,'direct':direct,'events':list(events),'traces':list(traces),'words':list(words),'failed':failed,
             'missing':sorted(missing)}
    html=(A/'compare_page.template.html').read_text(encoding='utf8')
    must(html.count('__DATA__')==1,'Template marker missing')
    safe=json.dumps(summary,ensure_ascii=False,separators=(',',':')).replace('&','\\u0026').replace('<','\\u003c').replace('>','\\u003e')
    must(path.resolve().is_relative_to(A.parent) and path.suffix.lower()=='.html','Write to D: project directory only')
    path.write_text(html.replace('__DATA__',safe),encoding='utf8')
    print(json.dumps(dict(file=str(path),fixed_comparisons=len(fixed),direct_games=len(direct)*2,flips=flips,
                          excluded_seeds=len(failed),records=len(events),phrases=len(words),traces=len(traces),
                          unknown_ids=sorted(missing),bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest()),ensure_ascii=False))
def test():
    c=catalog();words={};events={};traces={};missing=set();steps=0
    for p in sorted((A/'check1').glob('17*.json')):
        g=read(p);other=read(A/'checkredacted'/p.name)
        tup=compact_game(g,c,words,events,traces,missing)
        must(tup==compact_game(other,c,words,events,traces,missing),'Encoding mismatch')
        must(compare(g,other)==[-1,'same'],'Replay diverged')
        steps+=g['steps']
    must(steps==434,'wrong reference set')
    print('Verified old six matches, steps',steps,'unique traces',len(traces),'phrases',len(words),'unknown',sorted(missing))
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--out',type=Path,default=A/'paired/output')
    ap.add_argument('--offline',type=Path,default=A.parent/'model/comparison-local/paired.json')
    ap.add_argument('--html',type=Path,default=A/'克德对照复盘.html')
    ap.add_argument('--check',action='store_true')
    args=ap.parse_args()
    if args.check:test()
    else:build(args.out,args.offline,args.html)
