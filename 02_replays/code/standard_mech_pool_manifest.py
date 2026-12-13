"""Standard low-cost Mechs; GVG_079 is a mechanism-only Tankgineer dependency."""
HALVES={'BE_900':('death','taunt')}
NEW={'BE_900','JAIL_456','JAIL_460','JAIL_502','JAIL_882','TIME_015','TIME_017','TIME_060','TLC_224'}
TOKENS={'GVG_079'}
LIMITED={'BE_900','JAIL_460'}
POOL_SPECS={'BE_900':[('budget_mechanical',None,4)],'JAIL_460':[('weapon',None,None)]}
RULE_PENDING={
 'BE_900':'逐次按剩余预算抽取已实现标准机械，合计最多 4 费；当前标准候选无零费牌。逐卡等概率抽样尚待实战分布核实；候选自身含受限效果。',
 'JAIL_882':'复制当前牌库全部法术、保留附魔并遵守牌库上限；复制牌随机插入、原牌相对顺序保留，插入位置规则尚待实战核实。',
}
