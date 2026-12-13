"""Standalone comparison of the first divergences. No assets, network, or hidden observations."""
import sqlite3, json, html
from collections import Counter
from pathlib import Path
root=Path(__file__).resolve().parent
dr=root.parent/'druid-1213/search-dh/next'
def load(p):return json.loads(p.read_bytes())
db=root.parent/'repair-1212/v3722r302/hearthstone/data/catalog.sqlite'
with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as c:
    names={x['id']:x['name'] for (s,) in c.execute('select data from cards') for x in [json.loads(s)]}
names.update({'HERO_06':'德鲁伊','HERO_10':'恶魔猎手','HERO_08':'法师','HERO_02':'萨满','HERO_06bp':'变形','HERO_08bp':'火焰冲击','HERO_10bp':'恶魔之爪'})
op={'choose':'选择','end_turn':'结束回合','play':'打出','attack':'攻击','mulligan':'换走','prepare':'预备','activate':'使用地标','hero_power':'英雄技能'}
outcome={'WON':'胜','LOST':'负','TIED':'平'}
def title(k):return str(names.get(k,k)) if k else ''
def step(o):
    act,src,dst,sel=o
    return ('全留' if act=='mulligan' and not sel else op.get(act,act)+' '+title(src))+(' → '+title(dst) if dst else '')+('、'.join(title(x) for x in sel if x) if sel else '')
def tape(folder,f,seat,kind):
    r=load(folder/(f+'.json'))
    items={}
    for idx,x in enumerate(r['trace'],1):
        if kind=='tree':
            n=x['step'];t=x['turn'];actor=x['seat'];msg=step((x['kind'],x.get('card'),x.get('target'),[]))
            if x.get('after') and x.get('before'):msg+=f"　手牌 {x['before']['hand']}→{x['after']['hand']}"
        elif kind=='mage':
            n=idx;t=x['turn'];actor=x['seat'];msg=step(x['action'])
        else:
            n=idx;t=x[0];actor=x[1];msg=step(x[5:9])
        items[n]=(t,actor==seat,msg)
    return outcome[r['result']],items
cards=[]
def add(head,description,folder,stem,seats,focus,kind='druid'):
    a,b=[tape(folder,stem+x,seats,kind) for x in {'tree':['baseline-match','cycle-match'],'druid':['prior','combined'],'mage':['bc','planner']}[kind]]
    rows=[]
    for n in sorted(set(a[1])|set(b[1])):
        rows.append([n,a[1].get(n),b[1].get(n)])
    cards.append(dict(name=head,summary=description,a=a[0],b=b[0],focus=focus,rows=rows))
add('梦魇给谁 · 19130080','第 78 手前分支。两条路线都回收树人两次。看第 85 和 88 手，梦魇目标的差别决定柳牙本体能否留场。',dr/'dream-plan/verify-output','',2,85,'tree')
add('防守翻盘 · 22130106','新种子。旧版第 55 手先下费伍德树人，新版先下滑行者巨怪，再用克苏恩的凝视解场。',dr/'combined/fresh','22130106-2-',2,55)
def comparison_after_draw():
    proof=load(root/'math/ward_break.json')['3421']
    data,=list((root/'strict/diamond_plus/data').glob('f0805741*/samples.jsonl'))
    original=[]
    for row in map(json.loads,data.read_bytes().splitlines()):
        if 3318<=row['meta']['context_cutoff_event']<=3764:
            v=row['input']
            a=v['legal_actions'][row['target']['action_index']]
            ids={e['ref']:e['id'] for e in v['context']['entities']}
            original.append(step((a['kind'],ids[a['source']],ids[a['target']],[])))
    assert len(original)==6 and len(proof['trials'])==4
    left=[original[0],'亡语抽到初始之火。对方 11 血，我方还剩 6 费。']+original[1:]
    right=left[:2]+[step((k,s,t,[])) for s,t,k in proof['reordered_line']]
    assert len(left)==len(right)==7
    cards.append(dict(name='真人与搜索 · 法师破墙',summary='真人回放 f0805741 的法师第六回合。前两行相同，搜索从抽到新牌后才开始。左侧两次随机副伤害都没有清掉 0/1，随后补初始之火。右侧先清嘲讽，不依赖随机副伤害，4 个模拟种子均斩杀。仅展示这个回合。',left='真人',right='单独试验',a='胜',b='胜',focus=3,rows=[[i,[12,True,x],[12,True,y]]for i,(x,y)in enumerate(zip(left,right),1)]))
