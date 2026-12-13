"""Rewind sources from the fixed modern snapshot; mechanism tokens are not decks."""
COUNTS={cid:1 for cid in ('TIME_000','CORE_EDR_004_2026','TIME_001','TIME_003','TIME_008',
    'TIME_018','TIME_433','TIME_602','TIME_034','TIME_441','TIME_002','TIME_014','TIME_033','TIME_610','TIME_004')}
# The pinned 254477 client text has three instances; older 34.0 notes say two.
COUNTS['TIME_038']=3
NEW=set(COUNTS)|{'TIME_035','END_036'}
TOKENS={'TIME_000ta','TIME_000tb','TIME_003e','TIME_610t2'}
HALVES={'TIME_035':('death','taunt')}
LIMITED={'TIME_000','CORE_EDR_004_2026','TIME_018','TIME_602','TIME_034','TIME_002','TIME_014','TIME_033','TIME_038','TIME_035','END_036'}
POOL_SPECS={'TIME_000':[('minion',None,None)],'CORE_EDR_004_2026':[('beast','MAGE',None)],
 'TIME_018':[('holy',None,None)],'TIME_034':[('weapon',None,None)],'TIME_002':[('spell','MAGE',None)],
 'TIME_014':[('budget_minion',None,12)],'TIME_033':[('nature',None,None)],
 'TIME_038':[('legendary',None,None)],'TIME_602':[('cost_beast',None,3)],'TIME_035':[('rewind',None,None)]}
POOL_SPECS['END_036']=[('class_rewind',None,None)]
RULE_NOTE='回溯恢复出牌前整局状态并重新出牌，保留新的随机序列进度；恢复法力、手牌、牌库、触发记录和附魔，等待内部选择完成后再询问。自动施法暂不弹回溯、被反制后暂不提供回溯；这些交互及特殊随机顺序仍待客户端逐项核实。'
RULE_PENDING={cid:RULE_NOTE for cid in COUNTS}
RULE_PENDING['TIME_038']+='当前固定客户端卡文为回溯三次，按快照执行；与早期34.0改为两次的补丁差异待核实。'
RULE_PENDING['END_036']='保留结果按现时状态顺序执行，每个回溯增加一次效果；不重复支付、召唤本体或记录手动出牌。发现仅职业牌。暂按出牌时锁定光环、多个米罗克不叠加、基础过载仅一次；光环中途离场、与双战吼／重复施法叠加、过载次数及自动施法不增强的边界仍待客户端核实。'
