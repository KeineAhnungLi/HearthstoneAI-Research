from analysis_league import *
from urllib.parse import urlencode
def fmt(x):return f'{x:g}'
def rankrows(rows):
    content=['| 名次 | 选手 | 积分 | 对手分 | 轮胜–平–负 | 小局胜–负–平 | 先手胜/局 | 后手胜/局 | 跨职业胜/局 | 改选手数 |',
             '|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    def ct(x):return f'{x[0]}/{sum(x)}'
    for r in rows:
        content.append(f"| {r['rank']} | [{r['name']}](瑞士轮战报.html?id={r['id']}) | {fmt(r['points'])} | {fmt(r['bh'])} | {r['mw']}–{r['mt']}–{r['ml']} | {r['w']}–{r['l']}–{r['t']} | {ct(r['start'])} | {ct(r['coin'])} | {ct(r['cross'])} | {r['changes']} |")
    return content+['']
def ctrl_analysis(stats,rows,roster,control):
    overall=stats['search'];by=stats['bysearch']
    def sub(title,s):
        return f"| {title} | {s['n']} | {fmt(s['base'])} | {fmt(s['policy'])} | {s['changed']} | {s['up']} | {s['down']} | {s['delta']:+g} |"
    pairs=['| 搜索配置 | 对照局数 | 纯 B 得分 | 搜索得分 | 改选局数 | 负转胜 | 胜转负 | 净得分 |','|---|---:|---:|---:|---:|---:|---:|---:|']
    for k,s in sorted(by.items(),key=lambda kv:-kv[1]['delta']):
        if not s['n']:continue
        pairs.append(sub(f"[{label(roster[k])}](瑞士轮战报.html?view=sn&id={k})",s))
    pairs+=[sub('合计',overall),'']
    grouped={'先手':[r for r in control if r['first']], '后手':[r for r in control if not r['first']],
             '本职业对手':[r for r in control if roster[r['op']]['hero']=='demonhunter'],
             '跨职业对手':[r for r in control if roster[r['op']]['hero']!='demonhunter']}
    for hero in HERO:grouped['对阵'+HERO[hero]]=[r for r in control if roster[r['op']]['hero']==hero]
    effects={g:relative(x)for g,x in grouped.items()if x}
    save(HOME/'comparison_by_group.json',effects)
    pairs+=['### 同一批对照，按先后手与对手分组','',pairs[0].replace('搜索配置','分组'),pairs[1]]
    for g,v in effects.items():pairs.append(sub(g,v))
    return pairs+['','先后手、职业内外和对手职业是三种切分方式，不能跨组相加。','']
def examples(rows,roster,controls):
    chosen=[];taken=set()
    by={k:0 for k in roster}
    for sign in (1,-1):
        possibilities=[r for r in controls if r['delta']==sign]
        possibilities.sort(key=lambda r:(r['reason']not in ('tempo','closing','proof'),-r['round'],r['seed']))
        for r in possibilities:
            tag=(r['id'],r['delta'])
            if tag in taken or len([x for x in chosen if x['delta']==sign])>=4:continue
            chosen.append(r);taken.add(tag)
    path=(BUILD/'data/catalog.sqlite').resolve().as_uri()+'?mode=ro'
    with sqlite3.connect(path,uri=True)as db:
        dbnames={v['id']:v['name']for blob, in db.execute('select data from cards')for v in [json.loads(blob)]}
    def act(a):
        tag={'mulligan':'换牌','play':'打出','end_turn':'结束回合','activate':'启动','prepare':'预备','attack':'攻击','hero_power':'技能','choose':'选择','trade':'交易'}.get(a[1],a[1])
        return (tag+' '+(dbnames.get(a[2],a[2])or '')+(' → '+dbnames.get(a[3],a[3]) if a[3]else '')).strip()
    content=['| 结果 | 版本 | 对手 | 首处改选 | 纯 PPO B | 搜索 | 回看 |','|---|---|---|---|---|---|---|']
    for x in chosen:
        t=load(HOME/'league'/f"r{x['round']:02d}"/x['file'])['trace'][x['step']-1]
        url='瑞士轮战报.html?'+urlencode(dict(view='sn',id=x['id'],game=x['file']))
        content+=[f"| {'负转胜' if x['delta']>0 else '胜转负'} | {label(roster[x['id']])} | {label(roster[x['op']])} | T{(t[0]+1)//2} 第 {x['step']} 手 | {act(t[4])} | {act(t[3])} | [R{x['round']} · {x['seed']} · 座 {x['seat']+1}]({url}) |"]
    return content+['','表中的首处分歧用于定位，两条路线之后还可能有多次决策变化和不同的随机消耗。','']
def publish():
    stats,rows,fixtures,c=analyze(10);results(stats,rows,fixtures,c)
    s=stats;ctrl=s['search'];champ=rows[0];roster=load(HOME/'frozen.json')['entrants']
    sw=s['sidewins'];reg=s['n']-sw.get('draw',0)
    text=['# SoloStone 全模型瑞士轮 · 2026-12-14','',
          '[打开战报与操作回看](瑞士轮战报.html)　[完整排名](瑞士轮排名.csv)　[逐局结果](逐局对阵.csv)　[瞎子搜索同局对照](瞎子同局对照.csv)　[冻结名册](frozen.json)','',
          f"**{champ['name']} 排名第一。** 10 轮 {champ['points']:g} 分，{champ['mw']} 轮胜、{champ['mt']} 轮平、{champ['ml']} 轮负，正式小局 {champ['w']} 胜 {champ['l']} 负 {champ['t']} 平。排名依据是瑞士轮积分及对手分。每名选手只遇到 10 个对手，赛程不同，不能把相邻名次解释为稳定的强弱差。",
          '',f"共 {s['registered']} 个参赛配置，来自 {s['weights']} 份不同策略权重和 {s['decks']} 套牌表。{s['pairs']} 组对阵、{s['n']:,} 局正式比赛，每名选手都完成 20 局，无轮空、无重复对手。实际先手 {sw['first']} 胜，后手 {sw['second']} 胜，小局平局 {sw.get('draw',0)} 场。单局结束时的半回合数中位数为 {s['turn_median']:g}。另有 {ctrl['n']} 局同局对照，不计瑞士轮积分。",
          '','## 前十','',*rankrows(rows[:10]),
          '## 瞎子 PPO 与各代搜索','',*rankrows([x for x in rows if x['hero']=='demonhunter'and x['group'] in ('瞎子搜索','PPO')]),
          '### 固定赛程下，搜索带来多少增益','',
          f"九个搜索版本共用 PPO B 20,032 局权重和完全相同的寻罪克瞎牌表。对每次出场，在相同种子、座位和对手下只把该选手切回纯 PPO B，核对双方起手摘要、实际先手和首次分歧前含该步的可见输入摘要。原对局双方都有搜索时分别做两次单边替换。纯 PPO B 得 {fmt(ctrl['base'])} 分，搜索得 {fmt(ctrl['policy'])} 分，差 {ctrl['delta']:+g} 分，折合 {100*ctrl['delta']/ctrl['n']:+.2f} 个百分点。按 {ctrl['seeds']} 个不同比赛种子分组抽样 4,000 次，描述性 95% 区间 {ctrl['ci'][0]:+.2f} 至 {ctrl['ci'][1]:+.2f} 个百分点。",
          '','搜索胜率与纯 PPO 在主榜的表现不宜直接相减。对照只衡量给定这批对手时的改选作用，保留了原策略打高分后遇到更强对手的赛程，不等价于纯 PPO 自行重赛。每版仅 20 局，各自对手也不同。分数按胜 1、平 0.5、负 0 计。','',
          *ctrl_analysis(stats,rows,roster,c),'## 代表对局','',
          '[第 3 轮，寻罪克瞎对血 DK，种子 64151421](瑞士轮战报.html?view=sn&id=dh-v2-hybrid&game=64151421-0.json)　同为先手。纯 PPO B 第二回合打恐怖收割，第三回合再打恐怖收割，最终输给血 DK。V2 第二回合先打蛙生，第三回合打虫害侵扰，接毒刺虫和突袭随从清掉拼接骑士，让蛙生攻击英雄造成 4 点伤害。V2 第六回合以英雄攻击取胜。两条路线均执行到终局。','',
          *examples(rows,roster,c),
          '## 按职业统计','',
          '| 职业 | 参赛数 | 跨职业胜–负–平 | 跨职业胜率 | 同职业小局数 | 该职业最高名次 |','|---|---:|---:|---:|---:|---|']
    for k,x in sorted(s['byclass'].items(),key=lambda t:-t[1]['w']/t[1]['n']):
        best=next(r for r in rows if r['hero']==k)
        text.append(f"| {HERO[k]} | {x['players']} | {x['w']}–{x['l']}–{x['t']} | {100*x['w']/x['n']:.1f}% | {x['mirror']} | 第 {best['rank']} · {best['name']} |")
    text+=['','同职业不同牌表仍算同职业。选手数量、权重代际、对手分布各不相同，这一列不能用于推断天梯职业强度。','',
           '## 赛制和参赛范围','',
           '- 全部在 D 盘已有的 37.2.2 候选引擎上比赛，采用克德实验中增加严格遮蔽预览的同一份构建。卡组绑定后按卡牌 ID 排序交给引擎洗牌。AI 依据自己可见的局面及合法候选决策，含换牌、出牌和选择。没有重训、接入客户端或使用原真人留出集。',
           '- 赛前打乱顺序。每轮用最小权完美匹配禁止重复对手，优先积分接近，同等分差下减少同职业配对和反复遇到同职业。每组同种子交换物理座位，比较两局胜场，胜轮 1 分、平轮各 0.5 分。依次按积分、对手总积分、小局净胜、赛前固定次序排名。',
           f"- 其中 {s['forced_pairs']} 对只有一方带艾雅（JAIL_504），该牌使其始终后手，仍然交换物理座位。首轮赛后校验已为这个规则增加例外，没有重抽种子或改动成绩。[校验修订记录](validator.json)",
           '- 三十二套直伤法微调权重全部以纯模型出战。另以 m01 作为相同牌表、相同权重的策略对照，加入战术初版、修订版和裂变实验版。其余 31 套没有各自重复套用全部策略。克德沿用历史对照牌表 6c44775c6ff0，与专精训练权重内代表牌表相差两个卡位。',
           '- 除标注的策略选手外，不额外开启斩杀和防斩杀助手，历史模型保留其已学行为。PPO 按训练来源标记。克德早期搜索及瞎子历史策略移植至严格预览，不模拟未公开的随机分支，不启用蛙生专用选项和临时实体别名恢复。搜索失去可靠路径时回到可见信息策略。部分原实验环境与本次有差异。',
           '- 按权重张量、词表及配置、牌表和决策方式去重，保留同网络不同控制器或通用权重不同牌表。排除训练中间快照、仅供吞吐验证的 8 局权重、单独价值网络和外部付费 API 模型。克德实验性梦境补丁版依赖另一套引擎，未混入。血 DK 与瞎子训练用 A、B 起点都标为初始 BC。',
           '- 本机没有寻罪克瞎 PPO A 10,016、血 DK 胜率初始化 PPO 10,016 及血 DK 后果版短训 PPO 32 的最终文件。虽有历史回执，这些终版未参加。血 DK 的短训价值初始化 checkpoint 单独列出。寻罪克瞎 PPO B 10,016 使用发布封装，核对了与训练原件的张量、配置、词表和牌表一致。20,032 局版核对了历史评估文件哈希。','',
           '## 复核命令','',
           '~~~powershell',r"Set-Location 'archive\swiss-1214'",
           '$env:TEMP=$env:TMP=(Resolve-Path ./temp).Path',"$env:PYTHONIOENCODING='utf-8'",
           'python -B resume.py 5','python -B paired_dh.py','python -B publish.py','python -B viewer.py','python -B test_viewer.py','~~~','',
           '前两条复用已落盘的对局。后续命令重算名次、生成 CSV 与独立网页，最后做轻量的离线打开检查。原始轨迹在 league 和 ablation 下，所有权重继续使用本机原路径。']
    (HOME/'README.md').write_text('\n'.join(text)+'\n',encoding='utf8')
    print('checked',s['n'],ctrl['n'],champ['name'],ctrl['delta'])
if __name__=='__main__':publish()
