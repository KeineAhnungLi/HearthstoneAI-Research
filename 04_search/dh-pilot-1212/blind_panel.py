"""Offline blind ranking form, using only the actor's projected public information."""
import argparse
from contextlib import closing
import html
import json
from pathlib import Path
import re
import sqlite3

HERE = Path(__file__).resolve().parent
CATALOG = HERE.parent / 'repair-1212/r302/hearthstone/data/catalog.sqlite'
RULESET = '37.0.2-standard-v3'

# r302 Balance3702.cs overrides the earlier zhCN card text in the local catalog.
CORRECTIONS = {
    'BE_013': '古神。若本局触发过克苏恩的全部 4 个技能，其技能效果变为四倍。',
    'BE_013t1': '基础效果为造成 6 点伤害，随机分配到所有敌人身上。',
    'BE_013t2': '基础效果为随机使两个其他友方随从获得 +2/+2。',
    'BE_013t3': '基础效果为吸血，对一个敌方随从造成 5 点伤害。',
    'BE_013t4': '基础效果为召唤两个具有嘲讽的 2/2 狂热者。',
    'BE_013t6': '基础效果为吸血，对一个敌方随从造成 5 点伤害。',
    'BE_012': '战吼。若在本牌在手期间施放过至少 1 个暗影法术，选择并触发克苏恩的一项技能。',
    'EDR_810t': '回合结束时，你的英雄从生命值最低的敌人处偷取 1 点生命。每有一个生效的友方丑恶的残躯，偷取量增加 1 点。',
}
TAGS = {'dormant':'休眠','frozen':'冻结','taunt':'嘲讽','shield':'圣盾','reborn':'复生',
        'rush':'突袭','charge':'冲锋','lifesteal':'吸血','poisonous':'剧毒','windfury':'风怒',
        'megaWindfury':'超级风怒','elusive':'扰魔','silenced':'已沉默','prepared':'已预备',
        'preparing':'预备中','passive':'被动'}

def clean(value):
    value = re.sub(r'<[^>]*>', '', html.unescape(value or '')).replace('[x]', '')
    value = re.sub(r'~GAMEPLAY_\S*', '', value)
    value = re.sub(r'\$[a-zA-Z]?(?=\d)', '', value).replace('&','').replace('_',' ')
    value = re.sub(r'\{\d+\}', '未知', value)
    if '@' in value:
        value = value.split('@',1)[0] + '（变量以局面为准）'
    return re.sub(r'\s+', ' ', value).strip()


def public_case(data, db):
    ctx = data['context']
    if ctx.get('ruleset', RULESET) != RULESET or ctx.get('activeSide', 'self') != 'self':
        raise ValueError('Only 37.0.2 self-to-play roots are supported')
    cards = {r['ref']:r for r in ctx['entities']}
    def local(cid):
        if not cid:
            return {}
        row = db.execute('select data from cards where id=?', (cid,)).fetchone()
        return json.loads(row[0]) if row else {}

    def view(ref, side, zone):
        if not ref:
            return None
        card = cards[ref]
        if card['owner'] != side or card['zone'] != zone or (side != 'self' and zone in ('hand','secret')):
            raise ValueError('Invalid actor projection')
        known = bool(card.get('identityKnown', True) and card.get('id'))
        cid = card['id'] if known else None
        info = local(cid)
        name = info.get('name') or (card.get('name') or cid if known else '未知')
        desc = CORRECTIONS.get(cid, clean(info.get('text') or card.get('text'))) if known else ''
        tags = [word for k,word in TAGS.items() if card.get(k)]
        if card.get('spellpower'):
            tags.append('法强 '+str(card['spellpower']))
        if zone in ('field','hero','power','secondaryPower'):
            if card.get('attacksThisTurn'):
                tags.append('本回合已攻击 '+str(card['attacksThisTurn'])+' 次')
            if card.get('exhausted') and not card.get('dormant'):
                tags.append('已用' if zone in ('power','secondaryPower') else '已耗尽')
        result = {k:card.get(k) for k in ('position','type','cost','atk','armor','health','maxHealth','durability')}
        if zone == 'hand' and known:
            for key, printed in [('atk','attack'),('health','health'),('durability','durability')]:
                if result[key] is None:
                    result[key] = info.get(printed)
        result.update(name=name, text=desc, tags=tags)
        return result

    people = {}
    for p in ctx['players']:
        side = p['side']
        out = {k:p.get(k) for k in ('mana','maxMana','handCount','deck','corpses','secretCount','overloadPending','overloadLocked')}
        for key in ('hero','power','secondaryPower','weapon'):
            out[key] = view(p.get(key),side,key)
        for key in (('field','hand','secrets') if side=='self' else ('field',)):
            out[key] = [view(ref,side,key.rstrip('s')) for ref in p.get(key,[]) if ref]
        people[side]=out
    history=[]
    for move in ctx.get('history', []):
        kind = move.get('kind')
        if kind not in ('play','power','attack','end'):
            continue
        name = local(move.get('card')).get('name')
        verb = {'play':'打出','power':'使用技能','attack':'攻击','end':'结束回合'}[kind]
        if kind != 'end' and name:
            verb = name+' 攻击' if kind=='attack' else verb+' '+name
        history.append({'turn':move.get('turn'),'side':move.get('side'),'verb':verb})
    opts = [{k:str(x.get(k) or '') for k in ('key','label','detail')} for x in data['options']]
    if not opts or len({x['key'] for x in opts})!=len(opts) or any(not x['key'] or not x['label'] for x in opts):
        raise ValueError('Option labels and unique keys required')
    return {'id':data['case_id'],'turn':ctx['turn'],'players':people,'history':history,'options':opts}


