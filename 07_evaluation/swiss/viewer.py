from analysis_league import *
def build(n=10):
    s,table,fixtures,controls=analyze(n);roster=load(HOME/'frozen.json')['entrants']
    cardnames={}
    uri=(BUILD/'data/catalog.sqlite').resolve().as_uri()+'?mode=ro'
    with sqlite3.connect(uri,uri=True) as db:
        for blob, in db.execute('select data from cards'):
            card=json.loads(blob);cardnames[card['id']]=card['name']or card['id']
    for r in table:
        x=roster[r['id']]
        r['cards']=[(cardnames.get(k,k),v) for k,v in Counter(x['cards']).items()]
    verbs={'play':'打出','attack':'攻击','hero_power':'技能','end_turn':'结束回合','prepare':'预备','activate':'启动','mulligan':'换掉','choose':'选择','trade':'交易'}
    actors={r['id']:r['name']for r in table}
    def action(a):
        _,tag,source,target,selected,placement,branch,_=a
        word=verbs.get(tag,tag)
        if tag=='mulligan' and not selected:return '全部保留'
        return word+(' '+cardnames.get(source,source)if source else '')+(' → '+cardnames.get(target,target)if target else '')+(' '+'、'.join(cardnames.get(x,x or '未知') for x in selected) if selected else '')+(' · 分支 '+str(branch)if branch is not None else '')+(' · 位置 '+str(placement)if placement is not None else '')
    def compact(path,g=None):
        x=load(path)
        if g:
            assert all(x[k]==g[k] for k in ['winner','order','seed','first','opening','turn','steps']) and len(x['trace'])==g['steps']
        def line(z):
            turn,i,phase,a,bc,reason,ours,theirs,mana,count,_=z
            if phase=='mulligan':return [turn,i,'完成换牌',None,None,ours,theirs,mana]
            if phase=='choice':return [turn,i,'完成选择',None,None,ours,theirs,mana]
            return [turn,i,action(a),action(bc)if bc else None,reason if bc else '',ours,theirs,mana]
        return [line(z)for z in x['trace']]
    games={};control={}
    for m in fixtures:
        for g in m['games']:
            path=HOME/'league'/f"r{m['round']:02d}"/g['file']
            games[g['file']]=dict(round=m['round'],players=g['order'],first=g['first'],win=g['winner'],seed=g['seed'],trace=compact(path,g))
    for x in controls:
        control[x['id']+'/'+x['file']]=dict(**x,trace=compact(HOME/'ablation'/x['id']/x['file']))
    payload=json.dumps(dict(stats=s,table=table,games=games,ctrl=control),ensure_ascii=False,separators=(',',':')).encode()
    html=(HOME/'board.tmpl').read_text(encoding='utf8').replace('__PAYLOAD__',base64.b64encode(gzip.compress(payload,compresslevel=5,mtime=0)).decode())
    path=HOME/('瑞士轮战报.html' if n==10 else 'temp/preview.html')
    path.write_text(html,encoding='utf8')
    print(path.name,len(games),len(control),path.stat().st_size)
if __name__=='__main__':build(int(sys.argv[1])if len(sys.argv)>1 else 10)
