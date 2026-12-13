"""Summarize synchronized DH PPO receipts without loading weights or running games."""
import argparse
from collections import Counter
from itertools import product
import json
import os
from pathlib import Path
from random import Random
from statistics import mean
from tempfile import NamedTemporaryFile


DEFAULT_DIR = Path(__file__).resolve().parent / 'local/dh-scale-ppo-1124'
POINTS = {'WON': 1.0, 'TIED': 0.5, 'LOST': 0.0}
OUTCOMES = {'WON': '胜', 'TIED': '平', 'LOST': '负'}
METHODS = {'base': '原专精', 'compact-4096': '原容量 PPO', 'deep-4096': '加深 PPO'}
OPPONENTS = {'mage': '直伤法', 'blood': '血 DK', 'mirror': '寻罪克瞎'}
CONTRASTS = [('base', 'compact-4096'), ('base', 'deep-4096'), ('compact-4096', 'deep-4096')]


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def training_table(root):
    lines = ['## 训练进度', '', '| 分支 | 已保存的完局数 | 有效策略决策 | 训练累计小时 | 平均局/小时 |',
             '|---|---:|---:|---:|---:|']
    detail = []
    timing = []
    online = []
    initial = {}
    for arm, label in [('compact', '原容量 PPO'), ('deep', '加深 PPO')]:
        updates = sorted((root / arm).glob('update-[0-9]*.json'))
        if not updates:
            lines.append(f'| {label} | 暂无已同步更新 | — | — | — |')
            continue
        latest = read(updates[-1])
        games, seconds = latest['completed'], latest['total_seconds']
        if games != int(updates[-1].stem.split('-')[-1]) or seconds <= 0:
            raise ValueError(f'Invalid training receipt: {updates[-1]}')
        lines.append(f'| {label} | {games:,} | {latest["total_decisions"]:,} | {seconds/3600:.2f} | '
                     f'{games*3600/seconds:.1f} |')
        receipts = [read(p) for p in updates]
        played = [g for r in receipts for g in r.get('games', [])]
        if len(played) == games and played:
            rollout = sum(r['rollout_seconds'] for r in receipts)
            update = sum(r['update_seconds'] for r in receipts)
            timing.append(f'| {label} | {rollout/3600:.2f} | {update/60:.1f} | '
                          f'{rollout/(rollout+update):.1%} |')
            counts = Counter()
            for g in played:
                counts.update(g['commits'])
            tool = counts['certain_lethal'] + counts['tool_override'] + counts['early_end_guard']
            detail.append(f'| {label} | {counts["phase_mulligan"]:,} | {counts["phase_choice"]:,} | '
                          f'{counts["phase_action"]:,} | {tool:,} | {counts["single_legal"]:,} |')
            initial[arm] = [(g['seed'],g['seat'],g['opponent'],g['outcome'],g['engine_steps'],g['commits'])
                            for g in receipts[0]['games']]
            if games == 4096:
                for start in range(0,games,1024):
                    block = played[start:start+1024]
                    rates = [mean(POINTS[g['outcome']] for g in block if g['opponent'] == rival)
                             for rival in ('mage','blood','mirror','shaman')]
                    online.append(f'| {label} | {start+1:,}–{start+1024:,} | '
                                  + ' | '.join(f'{rate:.1%}' for rate in rates) + ' |')
    if detail:
        lines.extend(['', '| 分支 | 换牌 | 选择 | 普通决策 | 工具接管 | 唯一合法动作 |',
                      '|---|---:|---:|---:|---:|---:|', *detail])
    if initial.keys() == {'compact','deep'}:
        same = sum(a==b for a,b in zip(initial['compact'],initial['deep']))
        lines.extend(['', f'首次更新前，两个模型在同一批开局中有 {same}/{len(initial["compact"])} 局'
                      '的赛果、引擎动作总数和各类提交计数一致。'])
    if timing:
        lines.extend(['', '| 分支 | 生成在线对局（小时） | 梯度更新（分钟） | 对局占两项用时 |',
                      '|---|---:|---:|---:|', *timing, '',
                      '生成在线对局的时间包含规则引擎、两侧战术搜索、策略推理及进程通信。计时只覆盖进入检查点的批次。'])
    if online:
        lines.extend(['','### 训练时对固定对手的表现','',
                      '| 分支 | 在线开局序号 | 直伤法 | 血 DK | 寻罪克瞎 | 法术萨 |',
                      '|---|---:|---:|---:|---:|---:|', *online,'',
                      '每格包含 256 局。这里按实际采样策略的胜负平计分，包含探索和更新中的各版策略。'
                      '下表的独立实战才使用冻结的最终权重与新的对手权重。'])
    return lines


