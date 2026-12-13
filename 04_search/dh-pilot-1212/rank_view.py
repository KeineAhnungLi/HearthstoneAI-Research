"""python -B rank_view.py builds a portable read-only viewer of complete pairs."""
from hashlib import sha256
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent / 'diagnostics' / 'turnrank'
DEST = ROOT / '配对复盘.html'


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def game(seed, seat, arm):
    base = ROOT / 'arena' / f'{seed}_{seat}_{arm}'
    receipt = read(base.with_suffix('.json'))
    raw = base.with_suffix('.jsonl').read_bytes()
    if (sha256(raw).hexdigest() != receipt['trace_sha256']
            or (seed, seat, arm) != tuple(receipt[k] for k in ('seed', 'seat', 'arm'))):
        raise ValueError('trace and receipt mismatch')
    rows = [json.loads(line) for line in raw.splitlines()]
    if (not rows or len(rows) != receipt['n'] or rows[0]['key'] != receipt['root_key']
            or any(r['step'] != i or r['player'] != receipt['participants'][r['actor_seat']-1]
                   for i, r in enumerate(rows))):
        raise ValueError('incomplete action records')
    return receipt, rows


def pair(seed, seat, batch, strings):
    games = ([game(seed, seat, k) for k in ('learned', 'manual')] if seat else
             [game(seed, s, 'mirror') for s in (1, 2)])
    split = None
    for i, (a, b) in enumerate(zip(games[0][1], games[1][1])):
        if any(a[k] != b[k] for k in ('key', 'actor_seat', 'turn')):
            raise ValueError('different observations before split')
        if a['action_key'] != b['action_key']:
            if {a['player'], b['player']} != {'learned', 'manual'}:
                raise ValueError('different actor at split')
            split = i
            if b['player'] == 'learned':
                games.reverse()
            break
    if split is None and len(games[0][1]) != len(games[1][1]):
        raise ValueError('unequal traces without decision split')
    focus = seat or games[0][0]['seat']
    if [g['participants'][focus-1] for g, _ in games] != ['learned', 'manual']:
        raise ValueError('incorrect focus seat')

    def word(s):
        s = s.strip()
        if s == 'mulligan':
            s = '起手换牌（记录未列明卡牌）'
        return strings.setdefault(s, len(strings))

    def pack(g, rows):
        return dict(people=g['participants'], result=g['results'][g['participants'][focus-1]],
                    end=g['turn'], actions=[
                        [r['turn'], r['actor_seat'], word(r['selected']), word(r['model']),
                         word(r['detail']['reason']), r['index'], int(r['different'])]
                        for r in rows])

    out = dict(seed=seed, seat=focus, batch=batch, split=split,
               sides=[pack(*g) for g in games])
    check = ROOT / 'confirm' / f'{seed}_{seat}.json'
    if split is not None and check.exists():
        c = read(check)
        if (c.get('status') == 'done' and c.get('step') == split and c.get('actor') == focus
                and c.get('root') == games[0][1][split]['key'] and len(c['runs']) == 4
                and all(c['lines'][role] == [r['selected'] for r in rows[split:]
                        if r['turn'] == c['turn']]
                        for role, (_, rows) in zip(('learned', 'manual'), games))):
            out['points'] = [4*c['rates'][p] for p in ('learned', 'manual')]
            start = c['start']
            out['start'] = [[start[p]['hp'], start[p]['hand'], len(start[p]['board'])]
                            for p in ('self', 'opponent')]
    if seed==12153009 and (ROOT/'gate_case.json').is_file():
        gate=read(ROOT/'gate_case.json')
        if len(gate['runs'])==24 and gate.get('points'):
            out['gate']=gate['points']
    return out


def build():
    protocol = read(ROOT / 'protocol.json')
    replication = ROOT / 'replication.json'
    extra = read(replication)['mirror_seeds'] if replication.exists() else range(12153000, 12153048)
    schedule = [(k, 0, 0) for k in protocol['mirror_seeds']] + [(k, 0, 1) for k in extra]
    schedule += [(k, s, 2) for k in protocol['dk_seeds'] for s in (1, 2)]
    strings, pairs = {}, []
    for seed, seat, batch in schedule:
        try:
            pairs.append(pair(seed, seat, batch, strings))
        except FileNotFoundError:
            continue
        except (ValueError, KeyError, IndexError) as exc:
            print('Excluded', seed, seat, exc)
    if not pairs:
        raise ValueError('No complete pairs yet')
    data = json.dumps([pairs, list(strings)], ensure_ascii=False, separators=(',', ':'),
                      allow_nan=False).replace('<', r'\u003c')
    return PAGE.replace('/*DATA*/', data), len(pairs)


