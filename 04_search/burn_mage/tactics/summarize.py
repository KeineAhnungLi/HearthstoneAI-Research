from compare import *
from report import labels,manifest
def collect():
    lines=['# 直伤法决策实验 · 2026-12-14','',
           '[打开同局回看](策略对照.html)　[对瞎子的 128 局复盘](review/REVIEW.md)　[修订策略](precise.py)　[三十二套牌表和权重](../variants/README.md)','',
           '全部使用 SoloStone 37.2.2 候选规则和当前 32 个构筑模型。对手固定为寻罪克瞎、克德和既有萨满模型。沿用各自的行为克隆模型做换牌、抉择、发现和常规出牌。只改变法师行动阶段的选择。未重新训练、未开启 PPO、未接入客户端，原真人录像留出集封存。','',
           '初版在第一组种子上开发，发现过度解场和零费斩杀续接问题后冻结修订版。独立验证另换了 192 个种子，只用于检验修订版。每组 32 套 × 3 个对手 × 2 个种子 × 2 个座位，每个种子均换座，构筑间不复用种子。首轮纯模仿、初版、修订版各打 384 局，独立轮纯模仿和修订版各打 384 局，共 1,920 局。重复比较同一场不重复计局。','',
           '同一对内核对引擎、牌表、权重、开局摘要、座位和首次分歧前每一步以及分歧当步的可见状态摘要。分歧后各自继续至终局，随机事件可能不同。表中区间按种子将两个座位成组重采样 4,000 次，仅描述这组模拟对手下的胜率差，每套牌只有 12 对，不能按构筑排名推断天梯强度。','']
    groups=[]
    for folder,method,title in labels:
        loc=manifest(folder,method);m=read(loc/'metrics.json')
        groups.append(m)
        def row(name,d):
            lo,hi=d['paired_seed_95_pp']
            return f"| {name} | {d['n']} | {d['base']} | {d['new']} | {d['up']} | {d['down']} | {d['pp']:+.2f} | {lo:+.2f} 至 {hi:+.2f} |"
        base='初版' if method=='headtohead' else '纯模仿'
        path=loc.relative_to(H).as_posix()
        lines+=['## '+title,'',f"| 对手 | 配对 | {base}胜 | 策略胜 | 负转胜 | 胜转负 | 胜率差（百分点） | 95% 区间 |",'|---|---:|---:|---:|---:|---:|---:|---|']
        lines+=[row(name,m['opponents'][k])for k,name in opps.items()]+[row('合计',m['all']),'']
        lines+=[f"校验 {m['identical_views_checked']:,} 个共用观测，{m['all']['same_action']} 对全程动作一致。调整前后双方合计有 {m['all']['draws']} 对含平局。 [逐局与首处分歧]({path}/pairs.json)　[指标与文件哈希]({path}/metrics.json)",'']
    new,ret,old,alt=groups
    lines+=['## 策略改动及边界','',
        '1. 有直接致死的合法动作就优先执行。有限搜索检查先开法强、清嘲讽后攻击、飞弹随机分配和组合出牌。每次出牌、攻击、抽牌或随机结算后重算，绝不跨状态复用动作编号。一次搜索返回空不能证明无法斩杀。',
        '2. 把有机会打出的随从攻击、空余法力火冲与可留到法强回合的手牌分开计算。保留有效的自伤开法强，检查先知存活，并在可行时节省激活费用。一般保留模仿模型的先后顺序。异常空过或不划算的火冲才考虑改为过牌、非核心法强随从或地标。',
        '3. 公开压力由未休眠、未冻结的随从、武器和常规变脸估算，没有完整穷举对手的下一回合。优先处理可攻击的吸血随从，比较低耗击杀与冻结。修订后对非瞎子收紧了主动改解场的要求，避免火冲打断卡雷、时空之门和地标。前期抗压规则保留瞎子特例。威胁分数是启发式判断。',
        '4. 两回合推演假设对方没有新动作、己方随从下回合已离场，不给己方场面额外打点。只在能按手牌和牌库张数追溯余牌时比较均匀下一抽。未覆盖的牌、隐藏奥秘、死亡连锁、费用变化、预算截断仍可能令推演失准。此预测不能解释为真实胜率。',
        '5. 初版 m10、种子 91700901、座位 2 在第 48 手跳过了五张零费飞弹。公开信息复走核对了前 45 步。修订后第 13 个半回合用灼烧之风、奥术弹幕、激寒急流、三张飞弹完成 13 点斩杀。[复走原记录](diagnostic/instant_followup.json)　[两版动作对照](策略对照.html?round=3&seed=91700901&seat=2&step=48)','',
        '## 值得回看的实际分歧','',
        '- [m07 · 面对 7/7 吸血](策略对照.html?round=1&seed=91700601&seat=1&step=37)　己方 13 血。纯模仿路线将对手压至 9 血，修订版用奥术涌流解掉寻罪，只打到 15。下个己方回合，原路线是我方 4 血、对方 15 血，修订后我方 11 血、对方 14 血。原负转胜。',
        '- [m09 · 先知激活费用](策略对照.html?round=1&seed=91700801&seat=2&step=11)　场上有 3/3 嘲讽和休眠随从。原路线火冲点先知后结束。改用激寒急流激活先知后，当回合还能打一张飞弹，对方从 30 降到 25。原负转胜。',
        '- [m15 · 防守同时铺场](策略对照.html?round=1&seed=91701400&seat=1&step=31)　原本下冰轮法师再启动地标，换成两张法术处理寻罪，随后打出两张减费的织法者的光辉，再启动地标。下个己方回合保有两条龙，血甲从原路线的 10 提到 20。原负转胜。',
        '- [m02 · 早期改打脸的代价](review/REVIEW.md)　旧局同存档仅替换一手。把激寒急流从 3 攻蛆虫改为英雄，多打两点，留下来的蛆虫下一回合打了三点。两条路线都输。','',
        '前三个例子取自开发种子，均为完整策略对照。后续双方行动与随机消耗可能一起改变。','',
        '## 独立验证中的触发情况','',
        '| 来源 | 触发回合 | 实际当回合获胜 |','|---|---:|---:|']
    for k in ['visible_finish','instant_lethal','modeled_finish']:
        v=new['finish_turns'].get(k,{})
        lines.append(f"| {reason[k]} | {v.get('turns',0)} | {v.get('won',0)} |")
    lines+=['','按来源在同局同回合去重。三行可能覆盖同一回合，只反映实际触发后的兑现情况。没有触发的漏斩另需人工或高预算复核。','',
            '| 改选原因 | 原种子初版 | 原种子修订版 | 独立修订版 |','|---|---:|---:|---:|']
    for k in sorted(set().union(*(x['interventions']for x in groups))):
        lines.append('| '+reason.get(k,k)+' | '+' | '.join(str(x['interventions'].get(k,0)) for x in [old,ret,new])+' |')
    lines+=['',f"独立组共有 {new['decisions']['action']:,} 次法师常规决策，策略改选 {sum(new['interventions'].values()):,} 次。共有 {new['decisions']['choice']} 次选择和 {new['decisions']['mulligan']} 次换牌，均未由规则改写。额外策略计算中位每局 {new['planner_seconds']['per_game_median']} 秒，P95 为 {new['planner_seconds']['p95']} 秒，未计模型和引擎耗时。",'',
            '## 复走','',
            '所有路径在 D 盘。已有单局在哈希相符时复用。若要只检查具体案例，单独运行诊断脚本即可。','',
            '~~~powershell',r"Set-Location 'archive\burn-1213'",
            "$env:TEMP=$env:TMP=(Resolve-Path ./temp).Path","$env:PYTHONIOENCODING='utf-8'","$env:OMP_NUM_THREADS='1'",
            'python -B tactics/diagnostic/instant_followup.py',
            'python -B tactics/instant_check.py','python -B tactics/horizon_test.py',
            'python -B tactics/duel.py plain','python -B tactics/duel.py full --workers 4',
            'python -B tactics/rerun.py --label confirmation --workers 2',
            'python -B tactics/duel.py plain --start 92300000 --label independent',
            'python -B tactics/rerun.py --workers 2',
            'python -B tactics/compare.py','python -B tactics/compare.py --mode precise',
            'python -B tactics/compare.py --mode precise --control full',
            'python -B tactics/compare.py --mode precise --label independent',
            'python -B tactics/report.py','python -B tactics/check_page.py','python -B tactics/summarize.py','~~~']
    lines[2]+='　[裂变合并对照](裂变对照.html)　[定点分支代码](shatter.py)'
    lines[3:3]=['','**首选看独立组。** 纯模仿 111 胜，修订版 121 胜，先手 77 → 87，后手 34 → 34。增益集中在对瞎子和法师先手。总胜率差的区间跨零，萨满还在退步。保留纯模仿作为基准。','',
        '独立组按对局和回合去重，107 个回合出现当回合致死提示，全部实际完成。跨回合推演明确改选只有两局三手。其中 m20 对克德按对手不应对时可打 14 点的路线行动，对方变脸加甲等操作后未兑现，最终落败。m32 对萨满补火冲、预备地卜师，下一回合完成斩杀。现阶段还不能用总胜率证明跨回合推演有效。','',
        '## 验证后另做的裂变合并实验','',
        '锁定上表结果后，扫描两轮修订版的 768 场，筛出 25 局计划单解、但手中另有半张奥术涌流，且中间一至两张牌可能打得出去。以可见手牌顺序、可用费用与合法动作判断，每步重算。25 局全部定点复走，其中 24 局打出合并法术，另一局先打飞弹后出现当回合斩杀，转为直接取胜。1 胜变 6 胜，5 负转胜（对萨满 3、瞎子 2），0 胜转负，原胜局只有一局。样本是看过结果后筛出的困难场景，无法估计普遍胜率，所有主表保持原样。','',
        '[m02 萨满第 50 手](裂变对照.html?seed=92300140&seat=2&step=50)　我方 14 血，面对满场与武器，公示打点为 21。原策略立即用半张奥术涌流解 6/4。分支先下大法师卡雷，再下夹在两半之间的零费坑道地卜师，合并后打脸 12 点，七只敌方随从全部清空，接着下两条 6/6。最终负转胜。','',
        '[独立主表中这个败局](策略对照.html?round=0&seed=92300140&seat=2&step=50)　[筛选与动作记录](merge/summary.json)　[所有 25 局](裂变对照.html)']
    lines[-1:-1]=['python -B tactics/shatter.py','python -B tactics/merge_view.py']
    (H/'README.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
if __name__=='__main__':collect()