def build(folder):
    raw = json.loads((folder/'blind_cases.json').read_text(encoding='utf-8-sig'))
    if not raw or len(set(x['case_id'] for x in raw))!=len(raw):
        raise ValueError('A nonempty list with unique IDs is required')
    with closing(sqlite3.connect(CATALOG.as_uri()+'?immutable=1&mode=ro', uri=True)) as db:
        cases = [public_case(x,db) for x in raw]
    payload = json.dumps(cases,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    target = folder / '真人盲评.html'
    target.write_text(PAGE.replace('__PUBLIC_DATA__',payload), encoding='utf-8')
    print(f'{len(cases)} cases, {sum(len(r["options"]) for r in cases)} options → {target}')


PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>前期节奏 · 真人盲评</title>
<style>
:root{--ink:#102f36;--accent:#006756;--muted:#546c70;--line:#cedbd7;--paper:#f4f6f2;--soft:#ecf6f0;--gold:#f6d791;--enemy:#843f2d}
*{box-sizing:border-box}body{background:var(--paper);margin:0;color:var(--ink);font:15px/1.55 system-ui,"Microsoft Yahei",sans-serif}button,input,textarea{font:inherit}button{border:1px solid var(--line);padding:8px 13px;cursor:pointer;background:#fff;border-radius:8px;color:inherit}button:hover,summary:hover{color:var(--accent);border-color:var(--accent)}button:focus-visible,input:focus-visible,textarea:focus-visible,summary:focus-visible{outline:3px solid #db9b19;outline-offset:2px}button:disabled{opacity:.42;cursor:default}
header{background:var(--ink);color:#fff;border-bottom:3px solid #c9a868}header section,main{max-width:1400px;margin:auto;padding:18px 3vw}header section,.row,nav{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}header small{font-weight:bold;letter-spacing:.09em;color:var(--gold)}h1,h2,h3,p{margin:0}h1{font-size:clamp(22px,3vw,27px)}h2{font-size:19px}h3{font-size:15px}.box{border:1px solid var(--line);border-radius:12px;padding:16px;background:white}.hint,small{color:var(--muted);font-size:13px}header .hint{color:#d9e7e7}.btn{background:var(--accent);color:white;border-color:var(--accent);font-weight:bold}.btn:hover{background:#004b3d;color:white}.download{background:var(--gold);color:var(--ink);font-weight:700;border:0}nav{margin-bottom:16px}#tabs{display:flex;flex-wrap:wrap;gap:6px}#tabs button{padding:5px 9px;min-width:51px}#tabs button.done{box-shadow:inset 0 -3px #239978}#tabs [aria-current=true]{background:var(--ink);color:#fff}
.layout{display:grid;grid-template-columns:1.27fr 1fr;gap:16px;align-items:start}.stack{display:grid;gap:12px;min-width:0}.player{padding:13px 15px;border-left:4px solid var(--accent)}.enemy{border-left-color:var(--enemy)}.enemy h3{color:var(--enemy)}.player h3{color:var(--accent)}.line{display:flex;gap:5px 13px;flex-wrap:wrap;align-items:baseline}.line strong{font-variant-numeric:tabular-nums}
.units,.hand{display:grid;gap:7px;grid-template-columns:repeat(auto-fit,minmax(138px,1fr));margin-top:7px}.hand{grid-template-columns:repeat(auto-fill,minmax(155px,1fr))}.unit{background:#f4f7f5;padding:9px;border-radius:7px;overflow-wrap:anywhere}.enemy .unit{background:#fbf4f0}.unit p{font-size:13px;line-height:1.45;color:#364e52;margin-top:5px}.unit i{font-style:normal;color:var(--muted);font-size:12px}.unit em{font-style:normal;font-weight:bold;color:#185d8b}.unit span{font-size:13px;color:var(--enemy)}.tag{font-weight:600;color:var(--accent);background:var(--soft);padding:2px 8px;border-radius:4px}.powers{margin:4px 0;font-size:13px}.empty{color:var(--muted);padding-top:7px}.trail{padding:4px 0;font-size:13px}.trail strong{color:var(--accent);margin-right:7px}.trail b{margin-right:8px;font-weight:600}.trail b.them{color:var(--enemy)}summary{cursor:pointer}details{margin-top:9px}#pick{display:grid;gap:6px;margin:10px 0}.action{display:flex;align-items:center;gap:11px;text-align:left;padding:8px 10px;line-height:1.4}.action b{color:var(--muted);min-width:25px;text-align:center;font-size:13px;background:#eef2f1;border-radius:5px;padding:4px;align-self:flex-start}.action[aria-pressed=true]{border-color:var(--accent);background:var(--soft)}.action[aria-pressed=true] b{background:var(--accent);color:white}.action small{display:block;margin-top:2px}textarea,input[type=text]{border:1px solid var(--line);border-radius:7px;padding:8px;width:100%;margin:4px 0 9px;background:#fbfcfa;color:inherit}textarea{resize:vertical;min-height:56px}.fields{font-size:14px}.navigation{border-top:1px solid var(--line);padding-top:12px;margin-top:12px}.eot{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;margin-top:12px}.eot button{padding:6px 10px}dialog{max-width:min(640px,94vw);width:100%;border:1px solid var(--line);padding:20px;border-radius:14px;color:inherit}dialog::backdrop{background:#09262bbf}dialog textarea{height:35vh;margin-top:12px}footer{margin:16px 0 4px}#bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center}#copyStatus{color:var(--accent)}#pos{font-size:13px;color:var(--muted)}
@media(max-width:900px){.layout{grid-template-columns:1fr}.hand{grid-template-columns:repeat(auto-fit,minmax(139px,1fr))}main{padding:12px}header section{padding:14px}.box{padding:12px}.unit{padding:7px}}
select{font:inherit;color:var(--ink);padding:9px;border:1px solid var(--line);background:#fff;border-radius:7px;display:block;width:100%;min-width:0;max-width:100%}
</style>
</head><body>
<header><section><div><small>SOLOSTONE　 /　37.0.2　 /　回合复盘</small><h1>寻罪克瞎 <span style="font-weight:400">对</span> 血 DK</h1></div>
<div id="bar"><span class="hint" id="progress"></span><button class="download" onclick="showExport()">复制已答题目</button></div></section></header>
<main>
<nav><div id="tabs"></div><span class="hint">任选几题即可 · 答案仅在本页，刷新会清空</span></nav>
<div class="layout">
<section class="stack">
<div class="row"><h2 id="caption"></h2><span id="pos"></span></div>
<div id="enemy" class="box player enemy"></div>
<div id="own" class="box player"></div>
<section class="box"><div class="row"><h3>我的手牌</h3><span class="hint">从左到右 · 按当前费用显示</span></div><div id="hand" class="hand"></div></section>
<section class="box"><h3>近期公开操作</h3><div id="trail"></div><small>记录仅展示可见的动作和来源。已知牌面文字供参考，实际费用与身材以当前局面为准。</small></section>
</section>
<section class="box">
<div class="row"><h2>你会接受哪些第一手？</h2><span id="selected" class="tag"></span></div>
<p class="hint">可以多选。如果两张同名牌都行，勾选两张。如果在意流放位置、目标或站位，只选你接受的那一项。</p>
<div id="pick"></div>
<div class="fields"><label>其中最想打哪一手？（选填）<select id="best"></select></label>
<label>还有其他打法？<input id="other" type="text" maxlength="250" placeholder="例如另一张牌、目标或站位"></label>
<label>判断依据（选填）<textarea id="reason" rows="2" maxlength="750" placeholder="最看重什么？哪一个条件改变，你会换打法？"></textarea></label>
<label><input type="checkbox" id="skip"> 信息不足，暂时无法判断</label></div>
<div class="row navigation"><button id="prev" onclick="go(index-1)">上一题</button><button class="btn" id="next" onclick="next()">下一题</button></div>
<div class="eot"><span class="hint">可自由换题，已填内容会保留。</span><button onclick="showExport()">查看并复制答案</button></div>
</section>
</div>
<footer class="hint">局面来自离线模拟。英雄、场上随从、手牌及近期公开行动均截取于做决定之前。选项顺序与建议优先级无关。</footer>
</main>
<dialog id="export"><div class="row"><h2>已答题目</h2><button onclick="$('export').close()">关闭</button></div>
<p class="hint">复制下面的文本发回对话即可。未作答题目不会导出。</p>
<textarea id="result" readonly aria-label="答案"></textarea>
<div class="row"><label><input type="checkbox" id="mode" onchange="format()"> 使用 JSON 格式</label><button class="btn" onclick="copy()">复制答案</button></div><span id="copyStatus" role="status"></span>
</dialog>
<script id="cases" type="application/json">__PUBLIC_DATA__</script>
<script>
'use strict';
const cases=JSON.parse(document.getElementById('cases').textContent);
const $=s=>document.getElementById(s);
const answers=cases.map(c=>({case_id:c.id,accepted:[],preferred:'',other:'',reason:'',skip:false}));
let index=0;
function el(tag,txt,cls){const x=document.createElement(tag);if(txt!=null)x.textContent=txt;if(cls)x.className=cls;return x}
function done(a){return !!(a.accepted.length||a.other.trim()||a.skip||a.reason.trim())}
function count(){return answers.filter(done).length}
const v=x=>x??'？';
function stats(c){
 if(c.type==='MINION')return v(c.atk)+'/'+v(c.health);
 if(c.type==='WEAPON')return v(c.atk)+'/'+v(c.durability)+' 耐久';
 if(c.type==='LOCATION')return v(c.durability)+' 耐久';
 return ''
}
function item(c,i,hand=false){
 const node=el('div',null,'unit'),cost=hand?v(c.cost)+' 费':'';
 const top=el('div',null,'row');
 top.append(el('i',(hand?'手牌 ':'场上 ')+((c.position??i)+1)),el('em',cost));
 node.append(top,el('b',c.name+' '+stats(c)));
 if(c.tags.length)node.append(el('div',c.tags.join(' · '),'hint'));
 if(c.text)node.append(el('p',c.text));return node
}
function side(s,isMe){
 const dest=$(isMe?'own':'enemy'),h=s.hero||{},top=el('div',null,'line');
 dest.replaceChildren(top);
 top.append(el('h3',isMe?'我方 · 恶魔猎手':'对方 · 死亡骑士'));
 for(const x of ['生命 '+v(h.health)+'/'+v(h.maxHealth),'护甲 '+v(h.armor),'攻击 '+v(h.atk),(isMe?'法力 ':'法力上限 ')+(isMe?v(s.mana)+'/':'')+v(s.maxMana)])top.append(el('strong',x));
 let info=['手牌 '+v(s.handCount),'牌库 '+v(s.deck)];
 if(!isMe&&s.corpses!=null)info.push('残骸 '+s.corpses);
 if(s.secretCount)info.push('奥秘等 '+s.secretCount);
 if(s.overloadPending)info.push('下回合过载 '+s.overloadPending);
 if(s.overloadLocked)info.push('锁定法力 '+s.overloadLocked);
 if(h.tags?.length)info.push(...h.tags);
 dest.append(el('div',info.join('　'),'hint'));
 for(let p of [s.power,s.secondaryPower])if(p){
   dest.append(el('div','技能　'+p.name+' · '+v(p.cost)+' 费'+(p.tags.length?' · '+p.tags.join(' / '):'')+'　'+p.text.replace(/^英雄技能/,''),'powers'))
 }
 if(s.weapon)dest.append(el('div','武器　'+s.weapon.name+' '+stats(s.weapon)+'　'+s.weapon.text,'powers'));
 if(s.secrets?.length)dest.append(el('div','持续效果　'+s.secrets.map(x=>x.name).join('、'),'powers'));
 if(!s.field.length)dest.append(el('div','场上无随从或地标','empty'));
 else{const grid=el('div',null,'units');s.field.forEach((c,i)=>grid.append(item(c,i)));dest.append(grid)}
}
function hist(h,turn){
 let dest=$('trail');dest.replaceChildren();
 if(!h.length){dest.append(el('p','暂无可见记录','hint'));return}
 let earlier=el('details');earlier.append(el('summary','更早的行动'));
 h.forEach((m,i)=>{
   const row=el('div',null,'trail');
   row.append(el('strong',(m.turn===turn?'本回合':'T'+v(m.turn))),el('b',m.side==='self'?'我方':'对方',m.side==='self'?'':'them'),el('span',m.verb));
   if(i<h.length-6&&m.turn!==turn)earlier.append(row);else dest.append(row)
 });
 if(earlier.children.length>1)dest.prepend(earlier)
}
function refresh(){
 const a=answers[index];$('selected').textContent=a.skip?'暂跳过':'已选 '+a.accepted.length+' 项';
 $('progress').textContent='已答 '+count()+' / '+cases.length;
 $('tabs').replaceChildren();
 cases.forEach((r,j)=>{
   const b=el('button',r.id,done(answers[j])?'done':'');
   b.setAttribute('aria-current',String(j===index));b.onclick=()=>go(j);$('tabs').append(b)
 });
 $('skip').checked=a.skip;
 const sel=$('best');sel.replaceChildren();
 const empty=el('option','不区分先后或暂不填');empty.value='';sel.append(empty);
 if(!a.accepted.includes(a.preferred))a.preferred='';
 for(const key of a.accepted){const opt=el('option',key+'　'+cases[index].options.find(o=>o.key===key).label);opt.value=key;sel.append(opt)}
 sel.value=a.preferred;sel.disabled=!a.accepted.length;
 Array.from($('pick').children).forEach((b,i)=>b.setAttribute('aria-pressed',String(a.accepted.includes(cases[index].options[i].key))))
}
function go(i){
 if(i<0||i>=cases.length)return;
 index=i;let c=cases[i],a=answers[i];
 $('caption').textContent=c.id+'　己方第 '+Math.ceil(c.turn/2)+' 回合';
 $('pos').textContent=(c.turn%2?'先手':'后手')+' · 全局第 '+c.turn+' 回合';
 side(c.players.opponent,false);side(c.players.self,true);
 $('hand').replaceChildren(...c.players.self.hand.map((r,n)=>item(r,n,true)));
 if(!c.players.self.hand.length)$('hand').append(el('span','无手牌','hint'));
 hist(c.history,c.turn);$('pick').replaceChildren();
 for(const o of c.options){
   const button=el('button',null,'action'),title=el('span',o.label);
   if(o.detail)title.append(el('small',o.detail));
   button.append(el('b',o.key),title);
   button.onclick=()=>{a.skip=false;a.accepted=a.accepted.includes(o.key)?a.accepted.filter(x=>x!==o.key):[...a.accepted,o.key];refresh()};
   $('pick').append(button)
 }
 $('other').value=a.other;$('reason').value=a.reason;
 $('prev').disabled=i===0;$('next').textContent=i===cases.length-1?'查看答案':'下一题';
 refresh();window.scrollTo(0,0)
}
function next(){if(index+1===cases.length)showExport();else go(index+1)}
$('best').onchange=e=>{answers[index].preferred=e.target.value};
$('other').oninput=e=>{let a=answers[index];a.other=e.target.value;if(a.other.trim())a.skip=false;refresh()};
$('reason').oninput=e=>{answers[index].reason=e.target.value;refresh()};
$('skip').onchange=e=>{let a=answers[index];a.skip=e.target.checked;if(a.skip){a.accepted=[];a.other='';$('other').value=''}refresh()};
function format(){
 const filled=answers.filter(done).map(a=>({...a,other:a.other.trim(),reason:a.reason.trim()}));
 $('result').value=$('mode').checked?JSON.stringify({version:'dh-blind-1',answers:filled}):filled.map(a=>[a.case_id+' '+(a.skip?'暂跳过':a.accepted.join('、')),a.preferred?'首选 '+a.preferred:'',a.other?'其他 '+a.other:'',a.reason].filter(Boolean).join(' ｜ ')).join('\n');
 $('copyStatus').textContent=filled.length?'':'先选一手，或写下自己的想法。'
}
function showExport(){format();$('export').showModal()}
async function copy(){
 const r=$('result');if(!r.value)return;
 r.focus();r.select();
 try{await navigator.clipboard.writeText(r.value);$('copyStatus').textContent='已复制'}
 catch{$('copyStatus').textContent='文字已选中，请按 Ctrl+C 复制。'}
}
go(0)
</script></body></html>
"""


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    build(parser.parse_args().folder.resolve())
