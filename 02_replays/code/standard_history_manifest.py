"""Explicit historical resources; none of these IDs grant deck permission."""
# Actual rotated expansion/Legacy sets in the pinned 254477 snapshot. Excludes
# skins, Classic-format copies, archived Core, current Core/expansions and EVENT.
WILD_SETS={3,12,13,14,15,20,21,23,25,27,1001,1004,1125,1127,1129,1130,1158,
 1347,1403,1414,1443,1463,1466,1525,1578,1626,1635,1658,1691,1776,1809,1858,
 1869,1892,1897,1898,1905,1935}
NEW={'TIME_013','TIME_040','TIME_444'}
HALVES={'TIME_013':('spell_after','elusive'),'TIME_040':('death',''),'TIME_444':('death','')}
POOL_SPECS={'TIME_013':[('past_nature','SHAMAN',None)],'TIME_040':[('past_five',None,None)],'TIME_444':[('past_demon',None,None)]}
# Reviewed individual original printings, not a prefix-based auto-enable.
ALIASES={cid:'CORE_'+cid for cid in ('AT_037','BAR_313','BOT_576','BT_156','BT_351','BT_493',
 'BT_510','CS2_009','CS2_074','EX1_028','EX1_154','EX1_169','EX1_238','EX1_246','EX1_250',
 'EX1_259','EX1_310','EX1_319','GIL_623','KAR_061','LOOT_013','LOOT_368','SW_068',
 'TTN_843','TTN_866','ULD_165','YOD_026')}
REUSED={'BRM_006','FP1_022','EX1_301','EX1_313','AT_026','BOT_224','BOT_443','CFM_751',
 'CS2_039','CS2_041','CS2_045','EX1_245','EX1_248','EX1_251','GVG_038','GIL_600','OG_206'}
NATIVE={'AT_020','AT_101','BOT_050','CFM_039','CFM_666','CS1_069','CS2_065','CS2_187',
 'DAL_085','DMF_114','DMF_532','FP1_008','GIL_527','GIL_545','GIL_562','GIL_681',
 'GVG_018','GVG_070','ICC_032','ICC_905','LOOT_315','NX2_050','OG_145','SCH_145',
 'ULD_274','ULD_450','WON_365'}
NATURE_REUSED={'AT_051','BOT_093','BOT_246','BOT_451','DRG_215','OG_023','ULD_171','YOD_041'}
REUSED|=NATURE_REUSED
PROJECT={'AT_048','WON_320','DRG_219','ULD_181','SCH_427','SCH_535','UNG_817',
 'YOP_023','DMF_702','ETC_356','TID_005','TOY_508','TSC_923','TTN_722','WW_090',
 'BT_101','UNG_956','FP1_025','WON_335'}
NATURE_GENERATORS={'BOT_245','BT_100','CFM_696','DAL_071','GIL_586','KAR_073',
 'OG_027','REV_924','TOY_506','TTN_317','VAC_329','WW_080','YOD_020'}
PROJECT|=NATURE_GENERATORS
NATURE_REPEAT={'DAL_009','DAL_432','LOOT_373','LOOT_504','SCH_612'}
PROJECT|=NATURE_REPEAT
# Internal-resource limits must not inflate standard-card coverage/counts.
RESOURCE_LIMITED=set(NATURE_GENERATORS)|{'LOOT_504'}
EVOLVE_CARDS={'CFM_696','DAL_071','OG_027','REV_924','YOD_020','LOOT_504'}
RESOURCE_RULES={cid:'进化遵循官方 32.2 规则；非标准目标所在费用没有任何合法标准候选时暂保留原随从，此边界待客户端核实。' for cid in EVOLVE_CARDS}
RESOURCE_RULES['TTN_317']='本回合使用获得的牌后追加一次发现；反制时仍算使用、精确复制继承标记，以及与其他使用后触发的先后顺序尚待实机核实。无本职业自然法术时的职业回退尚未接入。'
RESOURCE_RULES['LOOT_373']='正常治疗逐点分配给受伤友方角色；治疗转伤害时暂按所有友方角色抽选，此交互尚待客户端核实。'
RESOURCE_RULES['DAL_432']='重复副本可减到 0 费；自动施放是否生成重复副本、在对手回合生成后的过期时点，尚待客户端核实。当前暂在施法后生成，并在当前回合结束移除。'
RESOURCE_RULES['LOOT_504']+='同一法术重复施放时暂沿用原目标；首发变形移除原实体后，后续施放不改选新实体，此边界待客户端核实。'
RESOURCE_RULES['SCH_612']='两项抉择各自的召唤及过载已实现；同时获得两项抉择时，暂按普通四个后突袭四个的顺序处理，满场截断及顺序尚待客户端核实。'
DEPENDENCIES={
 'BOT_245':[('legendary',None,None,'board')],
 'BT_100':[('cost_minion',None,3,'board')],
 'GIL_586':[('elemental',None,None,'hand')],
 'KAR_073':[('cost_minion',None,1,'board')],
 'TOY_506':[(pool,None,3,'board') for pool in ('cost_beast','cost_dragon','cost_elemental','cost_murloc')],
 'TTN_317':[('nature','SHAMAN',None,'hand')],
 'VAC_329':[('naga',None,None,'hand'),('spell',None,None,'hand')],
 'WW_080':[('spell','SHAMAN',None,'hand')],
}
INTERNAL=set(ALIASES)|REUSED|NATIVE|PROJECT
TOKENS=INTERNAL|{'BRM_006t','BOT_443e','CS2_041e','CS2_045e','EX1_tk11',
 'BOT_102t','YOD_041t','DRG_215e','OG_023t','ULD_171e','DMF_702e','TSC_923e',
 'TID_005t','WW_090t','BT_101e','UNG_956e','hexfrog','TTN_833t','GIL_586e','TTN_317e',
 'GIL_000','SCH_612a','SCH_612b','SCH_612t'}
RULE_NOTE='历史池按固定快照的退环境扩展、传承和恶魔猎手初始系列筛选；核心／历史核心副本、经典模式副本、活动牌排除。重印去重、活动牌例外和历史池边界尚待客户端核实；候选不会因此开放标准组牌。'
RULE_PENDING={cid:RULE_NOTE for cid in NEW}
RULE_PENDING['TIME_013']+='发现按实际英雄职业筛选；目前每张手动使用的法术触发一次。按用户暂定规则，其他效果自动施法不触发；此项尚待客户端核实。重复施法是否额外触发及发现时机仍待核实。'
