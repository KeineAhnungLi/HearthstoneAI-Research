"""Build the offline report next to the two manifests."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


HTML = '''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>直伤法构筑对比</title>
<style>
:root{color-scheme:light;--paper:#f8f6f2;--white:#fffefa;--ink:#292420;--muted:#6b6057;--line:#ded8cf;--accent:#994121;--wash:#f4e3d7;--green:#245b42;--green-bg:#e8f1e9;--red:#8d3730;--red-bg:#f9e9e6}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.55 "Microsoft YaHei UI","PingFang SC",system-ui,sans-serif}
main{width:min(1510px,calc(100% - 80px));margin:0 auto;padding:46px 0 40px}
h1,h2,h3,p{margin:0}
h1{font-size:clamp(34px,3.5vw,58px);line-height:1.15;letter-spacing:-.055em}
h2{font-size:23px;line-height:1.3}
h3{font-size:15px}
.intro{display:flex;justify-content:space-between;align-items:end;gap:24px;padding:0 0 24px;border-bottom:3px solid var(--accent)}
.intro p{color:var(--muted);margin-top:11px}
.stats{display:flex;gap:24px;margin:0;flex-wrap:wrap}
.stats div{min-width:78px}
.stats dt{font-size:12px;color:var(--muted)}
.stats dd{font-size:29px;line-height:1.1;margin:0 0 5px;font-variant-numeric:tabular-nums;font-weight:750;color:var(--accent)}
.details,.list{background:var(--white);border:1px solid var(--line);border-radius:12px;margin-top:19px}
.details{padding:21px 24px}
.details-head,.list-head{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}
.details-head h2{display:inline;overflow-wrap:anywhere}
.badge{display:inline-block;background:var(--wash);color:var(--accent);border-radius:4px;padding:2px 7px;font:700 12px/1.65 system-ui,sans-serif;vertical-align:middle;margin-right:6px}
.badge.personal{background:#f2e9dc;color:#644627}
.actions,.filters{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
button,input,select,.action{font:inherit;background:var(--white);color:inherit;border:1px solid var(--line);border-radius:6px;padding:7px 12px}
button:not(:disabled),select,.action{cursor:pointer}
button:disabled{opacity:.45}
.action{color:var(--accent);text-decoration:none}
button:hover:not(:disabled),.action:hover{border-color:var(--accent)}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.diff-grid{display:grid;grid-template-columns:1fr 1fr;gap:22px;margin-top:17px}
.diff-grid p{color:var(--muted)}
.chips{display:flex;gap:7px;flex-wrap:wrap;margin-top:5px}
.chip{display:inline-block;padding:4px 8px;border-radius:5px;overflow-wrap:anywhere}
.plus{background:var(--green-bg);color:var(--green)}
.minus{background:var(--red-bg);color:var(--red)}
.code{margin-top:16px;color:var(--muted);font-size:12px;overflow-wrap:anywhere}
.code code{user-select:all}
.list-head{padding:17px 24px}
.filters label{font-size:13px;color:var(--muted)}
.filters input{width:215px;max-width:100%}
.table-wrap{overflow:auto;max-height:590px;border-top:1px solid var(--line)}
table{width:100%;min-width:1020px;border-collapse:separate;border-spacing:0;font-size:13px;font-variant-numeric:tabular-nums}
th,td{text-align:center;padding:10px 9px;border-bottom:1px solid #ede7de}
th{font-weight:650;background:#f3eee6;position:sticky;z-index:2;top:0;white-space:nowrap}
th[rowspan],td:first-child{text-align:left;position:sticky;left:0;padding-left:24px;min-width:205px;box-shadow:1px 0 var(--line)}
th[rowspan]{z-index:3}
td:first-child{background:var(--white)}
th.group{border-left:1px solid var(--line)}
.second-head th{top:41px}
tr:last-child td{border-bottom:0}
tr.selected td{background:#f9ebdf}
tr:hover td{background:#fbf2e9}
.row-button{appearance:none;border:0;background:none;text-align:left;border-radius:3px;padding:0;color:var(--ink);font-size:13px;font-weight:650;line-height:1.45}
.row-button:hover:not(:disabled){color:var(--accent);text-decoration:underline}
.row-id{display:block;color:var(--muted);font-size:11px;font-weight:500}
.foot{padding:16px 24px;border-top:1px solid var(--line);color:var(--muted);font-size:13px}
.foot p+p{margin-top:5px}
.empty{text-align:center;padding:24px;color:var(--muted)}
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
@media(max-width:860px){main{width:calc(100% - 32px);padding-top:25px}.intro{align-items:start;flex-direction:column}.details,.list-head,.foot{padding-left:16px;padding-right:16px}.stats{gap:14px}.filters{width:100%}}
@media(max-width:490px){.diff-grid{grid-template-columns:1fr;gap:13px}}
.results{display:flex;flex-wrap:wrap;gap:7px 18px;margin:16px 0 6px;font-size:14px;color:var(--green)}
.review{border-top:1px solid var(--line);padding:10px 0 2px;margin-top:12px}
summary{font-weight:600;cursor:pointer}
.list-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(214px,1fr));gap:6px 16px;margin:10px 0;font-size:13px}
.list-cards div{padding:4px 9px;background:#eee9de;border-radius:3px}
.flips{display:flex;gap:7px;flex-wrap:wrap;margin:11px 0}
.flips button[aria-pressed=true]{color:white;background:var(--accent)}
.tape{overflow:auto;max-height:340px}
.tape table{min-width:525px;table-layout:fixed}
.tape th:first-child,.tape td:first-child{width:62px;min-width:0;padding-left:12px}
.tape td{text-align:left;overflow-wrap:anywhere}
.tape td span{display:inline-block;font-size:12px;margin-right:12px;color:var(--muted)}
.tape .focus td{background:#ffe0ae}
.quiet{color:var(--muted);font-size:13px;margin:9px 0}
</style>
</head>
<body>
<main>
  <header class="intro">
    <div><h1>直伤法构筑对比</h1><p>选择牌表，查看卡位差异、模型表现和胜负翻转的对局。</p></div>
    <dl class="stats" id="stats"></dl>
  </header>
  <section class="details" aria-labelledby="detail-title">
    <div class="details-head">
      <div><h2 id="detail-title">构筑详情</h2> <span id="detail-tags"></span></div>
      <div class="actions">
        <button type="button" id="copy">复制卡组码</button>
        <a class="action" id="weights" hidden>打开权重</a>
      </div>
    </div>
    <div class="diff-grid">
      <div><h3>相对 m01 多带</h3><div class="chips" id="plus"></div></div>
      <div><h3>相对 m01 少带</h3><div class="chips" id="minus"></div></div>
    </div>
    <p class="code" id="deck-code"></p>
    <div id="results" class="results"></div>
    <p class="quiet" id="scope"></p>
    <details class="review"><summary>完整牌表</summary><div id="decklist" class="list-cards"></div></details>
    <details class="review" id="review"><summary id="flip-title">胜负翻转复盘</summary>
        <div class="flips" id="flips"></div>
        <p class="quiet" id="flip-desc"></p>
        <div class="tape" id="tape"></div>
    </details>
    <p class="sr-only" role="status" id="status"></p>
  </section>
  <section class="list" aria-labelledby="list-title">
    <div class="list-head">
      <h2 id="list-title">所有构筑</h2>
      <div class="filters">
        <label class="sr-only" for="search">按名称、编号或换牌搜索</label>
        <input type="search" id="search" placeholder="搜索构筑或换牌">
        <label class="sr-only" for="filter">筛选构筑</label>
        <select id="filter">
          <option value="all">全部构筑</option>
          <option value="guide">参考构筑</option>
          <option value="direct">有同构筑训练</option>
          <option value="zero">同构筑训练 0 局</option>
          <option value="personal">录制者重合</option>
          <option value="trained">已训练专精权重</option>
        </select>
        <output id="count" for="search filter" aria-live="polite"></output>
      </div>
    </div>
    <div class="table-wrap" role="region" aria-label="构筑和模型结果" tabindex="0">
      <table>
        <thead>
          <tr>
            <th scope="col" rowspan="2">构筑</th>
            <th scope="colgroup" colspan="5" class="group">同构筑样本</th>
            <th scope="colgroup" colspan="2" class="group">专精训练总量</th>
            <th scope="colgroup" colspan="2" class="group">外部首选命中</th>
            <th scope="colgroup" colspan="2" class="group">实战胜局</th>
          </tr>
          <tr class="second-head">
            <th scope="col" class="group">最新评估</th><th scope="col">历史训练</th><th scope="col">内部验证</th><th scope="col">训练录制人数</th><th scope="col">录制者重合</th>
            <th scope="col" class="group">局数</th><th scope="col">决策数</th>
            <th scope="col" class="group">基线</th><th scope="col">专精</th>
            <th scope="col" class="group">基线</th><th scope="col">专精</th>
          </tr>
        </thead>
        <tbody id="rows"></tbody>
      </table>
      <p class="empty" id="empty" hidden>没有符合当前筛选的构筑。</p>
    </div>
    <div class="foot">
      <p>最新评估、历史训练和内部验证均以局计。录制者重合指历史训练录制者与新录像录制者重合，该个人分支需单独解读，不计入独立验证。</p>
      <p>各专精版本使用共享编码器和独立评分头。同构筑样本较少时，专精训练依赖相似构筑加权迁移。训练列的 0 表示没有同构筑训练样本，不能据此推断胜率。</p>
      <p>外部首选命中以命中手数 / 评估手数表示。实战以胜局 / 每版局数表示。每套牌对三个固定模型，各两个种子换座，关闭规划和 PPO。少量种子在构筑间共用，不能直接作为天梯排名。缺少统计证据的单元格留空。</p>
    </div>
  </section>
</main>
<script id="data" type="application/json">__REPORT_DATA__</script>
<script>
'use strict';
const {targets, metrics} = JSON.parse(document.getElementById('data').textContent);
const byId = id => document.getElementById(id);
const statsFor = id => Object.hasOwn(metrics, id) ? (metrics[id] ?? {}) : {};
const numbers = new Intl.NumberFormat('zh-CN');
const display = value => value == null ? '' : numbers.format(value);
const ratio = (value, total) => value == null ? '' : total == null ? display(value) : display(value) + ' / ' + display(total);
const search = byId('search');
const filter = byId('filter');
let current = targets.find(target => target.id === 'm01') ?? targets[0] ?? null;

function element(tag, content, className) {
  const node = document.createElement(tag);
  if (content != null) node.textContent = content;
  if (className) node.className = className;
  return node;
}

function tagsFor(target) {
  const tags = [];
  if (target.guide === true) tags.push(element('span', '参考', 'badge'));
  if (target.personal === true) tags.push(element('span', '录制者重合', 'badge personal'));
  return tags;
}

function addStat(label, value) {
  const item = element('div');
  item.append(element('dd', display(value)), element('dt', label));
  byId('stats').append(item);
}

function showDiff(id, cards) {
  const container = byId(id);
  const counts = new Map();
  for (const name of cards ?? []) counts.set(name, (counts.get(name) ?? 0) + 1);
  const chips = [...counts].map(([name, copies]) =>
    element('span', copies === 1 ? name : name + ' ×' + copies, 'chip ' + id));
  container.replaceChildren(...(chips.length ? chips : [element('p', cards == null ? '暂无数据' : '无')]));
}

function showDetails() {
  const target = current;
  const copy = byId('copy');
  const weights = byId('weights');
  byId('detail-title').textContent = target ? target.id + ' · ' + target.name : '暂无构筑';
  byId('detail-tags').replaceChildren(...(target ? tagsFor(target) : []));
  showDiff('plus', target?.plus);
  showDiff('minus', target?.minus);
  byId('deck-code').replaceChildren(...(target?.code ? ['卡组码　', element('code', target.code)] : []));
  byId('status').textContent = '';
  copy.textContent = '复制卡组码';
  copy.disabled = !target?.code;
  const trained = target && statsFor(target.id).trained === true;
  weights.hidden = !trained;
  if (trained) weights.href = 'weights/' + encodeURIComponent(target.id) + '/best.pt';
  else weights.removeAttribute('href');
  showMetrics(target);
}

const oppos={dh:'寻罪克瞎',druid:'克德',shaman:'萨满'};
function showMetrics(t) {
  if(!t)return;
  const m=statsFor(t.id);
  const ds=Object.entries(m.by_opponent||{}).map(([k,[x,y,n]])=>element('b', '对'+oppos[k]+'　'+x+'/'+n+' → '+y+'/'+n));
  byId('results').replaceChildren(...ds);
  const caption=[t.train ? '同构筑 '+t.train+' 局，来自 '+t.recorders+' 位录制者。':'没有同构筑训练录像，最接近的来源重合 '+t.max_match+'/30 张。', '各项对比均为原 BC → 构筑版。'];
  if(m.internal)caption.push('历史验证首选命中 '+m.internal.base_hit+'/'+m.internal.n+' → '+m.internal.hit+'/'+m.internal.n+'。');
  if(t.personal)caption.push('活体烈焰系列单列，录制者与部分新版录像重合。');
  if(t.legal_flags?.length)caption.push('奇闻随附卡按录像中的三张一起列出，客户端导入仍待确认。');
  byId('scope').textContent=caption.join(' ');
  byId('decklist').replaceChildren(...(m.decklist||[]).map(([c,name,count])=>element('div',c+' 费　'+name+' ×'+count)));
  const fs=m.flips||[];
  byId('review').hidden=!fs.length;
  byId('flip-title').textContent='胜负翻转复盘 · '+fs.length+' 局';
  const nav=byId('flips');nav.replaceChildren();
  fs.forEach((f,i)=>{
    const b=element('button',oppos[f.rival]+' · '+(f.new=='WON'?'负转胜':'胜转负')+' · '+f.seed+' / '+f.seat);
    b.type='button';nav.append(b);
    b.onclick=()=>{[...nav.children].forEach((el,j)=>el.setAttribute('aria-pressed',String(i===j)));
      byId('flip-desc').textContent='首次分歧在第 '+f.step+' 步。'+f.before+' → '+f.after+'。此处之后按双方各自轨迹展示，不能单凭首次分歧判断胜因。';
      const tab=element('table');const hr=tab.createTHead().insertRow();
      for(const title of ['步数','原 BC','构筑版'])hr.append(element('th',title));
      const body=tab.createTBody();
      const tape=byId('tape');tape.replaceChildren(tab);
      for(let j=0;j<Math.max(...f.lines.map(l=>l.length));j++){
        const row=body.insertRow();row.insertCell().textContent=j+1;
        if(j+1===f.step)row.classList.add('focus');
        for(const seq of f.lines){
          const cell=row.insertCell();if(!seq[j]){cell.textContent='—';continue}
          const [turn,mine,move]=seq[j];cell.append(element('span','T'+turn+(mine?' 我方':' 对手')),document.createTextNode(move));
        }
      }
      if(byId('review').open)tape.scrollTop=Math.max(0,body.rows[f.step-1].offsetTop-95);
    };
  });
  if(fs.length)nav.children[0].click();
}
byId('review').addEventListener('toggle',()=>{if(byId('review').open)byId('flips').querySelector('[aria-pressed=true]')?.click()});

function copyFallback(code) {
  const previousFocus = document.activeElement;
  const field = element('textarea');
  field.value = code;
  field.style.position = 'fixed';
  field.style.opacity = '0';
  field.readOnly = true;
  document.body.append(field);
  field.select();
  try {
    if (!document.execCommand('copy')) throw new Error('copy failed');
  } finally {
    field.remove();
    previousFocus?.focus();
  }
}

byId('copy').addEventListener('click', async () => {
  const target = current;
  try {
    try {
      await navigator.clipboard.writeText(target.code);
    } catch {
      copyFallback(target.code);
    }
    if (target === current) {
      byId('copy').textContent = '已复制';
      byId('status').textContent = '卡组码已复制';
    }
  } catch {
    if (target === current) {
      byId('copy').textContent = '请选择卡组码手动复制';
      byId('status').textContent = '请选择卡组码手动复制';
    }
  }
});

function appendRow(target, metrics) {
  const row = element('tr');
  const name = element('td');
  const button = element('button', target.name, 'row-button');
  button.type = 'button';
  button.setAttribute('aria-pressed', String(target === current));
  button.append(element('span', target.id, 'row-id'));
  button.addEventListener('click', () => {
    current = target;
    showDetails();
    const old = byId('rows').querySelector('.selected');
    old?.classList.remove('selected');
    old?.querySelector('button').setAttribute('aria-pressed', 'false');
    row.classList.add('selected');
    button.setAttribute('aria-pressed', 'true');
    if(byId('detail-title').getBoundingClientRect().top<0)byId('detail-title').scrollIntoView({block:'start'});
  });
  name.append(button);
  if (target.guide === true) name.append(' ', element('span', '参考', 'badge'));
  row.append(name);
  const cells = [
    display(target.fresh), display(target.train), display(target.valid), display(target.recorders),
    target.personal === true ? '是' : target.personal === false ? '否' : '',
    display(metrics.donors), display(metrics.rows), ratio(metrics.base_hit, metrics.n),
    ratio(metrics.hit, metrics.n), ratio(metrics.base_w, metrics.games), ratio(metrics.w, metrics.games),
  ];
  for (const value of cells) row.append(element('td', value));
  if (target === current) row.classList.add('selected');
  return row;
}

function matchesFilter(target) {
  switch (filter.value) {
    case 'guide': return target.guide === true;
    case 'direct': return target.train > 0;
    case 'zero': return target.train === 0;
    case 'personal': return target.personal === true;
    case 'trained': return statsFor(target.id).trained === true;
    default: return true;
  }
}

function showRows() {
  const query = search.value.trim().toLowerCase();
  const visible = targets.filter(target => matchesFilter(target) && (
    !query || [target.id, target.name, ...(statsFor(target.id).decklist||[]).map(t=>t[1]), ...(target.plus ?? []), ...(target.minus ?? [])]
      .some(value => value.toLowerCase().includes(query))));
  if (visible.length && !visible.includes(current)) {
    current = visible[0];
    showDetails();
  }
  byId('rows').replaceChildren(...visible.map(target => appendRow(target, statsFor(target.id))));
  byId('empty').hidden = visible.length !== 0;
  byId('count').textContent = display(visible.length) + ' / ' + display(targets.length) + ' 套';
}

addStat('目标构筑', targets.length);
addStat('参考构筑', targets.filter(target => target.guide === true).length);
if (targets.some(target => statsFor(target.id).trained != null)) {
  addStat('已训练权重', targets.filter(target => statsFor(target.id).trained === true).length);
}
search.addEventListener('input', showRows);
filter.addEventListener('change', showRows);
showDetails();
showRows();
</script>
</body>
</html>
'''


def main():
    targets = json.loads((ROOT / "targets.json").read_text(encoding="utf-8-sig"))
    metrics_path = ROOT / "metrics_table.json"
    metrics = json.loads(metrics_path.read_text(encoding="utf-8-sig")) if metrics_path.is_file() else {}
    data = json.dumps({"targets": targets, "metrics": metrics or {}}, ensure_ascii=False)
    # Protect the JSON from HTML parsing even when names contain markup.
    data = data.replace("<", "\\u003c")
    destination = ROOT / "构筑对比.html"
    destination.write_text(HTML.replace("__REPORT_DATA__", data, 1), encoding="utf-8")
    print(destination)


if __name__ == "__main__":
    main()
