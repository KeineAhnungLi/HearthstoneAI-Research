from meta_1213 import *
from collections import defaultdict
import sys
sys.path.insert(0,str(D/'offline'))
from frozen_meta import local
db=(ROOT.parent/'repair-1212/v3722/hearthstone/data/catalog.sqlite').resolve()
cat={k:json.loads(v)['name'] for k,v in sqlite3.connect(db.as_uri()+'?immutable=1&mode=ro',uri=True).execute('select id,data from cards')}
def readcsv(p):
 with (D/p).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def line(record):
 events=read(local(record['path']))['events']
 ctrl={};cards={};actions=[];turn=0;winner=0
 players={x['entity']:int(x['tags']['50']) for x in events[0]['players']}
 for evt in events:
    e=evt.get('entity')
    if e is not None:
        if evt.get('cardId'):cards[e]=evt['cardId']
        if '50' in evt.get('tags',{}):ctrl[e]=int(evt['tags']['50'])
        if evt.get('tag')==50:ctrl[e]=int(evt['value'])
        if evt.get('tag')==20 and e==events[0]['game']['entity']:turn=int(evt['value'])
        if evt.get('tag')==17 and e in players and str(evt.get('value'))=='4':winner=players[e]
    if evt['op']=='block_start' and evt['blockType'] in (1,7):
        actions.append(dict(turn=turn,i=evt['index'],who=ctrl.get(evt['source']),kind=evt['blockType'],source=evt['source'],target=evt['target'],
                        cid=cards.get(evt['source']),dest=cards.get(evt['target'])))
 def name(key):
    if key and key.startswith('HERO_') and 'bp' not in key.lower() and 'hbp' not in key.lower():return '英雄'
    return cat.get(key,key or '未显示')
 track=defaultdict(list);groups=defaultdict(set)
 for x in actions:
    f=x['cid'] or cards.get(x['source'])
    g=x['dest'] or cards.get(x['target'])
    k=x['turn'];who=x['who'] or ctrl.get(x['source'])
    groups[k].add(who)
    track[k].append(('出 ' if x['kind']==7 else '攻 ')+name(f)+(' → '+name(g) if x['target'] else ''))
 return track,groups,winner
def run():
 src={x['replay_id']:x for x in read(ROOT.parent/'replay-repair-1203/corpus/ssr-inventory.json') if x['status']!='protected'}
 evidence=readcsv('offline/evidence.csv')
 examples=[]
 for label,c in [('克苏恩德线索','visible_ct_druid'),('疑似普通随从萨','candidate_zee_plain'),('克苏恩随从萨线索','visible_zee_ct')]:
    r=max((r for r in evidence if r['category']==c),key=lambda x:x['date'])
    examples.append((r['replay_id'],label,'寻罪克瞎',r['date']))
 for r in readcsv('historical_candidates.csv'):
    if r['opp_class']=='14' and 'JAIL_719' in r['public_initial_opponent_ids'] and int(r['shared'])==30:
        examples.insert(0,(r['replay'],'寻罪和克苏恩体系',r['kind'],r['date']));break
 lines=['# 旧版真人对局中的外战样例','','只展示公开的出牌、英雄技能和攻击事件。按实际回放记录整理，卡名可能在动作开始后才显示，不供训练。部分打出动作属于自动结算。选择、抽牌、效果和回合结束未逐项列出。职业外的对手分型以实际亮出的原生牌为线索，无法证明暗牌构筑。下列记录均早于 37.2.2。','']
 for key,opp,actor,date in examples:
    r=src[key];track,groups,winner=line(r);who=int(r['decision_player_id'])
    pid=r['provider_id'].split(':',1)[-1]
    url=('https://replays.firestoneapp.com/?reviewId=' if r['provider']=='firestone' else 'https://hsreplay.net/replay/')+pid
    lines.extend([f'## {date[:16].replace("T"," ")} · {actor} 对 {opp}','',
      f'记录方为{actor}，结果为'+('胜' if winner==who else '负' if winner else '未知')+f'。客户端版本 {r["client"]}。本地编号 {key}。[源回放]({url})。','',
      '| 行动回合 | 行动方 | 公开动作 |','|---:|---|---|'])
    for turn,labels in track.items():
        player=actor if groups[turn]=={who} else '对手' if groups[turn]=={3-who} else '待核'
        lines.append(f'| {turn} | {player} | '+ ' / '.join(labels)+' |')
    lines.append('')
 (D/'真人外战样例.md').write_text('\n'.join(lines),encoding='utf-8')
if __name__=='__main__':run()
