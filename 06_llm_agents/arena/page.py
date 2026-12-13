from pathlib import Path
import csv,json,sqlite3,re,html
from collections import Counter
from contextlib import closing
here=Path(__file__).resolve().parent
root=here.parents[1]/'07_evaluation/swiss'
read=lambda f:json.loads(f.read_bytes())
names={r['id']:r['name'] for r in read(root/'standings.json')['table']}
with closing(sqlite3.connect((here.parents[1]/'01_engine/data/catalog.sqlite').resolve().as_uri()+'?mode=ro',uri=True))as db:
    titles={q['id']:q['name']for b, in db.execute('select data from cards') for q in (json.loads(b),)}
titles.update(CATA_489='奥术涌流（完整）',CATA_489t='奥术涌流（单体）',CATA_489t2='奥术涌流（群体）',HERO_08bp='火焰冲击',HERO_11='血 DK',HERO_10='恶魔猎手',HERO_08='法师')
acts=dict(play='打出',activate='启动',choose='选择',attack='攻击',prepare='预备',end_turn='结束回合',hero_power='英雄技能',trade='交易',mulligan='换牌')
def describe(x):
    kind,s,t,sel,*_=x
    return (acts.get(kind,kind)+' '+titles.get(s,s or '')+','.join(titles.get(i,i or '')for i in sel)+(' → '+titles.get(t,t)if t else '')).strip()
rows=[]
for game in read(root/'experiments/choices.json'):
    d=game['decision'];proof=read(root/'audit-lethal'/('search-'+game['file']+'.json'))['hits'][0]
    assert proof['outcomes'][-1][1][int(proof.get('current')[1])][2]=='WON'
    rows.append(dict(file=game['file'],round=int(game['round'][1:]),name=names[game['mage']],opp=names[game['op']],step=d['step'],turn=(d['half']+1)//2,
                     mana=d['mana'],enemy=proof['current'][7],orig=describe(d['played']),source=d['reason'],
                     rank=d['rank'][0],n=d['legal'],plan='　→　'.join(describe(t['action'])for t in game['line']if t['step']>=d['step'])))
with (root/'16局漏斩.csv').open('w',encoding='utf-8-sig',newline='')as f:
    w=csv.writer(f);w.writerow('文件 轮次 选手 对手 首处分歧步 己方回合 剩余法力 起点对手血甲 实战动作 来源 替代动作排名 候选数 实测获胜路线'.split())
    w.writerows(r.values()for r in rows)
checks=read(here/'verification.json')
for v in checks:v['mode']='codex'
if (here/'api/verification.json').exists():
    checks+= [dict(x,mode='api') for x in read(here/'api/verification.json')]
games=[];totals=Counter()
for v in checks:
    folder=(here/f"side{v['seat']}") if v['mode']=='codex' else (here/'api'/f"g{v['seat']}")
    g=read(folder/(v['key']+'.json'))
    label=dict(K='血 DK',DH='寻罪克瞎',M='直伤法')[v['key']]
    shots=[]
    for z,a in zip(v['details'],g['trace'],strict=True):
        act=a['move'];src=z['src'];ref={c['ref']:c for c in z['cards']}
        def fmt(s):
            s=re.sub(r'^(\w+)',lambda t:acts.get(t[0],t[0]),s)
            for k,mv in ref.items():
                if v['mode']=='codex' and mv['id'] in ('CATA_489','CATA_489t','CATA_489t2'):
                    s=s.replace(k+'奥术涌流',k+titles[mv['id']])
            return re.sub(r'\be\d+(?![0-9])','',s)
        def board(s):
            for word,zh in ((' hero[','\n英雄　'),(' field[','\n场面　'),(' power[','\n技能　'),(' weapon[','\n武器　'),(' hand[','\n手牌　'),(' offer[','\n选项　'),(' secret[','\n奥秘　'),(' exhausted',' 已用'),(' lifesteal',' 吸血'),(' dormant',' 休眠'),(' taunt',' 嘲讽'),(' shield',' 圣盾'),(' frozen',' 冻结'),(' prepared',' 已预备'),(' reborn',' 复生'),(' rush',' 突袭'),(' charge',' 冲锋'),(' elusive',' 扰魔'),(' preparing',' 预备中'),(']',''),('|',' · ')):
                s=s.replace(word,zh)
            return fmt(s)
        reply=a['reply'];why=reply['why']
        if a['side']=='V6':
            why=dict(bc='模型选择',proof='斩杀搜索',tempo='节奏搜索',closing='收尾搜索',model='模型选择',plan='续走路线').get(why,why)
            if reply['base']!=reply['index']:why+='　·　原模型选 '+fmt(a['options'][reply['base']]['move'])
        shots.append(dict(turn=(a['half']+1)//2,who=a['side'],action=fmt(act),why=why,board=[board(z)for z in a['public']['state']],
            choices=[fmt(z['move'])for z in a['options']],ix=reply['index'],txt=list(dict.fromkeys(titles.get(x['id'],x['nm'])+'　'+x['txt']for x in z['cards']if x['txt']))))
    result={'WON':'胜','LOST':'负','TIED':'平'}[v['result']]
    games.append(dict(mode=v['mode'],title=label+' · '+('先手'if v['first']else '后手'),outcome=result,baseline='胜' if v['control']else '负',
        seed=g['seed'],picks=v['choices'],id=v['key']+str(v['seat']),deck=g['trace'][0 if g['trace'][0]['side']=='Astra'else 1]['public']['starting_list'],trace=shots))
    totals[result]+=1
games.sort(key=lambda g: ['M1','M0','DH0','DH1','K0','K1'].index(g['id']))
meta=read(here/'api/usage.json') if (here/'api/usage.json').exists() else {'cost':0}
data=json.dumps([{k:[g for g in games if g['mode']==k]for k in ('api','codex')},rows,meta],ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
template=(here/'viewer.tmpl').read_text('utf8')
(root/'Astra与法师复盘.html').write_text(template.replace('@@DATA@@',data).replace('@@RECORD@@',str(totals['胜'])+' 胜 '+str(totals['负'])+' 负'),'utf8')
print(totals,'rows',len(rows),'moves',sum(len(g['trace'])for g in games),'choices',sum(g['picks']for g in games))