def registered_results(root, spec):
    models = spec['final_arms']
    strata = spec['blind_seeds']
    if set(models) != set(METHODS) or len(models) != len(METHODS) or not spec['both_seats']:
        raise ValueError('Unexpected registered methods or seats')
    if not strata or any(not seeds or len(set(seeds)) != len(seeds) for seeds in strata.values()):
        raise ValueError('Each opponent requires distinct registered seeds')
    folder = root / 'blind-4096'
    cases = [(a, o, seed, seat) for o, seeds in strata.items() for a, seed, seat in product(models, seeds, (0, 1))]
    planned = set(cases)
    observed = {}

    def add(row):
        key = (row['model'], row['opponent'], row['seed'], row['seat'])
        if key not in planned or key in observed and observed[key] != row.get('outcome'):
            raise ValueError(f'Unregistered or conflicting result for {key}')
        if row.get('outcome') in POINTS:
            observed[key] = row['outcome']
        return key

    result_file = folder / 'results.json'
    if result_file.exists():
        for row in read(result_file)['games']:
            add(row)
    for case in cases:
        path = folder / ('-'.join(map(str, case)) + '.json')
        if path.exists() and add(read(path)) != case:
            raise ValueError(f'Receipt stored under wrong case: {path}')
    return folder, cases, observed


def score_table(strata, models, observed):
    lines = ['## 独立实战', '', '| 模型 | 对手 | 完局 | 胜 | 平 | 负 | 得分率 |',
             '|---|---|---:|---:|---:|---:|---:|']
    for model in models:
        for opponent in [*strata, None]:
            counts = Counter(outcome for (m, o, _, _), outcome in observed.items()
                             if m == model and (opponent is None or o == opponent))
            total = counts.total()
            score = (counts['WON'] + counts['TIED'] / 2) / total
            name = OPPONENTS.get(opponent, opponent) if opponent is not None else '合计'
            lines.append(f'| {METHODS[model]} | {name} | {total} | {counts["WON"]} | {counts["TIED"]} | '
                         f'{counts["LOST"]} | {score:.1%} |')
    return lines


def quantile(sorted_values, q):
    pos = (len(sorted_values) - 1) * q
    lower = int(pos)
    weight = pos - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[min(lower+1, len(sorted_values)-1)] * weight


def interval(blocks, iterations, rng):
    total = sum(map(len, blocks))
    point = sum(sum(values) for values in blocks) / total
    draws = sorted(sum(sum(rng.choices(values, k=len(values))) for values in blocks) / total
                   for _ in range(iterations))
    return tuple(100 * x for x in (point, quantile(draws, .025), quantile(draws, .975)))


def trace_link(method, case, folder, relative_to):
    rival, seed, seat = case
    path = folder / f'{method}-{rival}-{seed}-{seat}.jsonl'
    if not path.is_file():
        return None
    with path.open(encoding='utf-8-sig') as stream:
        first = stream.readline().strip()
    if not first:
        return None
    first_action = json.loads(first)
    if first_action.get('seed') != seed or 'action' not in first_action:
        raise ValueError(f'Unexpected replay: {path}')
    try:
        target = Path(os.path.relpath(path, relative_to)).as_posix()
    except ValueError:
        target = path.resolve().as_posix()
    return f'[{METHODS[method]}](<{target}>)'


