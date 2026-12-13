"""Deck-top execution and private inspection; no nonstandard deck additions."""
HALVES={'EDR_031':('end','')}
NEW={'EDR_031','TLC_521','CAP_403','CORE_ETC_111','END_035'}
LIMITED={'CORE_ETC_111'}
POOL_SPECS={'CORE_ETC_111':[('spell',None,None)]}
RULE_PENDING={'EDR_031':'依次读取当前牌库顶，免费召唤／施法／装备／替换英雄，不触发随从战吼或手动出牌事件；效果中途换控制者后继续读取新控制者牌库。满场、重复奥秘、法术无合法目标时暂保留顶牌，后续尝试仍遇到该牌；这些阻塞边界与精确站位待实机核实。'}
