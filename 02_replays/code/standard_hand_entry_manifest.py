"""Hand-entry component; source exclusion remains explicitly provisional."""
HALVES={'BE_997':('hand_entry','')}
NEW=set(HALVES)|{'JAIL_205'}
LIMITED=set(HALVES)
POOL_SPECS={'BE_997':[('spell',None,None)]}
RULE_LIMITATION='抽牌、生成、回手与交换入手已接入；满手未入手不触发，手牌内变形不计新增。暂按排除同一来源实体、双方分别抽选法术处理；多个熊猫人／拉夏间互相触发及细分触发顺序仍待实战核实。'
RAT_LIMITATION='仅偷取本回合实际进入对手手牌且仍在手牌中的原实体，保留拼装配方与附魔；满手会移除剩余被偷卡。满手移除暂按原持有者弃牌结算，与熊猫人连锁时暂按单次快照依次偷取，归属与细分触发顺序待实机核实。'
