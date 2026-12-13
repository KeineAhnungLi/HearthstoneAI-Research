"""Render the paired compact traces in one portable local HTML file."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
data = []
report = json.loads((ROOT / 'completed.json').read_text(encoding='utf-8'))
for case in report['representative_flips']:
    name, seed, seat = (case[k] for k in ('opponent', 'seed', 'seat'))
    row = {'name': name, 'seed': seed, 'seat': seat, 'first': case['first_different_action']['step']}
    for arm in ('old', 'new'):
        p = ROOT / 'evaluation/games' / f'{arm}-{name}-{seed}-seat{seat}.jsonl'
        records = []
        for line in p.read_text(encoding='utf-8').splitlines():
            event = json.loads(line)
            action = event['engine_action']
            records.append([event['step'], event['turn'], bool(event['model']),
                            action.get('label') or action.get('kind'), event['heroes_after']])
        row[arm] = {'result':case[arm], 'steps':records}
    data.append(row)

template = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>寻罪克瞎 · 胜负翻转复盘</title><style>
*{box-sizing:border-box}body{margin:0;background:#f4f3ee;color:#202d35;font:16px/1.6 system-ui,sans-serif}
main{max-width:1000px;margin:32px auto;padding:0 20px}h1{font-size:30px;margin:0 0 12px}h2{font-size:20px;margin:0}
section{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-top:16px}article{background:white;padding:18px;border:1px solid #c9d1cf;border-radius:8px}
article p{overflow-wrap:anywhere}.controls{display:flex;gap:9px;align-items:center;flex-wrap:wrap;margin:16px 0}select,button{font:inherit;color:inherit;background:white;border:1px solid #879893;border-radius:5px;padding:5px 10px}
button{cursor:pointer}input{width:100%;accent-color:#17654f}small{color:#475956}output{font-variant-numeric:tabular-nums}
@media(max-width:600px){section{grid-template-columns:1fr}main{margin:16px auto}}
</style><main><h1>寻罪克瞎 · 胜负翻转复盘</h1><label>选择同种子、同座位的一组对局 <select id="pair"></select></label>
<div class="controls"><button id="prev">上一步</button><button id="next">下一步</button><button id="first">首个分歧</button><label>步骤 <output id="ordinal"></output></label></div>
<input type="range" id="step" min="0" value="0" aria-label="选择操作步骤"><section><article id="old"></article><article id="new"></article></section>
<p><small>两边按各自的操作序号显示。首个分歧后，回合和局面可能不同。血量、护甲取自这一步结算后的引擎记录。</small></p></main>
<script type="application/json" id="pairs">PAYLOAD</script><script>
const games=JSON.parse(document.getElementById('pairs').textContent),el=id=>document.getElementById(id);
const names={blood_dk:'血 DK',old_specialist:'旧血 DK 专精',void_dh:'虚空瞎',burn_mage:'直伤法'},result=x=>({WON:'胜',LOST:'负',TIED:'平'}[x]||x);
const select=el('pair'),slider=el('step');for(const [i,g] of games.entries())select.add(new Option(names[g.name]+' · '+g.seed+' · 座位 '+g.seat+' · '+result(g.old.result)+' → '+result(g.new.result),i));
function line(tag,text){const n=document.createElement(tag);n.textContent=text;return n}
function draw(){const g=games[+select.value],i=+slider.value;el('ordinal').value=(i+1)+' / '+(+slider.max+1);
for(const arm of ['old','new']){const side=g[arm],s=side.steps[i],panel=el(arm);panel.replaceChildren(line('h2',(arm==='old'?'旧 PPO B':'新 PPO B')+' · 最终'+result(side.result)));
if(!s){panel.append(line('p','本局已结束'));continue}panel.append(line('small','第 '+s[1]+' 回合 · '+(s[2]?'寻罪克瞎':'对手')+'操作'),line('p',s[3]));
const hp=s[4];if(hp)panel.append(line('small',hp.map((h,n)=>'座位 '+(n+1)+'：'+h.health+' 血 / '+h.armor+' 甲').join('　')))}el('prev').disabled=i===0;el('next').disabled=i===+slider.max}
function first(){const g=games[+select.value];slider.max=Math.max(g.old.steps.length,g.new.steps.length)-1;slider.value=Math.max(0,g.old.steps.findIndex(s=>s[0]===g.first));draw()}
select.onchange=first;el('first').onclick=first;slider.oninput=draw;el('prev').onclick=()=>{slider.stepDown();draw()};el('next').onclick=()=>{slider.stepUp();draw()};first();
</script></html>"""
payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
(ROOT / '配对复盘.html').write_text(template.replace('PAYLOAD', payload), encoding='utf-8')
print(len(data), 'pairs')