PAGE = r"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>寻罪克瞎 · 回合排序对照</title>
<style>
*{box-sizing:border-box}
:root{--ink:#202d36;--sub:#60727b;--line:#d9e1e3;--l:#096c63;--r:#795129;--paper:#f3f6f6}
body{margin:0;color:var(--ink);background:var(--paper);font:14px/1.55 system-ui,"Microsoft YaHei",sans-serif}
header{background:#172e38;color:white;padding:22px max(4vw,16px)}
header div,main{max-width:1150px;margin:auto}header div,.bar,.row,.title,.controls{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
header div,.title,.row{justify-content:space-between}header span{color:#a8cace}
h1,h2,h3,p{margin:0}h1{font-size:22px}h2{font-size:18px}h3{font-size:16px}
main{padding:18px 0 100px;width:92%}button,input,select{min-width:0;font:inherit;color:inherit;background:white;border:1px solid #cdd9dc;border-radius:7px;padding:6px 11px}
button,select{cursor:pointer}input{max-width:136px}button:hover,button.active{background:#e7f5f3;border-color:var(--l);color:var(--l)}
button:disabled{opacity:.45;cursor:default}button:focus-visible,select:focus-visible,input:focus-visible{outline:3px solid #43bdb286}
.bar,.controls{margin-bottom:12px}#pairs{flex:1;min-width:180px}#count,small,.note,.meta{color:var(--sub);font-size:13px}
.box{border:1px solid var(--line);border-radius:12px;background:white;padding:17px 20px;margin:16px 0}
.note{margin-top:6px}.call{padding-top:12px;margin-top:12px;border-top:1px solid var(--line)}
.dual{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:10px}
.card{border-radius:8px;padding:12px 16px;background:#e1f3ee;color:var(--l)}
.card+.card{background:#f8ecda;color:var(--r)}.card b,.card small{display:block;color:inherit}
.card b{font-size:15px;margin:4px 0}.badge{background:#e7eef0;padding:2px 8px;border-radius:5px;font-size:13px}
.fixed{position:sticky;top:0;background:var(--paper);padding:6px 0;z-index:1;border-bottom:1px solid var(--line)}
.fixed .card{padding:9px 14px}.controls{gap:7px;margin-bottom:7px}#turns{display:flex;gap:5px;overflow:auto;flex:1}
#turns button{padding:3px 9px}#jump{background:#1b4954;color:white}#turns .flag{background:#ffe6ae;border-color:#c4943c;color:#703c00}
.turn{scroll-margin-top:var(--head,144px);padding-top:18px}.turn h3{margin:0 2px 8px}
.turn .dual{row-gap:3px}.move,.void{border-radius:6px;padding:10px 14px;overflow-wrap:anywhere}
.move{background:#fff;border:1px solid #e4eaec}.void{color:#99a8ae;text-align:center}
.move strong{display:block;font-size:15px;margin:3px 0}.move.spot{background:#fff7de;border:1px solid #d8a540}
.spot .meta{color:#87570d}.n{font:12px ui-monospace,monospace;color:var(--sub)}.pg{color:var(--l);font-weight:600}
.result{font-weight:700;padding-left:12px}.actor{font-weight:650}
@media(max-width:700px){main{width:96%}.box{padding:12px}.card,.move,.fixed .card{padding:7px}.dual{gap:5px}.card b,.move strong,h3{font-size:14px}.meta,small,.note{font-size:12px}.bar{gap:6px}button,select,input{font-size:13px;padding:6px 8px}.fixed .card small{display:none}.controls{gap:5px}h1{font-size:19px}}
</style>
<header><div><h1>寻罪克瞎 · 回合排序对照</h1><span id="top"></span></div></header>
<main>
<div class="bar"><select id="group" aria-label="批次"><option value="">全部批次</option><option value="0">内战 · 初试</option><option value="1">内战 · 独立复核</option><option value="2">对血 DK</option></select>
<select id="kind" aria-label="筛选结果"><option value="">全部结果</option><option>学习双胜</option><option>学习双负</option><option>内战各胜一局</option><option>学习赢 · 人工输</option><option>学习输 · 人工赢</option><option>出现分歧</option><option>动作一致</option><option>有续打记录</option></select>
<input id="query" inputmode="numeric" placeholder="搜索种子" aria-label="搜索种子"><span id="count"></span>
<button data-pick="12151014">咒符与站场</button><button data-pick="12153009">回退失误</button><button data-pick="12151000">硬币空交</button></div>
<div class="bar"><button id="prev">上一对</button><select id="pairs" aria-label="配对"></select><button id="next">下一对</button></div>
<section id="summary" class="box"></section>
<section id="head" class="fixed"><div class="controls"><button id="jump">首次分歧</button><div id="turns"></div></div><div class="dual" id="titles"></div></section>
<div id="log"></div></main>
<script>
"use strict";
const [data,words]=/*DATA*/;
const $=id=>document.getElementById(id), esc=v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const labels=['内战 · 初试','内战 · 独立复核','对血 DK'], nameOf={learned:'学习排序',manual:'人工评分',blood:'血 DK'};
const reasons={model:'策略网络',plan_next:'接续路线',proof_next:'接续斩杀',proof:'斩杀搜索',tempo:'节奏搜索',closing:'收尾搜索',preserve_policy:'保留原选',visible_frog:'蛙生判定',visible_key_card:'优先关键牌',visible_fallback:'可见信息选择'};
const result={WON:'胜',LOST:'负',TIED:'平'};
function outcome(p){
 const [a,b]=p.sides.map(g=>g.result);
 if(p.batch===2)return a===b?'两版同'+result[a]:a==='WON'&&b==='LOST'?'学习赢 · 人工输':a==='LOST'&&b==='WON'?'学习输 · 人工赢':'含平局';
 return a===b&&a!=='TIED'?'内战各胜一局':a==='WON'&&b==='LOST'?'学习双胜':a==='LOST'&&b==='WON'?'学习双负':'含平局';
}
const splitTurn=p=>p.split===null?null:p.sides[0].actions[p.split][0];
const caption=p=>[p.seed,labels[p.batch],p.batch===2?p.seat+' 号座':'',outcome(p),p.split===null?'动作一致':'总回合 '+splitTurn(p)+' 分歧'].filter(Boolean).join('　');
let shown=[],current;
$('top').textContent=data.length+' 对 · '+data.length*2+' 局　离线逐手记录';
function refresh(pick){
 const g=$('group').value,k=$('kind').value,q=$('query').value.trim();
 shown=data.filter(p=>(g===''||+g===p.batch)&&String(p.seed).includes(q)&&
    (!k||outcome(p)===k||(k==='出现分歧'&&p.split!==null)||(k==='动作一致'&&p.split===null)||(k==='有续打记录'&&p.points)));
 $('count').textContent=shown.length+' / '+data.length+' 对';
 $('pairs').replaceChildren(...shown.map((p,i)=>new Option(caption(p),i)));
 show(Math.max(0,pick?shown.findIndex(p=>p.seed===pick):shown.indexOf(current)));
}
function move(a,j,p,side){
 if(!a)return '<div class="void">—</div>';
 const [t,seat,act,model,reason,index,changed]=a;
 const who=nameOf[p.sides[side].people[seat-1]];
 return '<div class="move '+(p.split===j?'spot':'')+'"><div class="row meta"><span class="actor">'+seat+' 号座 · '+who+'</span><span>'+(j===p.split?'首次分歧 · ':'')+'第 '+(j+1)+' 手</span></div><strong>'+esc(words[act])+'</strong><small>'+esc(reasons[words[reason]]||words[reason])+' · 网络首选'+(changed?'　'+esc(words[model]):'相同')+'　<span class="n">#'+index+'</span></small></div>';
}
function show(i){
 current=shown[i];$('pairs').selectedIndex=current?i:-1;
 $('prev').disabled=!current||i===0;$('next').disabled=!current||i===shown.length-1;
 $('head').hidden=!current;$('log').innerHTML='';
 if(!current){$('summary').textContent='没有符合条件的配对。';return;}
 const p=current,j=p.split,s=p.seat+' 号座',t=splitTurn(p);
 let h='<div class="title"><h2>'+p.seed+'　'+labels[p.batch]+'</h2><span class="badge">'+outcome(p)+'</span></div>';
 h+='<p class="note">'+(p.batch===2?'两局寻罪克瞎固定在 '+s+'，血 DK 使用同一策略。':'内战两局互换策略，双方决策都可能变化。按'+(j===null?' 1 号座':'首次分歧的 '+s)+'对照，双胜和双负均指学习版。')+'</p>';
 if(j===null)h+='<p class="call">两局所有动作一致。</p>';
 else {
  h+='<h3 class="call">首次分歧　总回合 '+t+' · 第 '+(j+1)+' 手 · '+s+'</h3>';
  if(p.start)h+='<p class="note">分歧前 · '+p.start.map(([hp,hand,n],k)=>(k?'对手':s)+'　血甲 '+hp+' / 手牌 '+hand+' / 场上 '+n).join('　　 ')+'</p>';
  h+='<div class="dual" style="margin-top:10px">'+p.sides.map((g,k)=>{
    const a=g.actions[j];
    return '<div class="card">'+nameOf[g.people[p.seat-1]]+'<b>'+esc(words[a[2]])+'</b><small>网络首选　'+esc(words[a[3]])+'</small></div>';
  }).join('')+'</div>';
  if(p.points)h+='<p class="note">从分歧处走完各自回合，换 4 组独立种子续打，学习 '+p.points[0]+' / 4 分，人工 '+p.points[1]+' / 4 分。平局半分，仅供复盘，不作胜率估计。</p>';
 }
 if(p.gate)h+='<p class="note"><b>回合起点的三路复核</b>　排序版原计划用牧师交换犬魔之种，接飞龙之眠。优势 0.753，低于改选门槛 1，实际退回逐手打脸。另换 8 组种子，实际路线 '+p.gate.learned_actual+' 胜，原提案 '+p.gate.learned_proposed+' 胜，人工路线 '+p.gate.manual_actual+' 胜。使用相同牌序，独立于上方四组续打。</p>';
 h+='<p class="note">下方按总回合对齐，胜负看 '+s+'。分歧后同排仅表示回合内顺序。# 为动作编号。</p>';
 $('summary').innerHTML=h;
 $('titles').innerHTML=p.sides.map(g=>'<div class="card"><div class="row"><b>'+s+' · '+nameOf[g.people[p.seat-1]]+'</b><span class="result">'+result[g.result]+'</span></div><small>'+(3-p.seat)+' 号座 · '+nameOf[g.people[2-p.seat]]+'　共 '+g.end+' 回合 / '+g.actions.length+' 手</small></div>').join('');
 const turns=new Map();
 p.sides.forEach((g,k)=>g.actions.forEach((a,n)=>{
   if(!turns.has(a[0]))turns.set(a[0],[[],[]]);
   turns.get(a[0])[k].push(move(a,n,p,k));
 }));
 const ts=[...turns.keys()].sort((a,b)=>a-b);
 $('jump').disabled=j===null;$('jump').onclick=()=>go(t,true);
 $('turns').innerHTML=ts.map(x=>'<button class="'+(x===t?'flag':'')+'" data-turn="'+x+'">'+x+'</button>').join('');
 $('turns').scrollLeft=0;
 $('log').innerHTML=ts.map(x=>{
   const [left,right]=turns.get(x),n=Math.max(left.length,right.length),blank='<div class="void">—</div>';
   return '<section class="turn" id="t'+x+'"><h3>总回合 '+x+(x===t?'　<span class="badge">首次分歧</span>':'')+'</h3><div class="dual">'+Array.from({length:n},(_,a)=>(left[a]||blank)+(right[a]||blank)).join('')+'</div></section>';
 }).join('');
 if(window.scrollY>50)window.scrollTo(0,0);
}
function go(t,focus){
 const dest=focus?document.querySelector('.move.spot'):$('t'+t);
 if(!dest)return;
 window.scrollTo(0,window.scrollY+dest.getBoundingClientRect().top-$('head').offsetHeight-10);
}
$('turns').onclick=e=>{if(e.target.dataset.turn)go(e.target.dataset.turn,false)};
$('prev').onclick=()=>show(shown.indexOf(current)-1);$('next').onclick=()=>show(shown.indexOf(current)+1);
$('pairs').onchange=()=>show(+$('pairs').value);
for(const id of ['query','group','kind'])$(id).oninput=()=>refresh();
for(const b of document.querySelectorAll('[data-pick]')){
 b.disabled=!data.some(p=>p.seed===+b.dataset.pick);
 b.onclick=()=>{$('group').value=$('kind').value=$('query').value='';refresh(+b.dataset.pick)};
}
refresh(12151014);
</script></html>"""


if __name__ == '__main__':
    html, n = build()
    DEST.write_text(html, encoding='utf8')
    print(f'{n} pairs, {len(html.encode("utf8")):,} bytes')
