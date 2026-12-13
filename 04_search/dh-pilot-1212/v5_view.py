"""Run python -B v5_view.py to package the completed two-seat replays offline."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent / 'diagnostics' / 'rank_v5'
DEST = ROOT / '配对复盘.html'
POINTS = {'WON': 1, 'LOST': 0, 'TIED': .5}
NAMES = {'new': '新版动态评分', 'old': '旧版学习评分', 'manual': '人工评分'}


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def game(seed, left, right, seat):
    g = read(ROOT / 'arena' / f'{seed}_{left}_{right}_{seat}.json')
    order = [left, right] if seat == 1 else [right, left]
    if ((g['seed'], g['left'], g['right'], g['seat']) != (seed, left, right, seat)
            or g['order'] != order or POINTS[g['result']] != g['score']
            or not g['trace']):
        raise ValueError('inconsistent game record')
    first = g['trace'][0]['step']
    for k, row in enumerate(g['trace']):
        if (row['step'] != k + first or row['actor_seat'] not in (1, 2)
                or row['player'] != order[row['actor_seat']-1]
                or not row['key'] or not row['action_key']):
            raise ValueError(f'bad trace at step {k}')
    return g


def compare(a, b, strings):
    """Orient BOTH games to the seat making the first different decision."""
    split = None
    for k, (x, y) in enumerate(zip(a['trace'], b['trace'])):
        if any(x[key] != y[key] for key in ('key', 'actor_seat', 'turn')):
            raise ValueError('public views diverged before action change')
        if x['action_key'] != y['action_key']:
            split = k
            if x['actor_seat'] == 2:
                a, b = b, a
            break
    if split is None and len(a['trace']) != len(b['trace']):
        raise ValueError('trace length mismatch without decision change')
    seat = a['seat']

    def word(value):
        text = str(value).strip()
        if text == 'mulligan':
            text = '换牌（记录未列卡名）'
        return strings.setdefault(text, len(strings))

    def pack(g):
        # The receipt always scores the first-listed policy. In the right
        # column that policy occupies the OTHER seat, so reverse its score.
        return dict(points=g['score'] if g['seat'] == seat else 1-g['score'],
                    end=g['turn'], actions=[
                        [r['turn'], r['actor_seat'], word(r['selected']), word(r['model']),
                         word(r['detail']['reason']), r['index']]
                        for r in g['trace']])

    return dict(seed=a['seed'], seat=seat, split=split, score=a['score'] + b['score'],
                games=[pack(a), pack(b)])


def build():
    protocol = read(ROOT / 'protocol.json')
    seeds = protocol['seeds']
    if len(seeds) != len(set(seeds)) or any(type(k) is not int for k in seeds):
        raise ValueError('Expected distinct integer seeds')
    groups, strings = [], {}
    for left, right in protocol['pairs']:
        pairs = []
        for seed in seeds:
            try:
                a, b = (game(seed, left, right, i) for i in (1, 2))
                row=compare(a,b,strings)
                if (left,right)==('new','old') and row['split'] is not None:
                    path=ROOT/'forks'/f'{seed}.json'
                    if path.is_file():
                        check=read(path)
                        assert check['diff']==row['split'] and row['seat']==check['actor_seat']
                        row['check']=dict(points=check.get('points'),
                            context=check.get('context_changed') if check.get('reproduced') else None)
                pairs.append(row)
            except FileNotFoundError:
                continue
            except (KeyError, IndexError, ValueError, TypeError) as error:
                print('Excluded', seed, left, right, error)
        groups.append(dict(names=[NAMES[left], NAMES[right]], pairs=pairs))
    n = sum(len(g['pairs']) for g in groups)
    if not n:
        raise ValueError('No complete pairs to review')
    data = json.dumps([groups, list(strings), len(seeds)], ensure_ascii=False,
                      separators=(',', ':'), allow_nan=False).replace('<', r'\u003c')
    return PAGE.replace('/*DATA*/', data), n


PAGE = r"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>寻罪克瞎 · 三版配对复盘</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f2f5f5;color:#20343c;font:14px/1.6 system-ui,"Microsoft YaHei",sans-serif;--teal:#096e67;--sub:#5e747b;--line:#d7e0e1}
header{background:#152e38;color:#fff;padding:21px 0}header>div,main{width:min(1140px,94%);margin:auto}
main{padding:18px 0 100px}h1,h2,h3,p{margin:0}h1{font-size:22px}h2{font-size:18px}h3{font-size:16px}header span{color:#a5c8ce}
header>div,.row,.bar,.tools{display:flex;align-items:center;gap:9px;flex-wrap:wrap}header>div,.row{justify-content:space-between}
button,select,input{font:inherit;color:inherit;background:white;border:1px solid #cbd7d9;border-radius:8px;padding:6px 11px;min-width:0}
button,select{cursor:pointer}button:disabled{opacity:.44;cursor:default}button:hover:not(:disabled){border-color:var(--teal)}
:focus-visible{outline:3px solid #5da5a7}small,.meta,.note{font-size:13px;color:var(--sub)}
#groups,.duo{display:grid;gap:10px;grid-template-columns:repeat(3,minmax(0,1fr))}
#groups button{text-align:left;padding:13px 16px;border-radius:11px}#groups button.active{border-color:var(--teal);box-shadow:inset 0 0 0 1px var(--teal);background:#ebf9f5}
#groups b{display:block;font-size:16px}#groups small{display:block}#groups strong{font-size:24px;color:var(--teal);font-variant-numeric:tabular-nums}
.note{margin-top:7px}.bar{margin-top:14px}#query{width:122px}#pick{flex:1;min-width:182px}
.box{border:1px solid var(--line);background:white;border-radius:12px;margin:14px 0 8px;padding:15px 18px}
.badge{border-radius:5px;background:#e9eff1;font-size:13px;padding:2px 8px}#summary h3{margin:9px 0 5px;border-top:1px solid var(--line);padding-top:9px}
.duo{grid-template-columns:repeat(2,minmax(0,1fr))}.side{background:#dff3ee;color:#04655b;border-radius:9px;padding:10px 14px}
.side+.side{background:#f7ebd8;color:#764a1e}.side b{font-size:15px;display:block}.side small{display:block;color:inherit}
#sticky{position:sticky;top:0;background:#f2f5f5;padding:7px 0;z-index:2;border-bottom:1px solid var(--line)}
#sticky .side{padding:7px 14px}.tools{margin-bottom:7px}#turns{display:flex;flex:1;overflow:auto;gap:5px}
#turns button{padding:4px 10px;font-size:13px}#turns .flag{background:#ffe4ae;color:#704309;border-color:#c98e32}
#jump{background:#194857;color:#fff}.turn{margin-top:16px}.turn h3{margin:0 0 6px 2px}.turn .duo{row-gap:4px}
.move,.empty{padding:9px 13px;border-radius:7px;overflow-wrap:anywhere}.move{background:white;border:1px solid #e4ebed}
.move strong{display:block;margin:2px 0;font-size:15px}.move.mark{background:#fff7df;border-color:#d59d39}.mark .meta{color:#82500c}.empty{color:#8799a2;text-align:center}
@media(max-width:740px){body{font-size:13px}h1{font-size:19px}.duo,#groups{gap:5px}#groups button,.side,.box,.move,#sticky .side{padding:7px}#groups b,.move strong,.side b{font-size:14px}#groups strong{font-size:19px}#groups small,small,.meta,.note{font-size:12px}#groups .extra,#sticky .side small{display:none}.bar{gap:5px}button,select,input{padding:5px 7px}}
</style>
<header><div><h1>寻罪克瞎 · 三版配对复盘</h1><span id="count"></span></div></header>
<main>
<nav id="groups" aria-label="选择对战组合"></nav>
<p class="note">战绩按各组前一版统计，平局计半分。每个种子交换座位打两局，只计两局都完整的配对。</p>
<div class="bar"><select id="filter" aria-label="结果筛选"></select>
<input id="query" placeholder="搜索种子" inputmode="numeric" aria-label="种子号">
<span class="meta" id="status"></span><span class="meta">新旧对照</span>
<button data-case="12210062">凯恩的选择</button><button data-case="12210042">谁去解场</button><button data-case="12210010">动态权重改选</button></div>
<div class="bar"><button id="prev">上一对</button><select id="pick" aria-label="选择配对"></select><button id="next">下一对</button></div>
<section class="box" id="summary"></section>
<section id="sticky"><div class="tools"><button id="jump">首次分歧</button><div id="turns"></div></div><div class="duo" id="titles"></div></section>
<div id="timeline"></div></main>
<script>
"use strict";
const [groups,words,planned]=/*DATA*/;
const $=id=>document.getElementById(id);
const safe=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const reasons={model:'策略网络',plan_next:'接续路线',proof_next:'接续斩杀',proof:'斩杀搜索',tempo:'节奏搜索',closing:'收尾搜索',preserve_policy:'保留原选',visible_frog:'蛙生判定',visible_key_card:'优先关键牌',visible_fallback:'可见信息选择'};
const result=x=>x===1?'胜':x===0?'负':'平';
const scoreKind=p=>p.score===2?'ww':p.score===0?'ll':p.games.some(g=>g.points===.5)?'tie':'even';
const splitTurn=p=>p.split===null?null:p.games[0].actions[p.split][0];
let group,shown=[],active,labels={};
function tab(g,i){
 const pairs=g.pairs,n=pairs.length,points=pairs.reduce((s,p)=>s+p.score,0);
 const wins=pairs.reduce((s,p)=>s+Number(p.games[0].points===1)+Number(p.games[1].points===0),0);
 const draws=pairs.reduce((s,p)=>s+p.games.filter(m=>m.points===.5).length,0);
 const tags=['ww','ll'].map(k=>pairs.filter(p=>scoreKind(p)===k).length);
 return '<button data-id="'+i+'" '+(!n?'disabled':'')+'><b>'+g.names.join(' 对 ')+'</b><strong>'+(n?(100*points/(2*n)).toFixed(1)+'%':'—')+'</strong> 得分率<small>'+wins+' 胜 '+(2*n-wins-draws)+' 负 '+draws+' 平</small><small class="extra">'+tags[0]+' 双胜 · '+tags[1]+' 双负 · '+n+'/'+planned+' 对</small></button>';
}
function choose(i,seed=active?.seed){
 group=groups[i];
 Array.from($('groups').children).forEach((b,k)=>{b.classList.toggle('active',i===k);b.setAttribute('aria-pressed',String(i===k))});
 const name=group.names[0];
 labels={all:'全部配对',ww:name+'双胜',ll:name+'双负',even:'各胜一局',tie:'含平局',split:'出现分歧',same:'全部动作一致'};
 $('filter').replaceChildren(...Object.entries(labels).map(([k,v])=>new Option(v,k)));
 $('query').value='';
 refresh(seed);
}
function refresh(seed){
 const k=$('filter').value,q=$('query').value.trim();
 shown=group.pairs.filter(p=>String(p.seed).includes(q)&&(k==='all'||scoreKind(p)===k||(k==='split'&&p.split!==null)||(k==='same'&&p.split===null)));
 $('status').textContent=shown.length+' / '+group.pairs.length+' 对';
 $('pick').replaceChildren(...shown.map((p,i)=>new Option(p.seed+'　'+labels[scoreKind(p)]+'　'+(p.split===null?'动作一致':'总回合 '+splitTurn(p)+' 分歧'),i)));
 let i=shown.findIndex(p=>p.seed===seed);
 if(i<0)i=shown.findIndex(p=>p.split!==null&&['ww','ll'].includes(scoreKind(p)));
 if(i<0)i=shown.findIndex(p=>p.split!==null);
 show(Math.max(0,i));
}
function move(p,col,a,j){
 const [turn,seat,act,model,why,index]=a,mark=p.split===j;
 const actor=group.names[seat===p.seat?col:1-col];
 return '<div class="move '+(mark?'mark':'')+'"><div class="row meta"><b>'+seat+' 号座 · '+actor+'</b><span>'+(mark?'首次分歧 · ':'')+'第 '+(j+1)+' 手</span></div><strong>'+safe(words[act])+'</strong><small>'+safe(reasons[words[why]]||words[why])+' · 网络首选'+(act===model?'同名动作':'　'+safe(words[model]))+'　#'+index+'</small></div>';
}
function show(i){
 active=shown[i];
 $('pick').selectedIndex=active?i:-1;
 $('prev').disabled=!active||!i;$('next').disabled=!active||i===shown.length-1;
 $('sticky').hidden=!active;$('timeline').innerHTML='';
 if(!active){$('summary').textContent='没有符合条件的配对。';return}
 const p=active,j=p.split,t=splitTurn(p),seat=p.seat+' 号座',names=group.names;
 let html='<div class="row"><h2>'+p.seed+'　'+names.join(' 对 ')+'</h2><span class="badge">'+labels[scoreKind(p)]+'</span></div>';
 if(j===null)html+='<p class="note">两局全部动作一致。以下按 1 号座对照。</p>';
 else{
   html+='<h3>首次分歧　总回合 '+t+' · 第 '+(j+1)+' 手 · '+seat+'</h3><div class="duo">';
   html+=p.games.map((g,k)=>{
     const a=g.actions[j];
     return '<div class="side">'+names[k]+' · #'+a[5]+'<b>'+safe(words[a[2]])+'</b><small>网络首选　'+safe(words[a[3]])+'</small></div>';
   }).join('')+'</div>';
 }
 if(p.check){
    const c=p.check;
    html+='<p class="note"><b>定点复核</b>　'+(c.points?
        '固定分歧前的牌序，换 8 组后续随机数，分别走完当回合，再用相同的冻结网络续打。新方案 '+c.points.new+' 分，旧方案 '+c.points.old+' 分。':
        '随机变化后可见局面不同，未强制执行后续动作，该对未计入续打统计。')+
       (c.context===null?'':(c.context?'动态权重与扩样后固定权重选了不同路线。':'动态权重与扩样后固定权重选了同一路线。'))+'</p>';
 }
 html+='<p class="note">两列都看 '+seat+' 的胜负。两局换座，双方策略都会互换。分歧后只按总回合和回合内顺序排列，# 为动作编号。</p>';
 $('summary').innerHTML=html;
 $('titles').innerHTML=p.games.map((g,k)=>'<div class="side"><div class="row"><b>'+seat+' · '+names[k]+'</b><b>'+result(g.points)+'</b></div><small>'+(3-p.seat)+' 号座 · '+names[1-k]+'　共 '+g.end+' 回合 / '+g.actions.length+' 手</small></div>').join('');
 const byTurn=new Map();
 p.games.forEach((g,k)=>g.actions.forEach((a,n)=>{
   if(!byTurn.has(a[0]))byTurn.set(a[0],[[],[]]);
   byTurn.get(a[0])[k].push(move(p,k,a,n));
 }));
 const turns=[...byTurn.keys()].sort((x,y)=>x-y);
 $('jump').disabled=j===null;
 $('turns').innerHTML=turns.map(n=>'<button data-turn="'+n+'" class="'+(n===t?'flag':'')+'">'+n+'</button>').join('');
 $('turns').scrollLeft=0;
 $('timeline').innerHTML=turns.map(n=>{
   const [a,b]=byTurn.get(n),blank='<div class="empty">—</div>';
   const rows=Array.from({length:Math.max(a.length,b.length)},(_,k)=>(a[k]||blank)+(b[k]||blank)).join('');
   return '<section class="turn" id="t'+n+'"><h3>总回合 '+n+(n===t?'　<span class="badge">首次分歧</span>':'')+'</h3><div class="duo">'+rows+'</div></section>';
 }).join('');
 if(window.scrollY>60)window.scrollTo(0,0);
}
function go(el){
 if(el)window.scrollTo(0,window.scrollY+el.getBoundingClientRect().top-$('sticky').offsetHeight-9);
}
$('groups').innerHTML=groups.map(tab).join('');
$('groups').onclick=e=>{const b=e.target.closest('button');if(b)choose(+b.dataset.id)};
$('count').textContent=groups.reduce((n,g)=>n+g.pairs.length*2,0)+' 局　同种子换座 · 离线回看';
$('filter').onchange=$('query').oninput=()=>refresh(active?.seed);
$('prev').onclick=()=>show(shown.indexOf(active)-1);$('next').onclick=()=>show(shown.indexOf(active)+1);
$('pick').onchange=()=>show(+$('pick').value);
$('turns').onclick=e=>{if(e.target.dataset.turn)go($('t'+e.target.dataset.turn))};
$('jump').onclick=()=>go(document.querySelector('.move.mark'));
for(const btn of document.querySelectorAll('[data-case]'))btn.onclick=()=>choose(1,+btn.dataset.case);
choose(1,12210062);
</script></html>"""


if __name__ == '__main__':
    html, count = build()
    DEST.write_text(html, encoding='utf8')
    print(f'{count} pairs, {len(html.encode("utf8")):,} bytes')