if (root/'math/ward_break.json').exists():comparison_after_draw()
add('提前柳牙 · 20130037','开发样例。第 35 手提前铺柳牙，推迟奥术封印。',dr/'combined/focus','20130037-2-',2,35)
add('防守后仍输 · 22130112','新种子。第 56 手解场后仍在同一回合数落败，公开场攻只能估计生存机会。',dr/'combined/fresh','22130112-2-',2,56)
add('多撑四轮 · 20130050','开发样例。第 43 手改用子嗣与解场，延后四个己方回合才输。',dr/'combined/focus','20130050-2-',2,43)
if (root/'paired/result.json').exists():
    for r in load(root/'paired/result.json')['cases']:
        if r['first_diff'] is None:continue
        stem=f"{r['opponent']}-{r['seed']}-{r['seat']}-"
        msg=next((e for e in r['plans'] if e['step']==r['first_diff']),{})
        first=next((e for e in r['plans'] if e['reason']=='certified_start'),None)
        desc='左侧是新 BC，右侧开启规划。'+('引擎第 '+str(first['step'])+' 手确认了 '+str(first['length'])+' 步确定斩杀。' if first else '跨回合建议依赖对手应对的假设。')
        add('直伤法 · '+str(r['seed'])+' / '+str(r['seat']),desc,root/'paired',stem,r['seat'],r['first_diff'],'mage')
page="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>决策分歧复盘</title><style>
*{box-sizing:border-box}body{background:#f7f5ef;color:#1b2e30;font:16px/1.6 system-ui,Microsoft Yahei,sans-serif;max-width:1120px;margin:0 auto;padding:30px 18px}h1{font-size:29px;margin:8px 0}p{margin:8px 0 15px}small{color:#0000}nav{display:flex;gap:8px;flex-wrap:wrap;padding:12px 0}button{border:1px solid #9fb5b0;background:none;border-radius:6px;font:inherit;font-size:14px;color:inherit;padding:7px 13px;cursor:pointer}button[aria-pressed=true]{color:white;background:#17695f;border-color:#17695f}table{border-collapse:collapse;table-layout:fixed;width:100%;font-size:15px}td,th{text-align:left;border-bottom:1px solid #deded5;padding:11px 10px;vertical-align:top;overflow-wrap:anywhere}th{position:sticky;top:0;background:#173e3c;color:white}th:first-child{width:65px}.focus{background:#f9e3ac}.other{color:#69777c}.us{color:#0000;font-weight:600}td small{display:block;font-weight:400;font-size:12px}.top{display:flex;align-items:center;justify-content:space-between;gap:10px}.k{letter-spacing:.13em;color:#17695f;font-size:13px;font-weight:700}.guide{padding:10px 14px;background:#e4eee9;border-left:3px solid #17695f}label{font-size:14px} @media(max-width:580px){th:first-child{width:36px}td,th{padding:8px 4px}table{font-size:13px}body{padding:16px 9px}button{font-size:12px}}
</style><div class=k>SOLOSTONE　/　12.13　·　离线对局</div><div class=top><h1>第一处分歧之后</h1><label><input type=checkbox id=all> 显示全局</label></div>
<small>金色标出重点步骤。分歧后，两条线按各自实际步数排列，同一行可能已处在不同局面。回合数按双方轮流计数。树人案例从第 78 手开始。</small>
<nav id=nav></nav><p class=guide id=desc></p><table><thead><tr><th>步骤</th><th id=old></th><th id=newer></th></tr></thead><tbody id=rows></tbody></table>
<script>
const cases=DATA;let ix=0;const el=id=>document.getElementById(id);
function render(){const c=cases[ix];el('desc').textContent=c.summary;el('old').textContent='原策略　'+c.a;el('newer').textContent='新策略　'+c.b;el('rows').replaceChildren();[...el('nav').children].forEach((e,i)=>e.setAttribute('aria-pressed',i===ix));for(let [n,a,b]of c.rows){if(!el('all').checked&&n<c.focus-3)continue;let tr=el('rows').insertRow();if(n===c.focus)tr.className='focus';tr.insertCell().textContent=n;for(let v of [a,b]){let td=tr.insertCell();if(!v){td.textContent='—';continue}td.className=v[1]?'us':'other';let s=document.createElement('small');s.textContent='第 '+v[0]+' 回合 · '+(v[1]?'我方':'对手');td.append(s,document.createTextNode(v[2]))}}}
cases.forEach((c,i)=>{let b=document.createElement('button');b.textContent=c.name;b.onclick=()=>{ix=i;render()};el('nav').append(b)});el('all').onchange=render;render();
</script></html>""".replace('const cases=DATA','const cases='+json.dumps(cards,ensure_ascii=False).replace('</','<\\/'))
page=page.replace("'原策略　'+c.a","(c.left||'原策略')+'　'+c.a").replace("'新策略　'+c.b","(c.right||'新策略')+'　'+c.b")
(root/'决策分歧复盘.html').write_text(page,encoding='utf8')
print(len(cards),[k['name'] for k in cards])
