"""Local evidence bundle. Run after the three summary scripts, no model or engine."""
import csv,json,hashlib
from pathlib import Path
from collections import Counter
D=Path(__file__).resolve().parent/'diagnostics/rank_v6'
def read(name):return json.loads((D/name).read_text(encoding='utf-8-sig'))
def rows(name):
    with (D/name).open('r',encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def pct(x):return '%.2f%%'%(100*float(x))
NAMES=dict(fixed='重训固定',adaptive='重训动态',old='原固定',v5='上一轮动态',manual='人工公式')
def main():
    p=read('active_index.json');tr=p['summary']['train'];te=p['summary']['test']
    allrows=tr['n']+te['n']
    cf=read('sensitivity.json');off=read('offline.json');stats=read('stats.json')
    paired=rows('pairs.csv');games=rows('games.csv');summary=rows('summary.csv')
    assert len(games)==480 and len(paired)==240 and stats['integrity']['identical_six_game_roots']==80
    assert tr['nonzero']>=1000 and allrows==len(p['entries'])
    assert read('fixed.json')['training_digest']==read('adaptive.json')['training_digest']
    evidence=read('evidence.json')
    table=[]
    for r in summary:
        table.append('| {a} 对 {b} | {wins}–{losses}–{draws} | {rate} | {lo}～{hi} | {double_win} / {double_loss} | {divergent_seeds} | {sig:.3f} |'.format(
            **r,a=NAMES[r['left']],b=NAMES[r['right']],rate=pct(r['score_rate']),lo=pct(r['score_low']),hi=pct(r['score_high']),sig=float(r['p_holm'])))
    out=['# 寻罪克瞎第六轮 · 分歧采样与配对实战','',
         '[240 对逐手复盘](配对复盘.html) · [实战总表](summary.csv) · [逐局](games.csv) · [配对与首次分歧](pairs.csv) · [分歧路线](offline.csv) · [续打复核](sensitivity.csv) · [固定权重](fixed.json) · [动态权重](adaptive.json)','',
         '## 同种子换座','',
         '| 对阵 | 左方胜–负–平 | 左方得分率 | 按种子抽样 95% 区间 | 左方双胜 / 双负 | 发生动作分歧的种子 | 校正后 p |',
         '|---|---:|---:|---:|---:|---:|---:|',*table,'',
         '三组共用 80 个新种子，每个种子各打六局。原固定为 67 个起点训练出的旧版。每组的双胜、双负按同一种子的两局统计。平局计半分。区间按整对重采样 20,000 次，双侧置换检验按种子翻转，三组使用 Holm 校正。两场计分相抵时，策略仍可能选择不同的路线。','',
         '沿用本机 r302、同一副牌、冻结的寻罪克瞎 B 策略、V4 搜索预算、斩杀证明、改选门槛与完整路线执行。只有路线评分器不同。复用相同前缀的模拟预览，实战动作均独立提交引擎。未做 PPO 更新。','',
         '## 采样与拟合','',
         f'按种子顺序封存 {p["games"]} 个来源局，最后一个种子 {p["last"]}。在 {p["stats"]["searched"]} 个局面搜索，找到 {p["stats"]["split"]} 个排序分歧，最终有 {allrows} 个唯一、八条续打均完整的起点，共 {8*allrows:,} 个终局。重复 {p["duplicates"]} 个。原局行动前缀、起点摘要、两条路线、牌序指纹、随机种子、终局结果与实际动作编号保存在 sources 目录。并行提前算出的后续种子未计入。','',
         '| 子集 | 不同来源局 | 起点 | 有得分差 | 其中首选分歧 | 其中备选顺序分歧 |','|---|---:|---:|---:|---:|---:|']
    for a,b in [('训练',tr),('新增留出',te)]:
        out.append(f'| {a} | {b["origins"]} | {b["n"]} | {b["nonzero"]} | {b["top_nonzero"]} | {b["nonzero"]-b["top_nonzero"]} |')
    out+=['',f'训练有差样本中，{tr["gaps"].get("0.25",0)} 个只差 1 胜。四组续打只能得到粗略的经验差。全体训练起点按阶段分布为前中期 {tr["stages"].get("tempo",0)}、收尾 {tr["stages"].get("closing",0)}。','',
        '每个行动回合最多取一个起点。用人工公式、原固定和上一轮动态在同一候选池内评分，取至少有两个评分器给出相反排序的两条完整路线，优先选首选不同的路线。备选分歧包括三者首选相同、对其他两条路线有不同偏好的情况。候选由较窄的搜索生成，首选只相对本次搜索已找到的合法终点。','',
        '每次从未改动的根存档克隆，保持双方手牌和牌库组成，独立重排两边的未知牌位。先检查可见输入、合法动作和库存，再让两条路线使用相同牌序与效果随机种子。每个动作以公开观察摘要和动作键校验，显式结束回合后交由同一固定启发式 ReferenceScore 双方续打。不同路线可能消耗不同次数的随机数。没有重抽对手手牌，没有把真实暗牌次序传给评分器。发生寻罪移入虚空、萨维斯选牌或无法确认效果的生成牌被打出后，停止从该局继续取起点。启发式同分采用合法列表首项，存在选项顺序偏好。','',
        '训练只用本轮合格起点。以 B 减 A 的终局得分差回归人工预估残差，平分起点按 0.25 权重保留，不计入千个门槛。固定版 15 项，动态版另加 23 项交互，随生命压力、抢血、场面、资源及阶段改变。正则强度按来源局分组五折选择。旧留出集未参与，新增留出按来源局种子能否被 11 整除划分。','',
        '## 新留出起点','',
        '| 评分器 | 有差时选得更好 | 首选分歧中选得更好 | 全部起点得分差 MSE | 所选路线平均得分 |','|---|---:|---:|---:|---:|']
    for k in ('manual','old','v5','fixed','adaptive'):
        r=off['all'][k];q=off['top'][k]
        out.append(f'| {NAMES[k]} | {r["hits"]}/{r["informative"]} | {q["hits"]}/{q["informative"]} | {r["mse"]:.5f} | {pct(r["chosen_rate"])} |')
    out+=['','这是从预选的两条路线中二选一的结果，采用 A 作修正上限的参照。样本专门挑选了评分有分歧的局面，不能当作所有实战局面的准确率。','',
          '## 续打对路线优劣的影响','',
          f'按种子顺序抽取原先有得分差的新增留出起点，完成 {cf["complete"]} 个。每一项以初次选择的得分较高路线为参照。第二次选择没有反馈到训练。','',
          '| 复核方式 | 同方向 | 持平 | 反方向 | 原优选平均领先 |','|---|---:|---:|---:|---:|']
    for k,a in [('greedy','保持四组牌序和种子，换冻结 B 续打'),('redraw','仍用原启发式，另抽八组牌序与种子')]:
        q=cf[k]['all'];out.append(f'| {a} | {q["same"]} | {q["tie"]} | {q["opposite"]} | {100*q["mean_signed_delta"]:+.2f} 个百分点 |')
    out+=['','## 换座后结果翻转的例子','',
        '每组按种子顺序列出首个左方双胜和首个双负。两盘在首次分歧前拥有相同的动作和公开信息。此后有多次决策机会，不能把胜负直接归因于这一手。','']
    for r in summary:
        left,right=r['left'],r['right']
        for kind,label in [('double_win','双胜'),('double_loss','双负')]:
            z=next((g for g in paired if (g['left'],g['right'],g['category'])==(left,right,kind)),None)
            if z:out.append(f'- {z["seed"]} · {NAMES[left]}对{NAMES[right]}{label}，第 {z["turn"]} 个行动回合。{NAMES[left]}选「{z["left_selected"]}」，{NAMES[right]}选「{z["right_selected"]}」。')
    out+=['','## 可复现材料','',
         '[重排校验](bridge_check.json) · [采样协议](sampling.json) · [起点索引](active_index.json) · [拟合协议](fit_protocol.json) · [配对协议](arena_protocol.json) · [统计明细](stats.json) · [本机复走说明](复走.md)','',
         f'被排除的异常记录共 {sum(p["unusable"].values())} 个，原因见起点索引的 unusable。牌序重排检查、原局前缀和对战可回放范围仅限本机该构建及这套寻罪克瞎镜像。']
    out+=['','## 计数与复核说明','',
        f'这 1,000 个训练信号来自 {evidence["new_nonzero_source_games"]} 个来源局。{evidence["counts"]["full_top_differs"]} 个起点上三个评分器的首选未完全一致。其中 {tr["top_nonzero"]} 个入选的对照直接比较两条分别拿到首选的路线。其余对照比较备选档次的排序。当前训练覆盖的是两两排序分歧，不能把它解释为实战中改选了一千次。','',
        '新增留出集里，各组在两条路线之间改选的结果如下。只看有得分差的起点容易高估改选频率，因此表内也列出改选后得分相同的次数。','',
        '| 对阵 | 改选 | 左方较好 | 同分 | 右方较好 |','|---|---:|---:|---:|---:|']
    for tag,x in evidence['held_changes'].items():
        a,b=tag.split('_vs_')
        out.append(f'| {NAMES[a]}对{NAMES[b]} | {x["n"]} | {x["wins"]} | {x["ties"]} | {x["losses"]} |')
    out+=['','### 三个可复走的留出起点','',
        '三列为两条路线各自赢下的局数。第二列沿用第一列的牌序与效果种子，第三列重新取八组。','',
        '| 种子与行动回合 | 路线 A 与 B | 原四组 | 换 B 策略 | 重排八组 |','|---|---|---:|---:|---:|']
    for seed,turn,text in [(13000053,8,'蛙生打脸后，鸦魔之种继续走脸，或换掉敌方 4/1 蛙生'),
          (13000416,9,'英雄打脸后选克苏恩的仆从，或用克苏恩的凝视处理凯恩'),
          (13000559,9,'英雄解犬魔之种、凯恩打脸，或英雄打脸、凯恩解子嗣')]:
        a=next(r for r in read(f'sources/{seed}.json')['rows'] if r['turn']==turn)
        b=read('sensitivity/'+a['root']+'.json')
        def wins(r,n):return ' 比 '.join(f'{n*x:g}' for x in r['rates'])
        out.append(f'| {seed} · 第 {turn} 个行动回合 | {text} | {wins(a,4)} | {wins(b["greedy"],4)} | {wins(b["redraw"],8)} |')
    out+=['','[配对校验和分差复核](evidence.json) · [一组同牌序复走记录](replay_check.txt)']
    # Keep conclusions tied to this sealed set only.
    if [(r['left'],r['right'],int(r['wins']),int(r['losses'])) for r in summary]==[
        ('adaptive','old',80,80),('fixed','old',80,80),('adaptive','fixed',79,81)]:
        out[2:2]=['**建议保留原固定评分器。** 新增留出集中，两版都比原固定多选对 4 个起点。正式对战里，两版对原固定均为 80 胜 80 负。两组分别有 50、51 个种子发生动作分歧，只有 6 个种子在换座后出现胜负净差，双胜和双负刚好抵消。当前证据不支持更换基线。','',
         '下一轮值得先增加小分差局面的续打次数。64 个复核起点中，初次相差一胜的 48 个有 20 个在新牌序下保持方向，初次至少相差两胜的 16 个有 14 个保持方向。这项复核样本有限。','']
    (D/'实验报告.md').write_text('\n'.join(out)+'\n',encoding='utf-8')
    print('\n'.join(table))
if __name__=='__main__':main()
