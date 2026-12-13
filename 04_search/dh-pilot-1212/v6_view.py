"""Offline V6 replay browser. Reuse the V5 layout, never its games or examples."""
import json

from v5_stats import first_difference, read_game, require
from v5_view import PAGE, compare
from v6_stats import ROOT, config

NAMES = {'old': '原固定', 'fixed': '重训固定', 'adaptive': '重训动态'}
DEST = ROOT / '配对复盘.html'


def replace_region(page, start, end, replacement):
    first = page.index(start)
    last = page.index(end, first)
    return page[:first] + replacement + page[last:]


def render(groups, words, n):
    # The examples are selected from the displayed data, never hardcoded V5 seeds.
    shortcuts = []
    for index, group in enumerate(groups):
        for score, text in ((2, '双胜'), (0, '双负')):
            example = next((p for p in group['pairs'] if p['score'] == score), None)
            if example:
                shortcuts.append(f'<button data-case="{example["seed"]}" data-group="{index}">'
                                 f'{group["names"][0]}对{group["names"][1]} · {text}</button>')
    page = PAGE.replace('寻罪克瞎 · 三版配对复盘', '寻罪克瞎 · 第六轮配对复盘')
    page = page.replace('战绩按各组前一版统计，平局计半分。',
                        '原固定使用最早 67 个训练起点。各组战绩按左方统计，平局计半分。')
    page = replace_region(page, '<span class="meta">新旧对照', '</div>',
                          '</div><div class="bar">' + ''.join(shortcuts))
    page = replace_region(page, ' if(p.check){', ' html+=\'<p class="note">两列', '')
    page = replace_region(page, 'for(const btn of document.querySelectorAll', '</script>',
                          """for(const btn of document.querySelectorAll('[data-case]'))
 btn.onclick=()=>choose(+btn.dataset.group,+btn.dataset.case);
choose(groups.findIndex(g=>g.pairs.length));
""")
    data = json.dumps([groups, words, n], ensure_ascii=False, separators=(',', ':'),
                      allow_nan=False).replace('<', r'\u003c')
    return page.replace('/*DATA*/', data)


def build(root=ROOT):
    plan, _ = config(root)
    groups, words, openings = [], {}, {}
    for left, right in plan['pairs']:
        pairs = []
        for seed in plan['seeds']:
            try:
                a, b = (read_game(root, seed, left, right, seat)[0] for seat in (1, 2))
            except FileNotFoundError:
                continue
            first_difference(a, b)
            start = a['trace'][0]['key']
            require(openings.setdefault(seed, start) == start, f'{seed}: different initial observation')
            pairs.append(compare(a, b, words))
        groups.append(dict(names=[NAMES[left], NAMES[right]], pairs=pairs))
    n = sum(len(g['pairs']) for g in groups)
    require(n > 0, 'No complete pairs')
    return render(groups, list(words), len(plan['seeds'])), n


if __name__ == '__main__':
    html, n = build()
    DEST.write_text(html, encoding='utf8')
    print(f'{n} pairs, {len(html.encode("utf8")):,} bytes')