def comparisons(strata, observed, folder, relative_to, iterations, random_seed):
    rng = Random(random_seed)
    lines = ['## 配对得分差', '', '| 比较 | 对手 | 独立种子 | 得分率差（百分点） | 95% 区间 | 变好／相同／变差 |',
             '|---|---|---:|---:|---:|---:|']
    examples = ['## 胜负翻转录像', '']
    for old, new in CONTRASTS:
        title = f'{METHODS[new]} 对 {METHODS[old]}'
        by_opp = {}
        transitions = {}
        for opponent, seeds in strata.items():
            blocks = []
            for seed in sorted(seeds):
                seat_diffs = []
                for seat in (0, 1):
                    k = (opponent, seed, seat)
                    a, b = observed[(old, *k)], observed[(new, *k)]
                    transitions[k] = (a, b)
                    seat_diffs.append(POINTS[b] - POINTS[a])
                blocks.append(mean(seat_diffs))
            by_opp[opponent] = blocks
        for opponent in [*strata, None]:
            groups = list(by_opp.values()) if opponent is None else [by_opp[opponent]]
            point, lower, upper = interval(groups, iterations, rng)
            diffs = [POINTS[b] - POINTS[a] for (o, _, _), (a,b) in transitions.items()
                     if opponent is None or o == opponent]
            n_up, n_same, n_down = sum(d > 0 for d in diffs), diffs.count(0), sum(d < 0 for d in diffs)
            name = '全部' if opponent is None else OPPONENTS.get(opponent, opponent)
            lines.append(f'| {title} | {name} | {sum(map(len, groups))} | {point:+.1f} | '
                         f'[{lower:+.1f}, {upper:+.1f}] | {n_up}／{n_same}／{n_down} |')
        pairs = [('LOST', 'WON'), ('WON', 'LOST')]
        pairs.extend(pair for pair in [('LOST', 'TIED'), ('TIED', 'WON'), ('WON', 'TIED'), ('TIED', 'LOST')]
                     if pair in transitions.values())
        for pair in pairs:
            matches = [k for k in sorted(transitions) if transitions[k] == pair]
            if not matches:
                examples.append(f'- {title}，{OUTCOMES[pair[0]]}转{OUTCOMES[pair[1]]} 0 局。')
                continue
            message = '两版对应的本地逐动作录像尚未同时同步。'
            for case in matches:
                before = trace_link(old, case, folder, relative_to)
                after = trace_link(new, case, folder, relative_to)
                if before and after:
                    o, seed, seat = case
                    message = f'示例为对{OPPONENTS.get(o,o)}，种子 {seed}，模型座位 {seat+1}。{before} · {after}'
                    break
            examples.append(f'- {title}，{OUTCOMES[pair[0]]}转{OUTCOMES[pair[1]]}共 {len(matches)} 局。{message}')
    lines.extend(['', f'胜、平、负得分分别为 1、0.5、0。按对手分层，在每个对手内整块重抽种子，'
                  f'保留同一种子的两座位和两模型配对。区间为 {iterations:,} 次重抽的百分位估计。'
                  '区间描述这组对手上的开局波动，训练随机种子只有一组。', '', *examples])
    return lines


def render(root, relative_to, iterations, random_seed):
    lines = ['# 寻罪克瞎 PPO 实验结果', '', *training_table(root), '']
    path = root / 'registration.json'
    if not path.exists():
        lines.append('尚未同步预登记文件，盲测进度待确认。')
        return '\n'.join(lines)
    spec = read(path)
    folder, cases, observed = registered_results(root, spec)
    lines.append(f'盲测已取得 {len(observed)}/{len(cases)} 个已完成赛果。')
    if len(observed) != len(cases):
        lines.append('全部预登记赛果齐全后生成得分表、配对区间与翻转录像。')
    else:
        lines.extend(['', *score_table(spec['blind_seeds'], spec['final_arms'], observed), '',
                      *comparisons(spec['blind_seeds'], observed, folder, relative_to, iterations, random_seed)])
    return '\n'.join(lines)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, nargs='?', default=DEFAULT_DIR)
    parser.add_argument('--report', type=Path, help='Save Markdown to this file; otherwise print to stdout.')
    parser.add_argument('--draws', type=int, default=10000)
    parser.add_argument('--seed', type=int, default=1124096)
    args = parser.parse_args()
    if not args.directory.is_dir() or args.draws < 100:
        parser.error('Supply an existing experiment directory and at least 100 bootstrap draws')
    if args.report and args.report.suffix.lower() != '.md':
        parser.error('The report output must be a Markdown file')
    relative_to = args.report.resolve().parent if args.report else args.directory.resolve()
    report = render(args.directory.resolve(), relative_to, args.draws, args.seed)
    if args.report:
        relative_to.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=relative_to, delete=False) as out:
            out.write(report + '\n')
            tmp = Path(out.name)
        tmp.replace(args.report)
    else:
        print(report)
