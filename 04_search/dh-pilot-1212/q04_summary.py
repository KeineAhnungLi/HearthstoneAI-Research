"""Build the small public response table without touching the sealed pilot."""
import csv
from q04_public_lines import OUT,LINE,meta,read,save
out=OUT/'Q04_response'
routes={
    'A':'扫2，吸残躯，下小塞，缠蟒洗飞龙',
    'A_no_wash':'A 省略缠蟒，不洗牌',
    'B':'扫2，双嘲讽，下小塞，缠蟒洗飞龙',
    'C_husk_baron':'子嗣吸残躯，刺鞭走脸吸男爵，缠蟒洗飞龙',
    'C_husk_baron_hp':'双吸残躯和男爵，变脸代替洗牌',
    'C_double_wall':'子嗣与刺鞭各召两只嘲讽，缠蟒洗飞龙',
    'C_heal_wall':'吸残躯，召两只嘲讽，缠蟒洗飞龙',
    'C_double_drain':'双吸残躯和戈霍恩，缠蟒洗飞龙',
    'C_double_buff':'刺鞭召两只嘲讽，子嗣加身材，缠蟒洗飞龙',
    'C_husk_leech':'双吸残躯和一条水蛭，缠蟒洗飞龙',
    'C_baron_wall':'吸男爵，召两只嘲讽，缠蟒洗飞龙',
    'C_heal_old_wall':'吸戈霍恩，召两只嘲讽，缠蟒洗飞龙',
    'C_double_wall_hp':'四嘲讽，变脸代替洗牌',
    'D_lash':'扫2，刺鞭吸残躯，缠蟒洗飞龙，留1费',
    'D_wall_lash':'扫2，刺鞭双嘲讽，缠蟒洗飞龙，留1费',
}
assert routes.keys()==LINE.keys()
tally=[]
for key,desc in routes.items():
    case=read(out/(key+'.json'))
    assert case['sequence']==LINE[key]
    nxt=case['next']
    ok=nxt['dh']['result']=='PLAYING'
    assert not ok or nxt['turn']==22
    tally.append([key,desc,case['pre']['dh']['hp'],case['pre']['dh']['deck'],case['proof']['worst_hp_before_draw'],
           max(0,nxt['dh']['hp']),'存活' if ok else '死亡',nxt['dk']['hp'],case['proof']['states']])
def check_row(i,expected):assert next(r for r in tally if r[0]==i)[5]==expected
for i,h in [('A',1),('A_no_wash',0),('B',0),('C_husk_baron',6),('C_double_wall',6)]:check_row(i,h)
p=read(out/'pressure.json')
assert p['branches'][0]['finish']['dh']['result']=='WON' and p['branches'][1]['finish']['dk']['hp']==1
assert read(out/'volley.json')['trail'][-1][1]['dh']['mana']==0
with (out/'路线表.csv').open('w',encoding='utf-8-sig',newline='') as f:
    writer=csv.writer(f)
    writer.writerow(['编号','己方路线','交权时生命','交权时牌库','公开应对下抽牌前生命下界（同血按最坏）','实测到下回合生命（死亡记0）','结果','实测对方生命','公开交换搜索状态数'])
    writer.writerows(tally)
save(out/'review.json',dict(case='Q04',trajectory='A',decision_step=98,root_key=meta['root_key'],
    prompt_letter='A',source='用户先判断进攻成功可能性很低，选 A 争取活下来。',scope='用户未指定缠蟒洗牌目标，由实验选择飞龙之眠。比较针对这一回合，不当作首轮盲测或训练标签。',
    assumptions='只计算已在场的随从、武器、一次食尸鬼技能及水蛭。没有读取对方手牌或实际后续。交换搜索按血量最低分支排序，同血水蛭取不利结果；引擎只复走见证序列，随机同血结果可能不同。没有估计含手牌的胜率。',examples=tally))
print('checked',len(tally),'lines')
