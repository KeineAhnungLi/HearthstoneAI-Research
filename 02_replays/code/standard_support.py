"""Explicitly enabled, regression-tested first batch. Never auto-enable by prefix."""
PIN='47a2572a000db66645bb74a425a090d51f1004fa'
NATIVE=['CORE_CS2_179','CORE_EX1_010','CORE_EX1_028','CORE_GVG_085','CORE_LOOT_137','Core_CS2_200']
REUSED=['CORE_CS2_023','CORE_CS2_024','CORE_CS2_028','CORE_CS2_029','CORE_AT_064','CORE_CS2_108','CORE_EX1_391','CORE_EX1_606','CORE_CS2_189','CORE_EX1_011','CORE_EX1_096','CORE_LOOT_413','CORE_ULD_191','CORE_ULD_271','CORE_UNG_205','CORE_EX1_012']
ADAPTED=['CORE_CS2_032','CORE_UNG_848']
FIRST_BATCH=set(NATIVE+REUSED+ADAPTED)
CLASS_CARDS={
 'DRUID':['CORE_EX1_169','CORE_CS2_009'],
 'HUNTER':['CORE_DS1_185','CORE_BRM_013'],
 'PALADIN':['CORE_ICC_038','CORE_CS2_093','CORE_CS2_094','CORE_TRL_307'],
 'PRIEST':['CORE_AT_055','CORE_CS1_130','CORE_CS2_004'],
 'ROGUE':['CORE_CS2_072','CORE_EX1_129','CORE_EX1_278','CORE_CS2_076'],
 'SHAMAN':['CORE_EX1_238','CORE_AT_052'],
 'WARLOCK':['CORE_CS2_062','CORE_ICC_055','CORE_EX1_302','CORE_EX1_309'],
 'DEMONHUNTER':['CORE_BT_035','CORE_BT_921'],
 'DEATHKNIGHT':['CORE_RLK_087','CORE_RLK_062']}
SECOND_BATCH={c for group in CLASS_CARDS.values() for c in group}
NEW_SCRIPTS=['CORE_RLK_087','CORE_RLK_062']
NATIVE+=['CORE_ICC_038','CORE_AT_052','CORE_BT_921']
ADAPTED+=['CORE_CS2_009','CORE_CS2_004','CORE_ICC_055']
REUSED+=sorted(SECOND_BATCH-set(NATIVE+ADAPTED+NEW_SCRIPTS))
import standard_batch3 as batch3
NATIVE+=batch3.NATIVE
REUSED+=batch3.REUSED
ADAPTED+=batch3.ADAPTED
NEW_SCRIPTS+=batch3.NEW
import standard_batch4 as batch4
REUSED+=batch4.REUSED
ADAPTED+=batch4.ADAPTED
NEW_SCRIPTS+=batch4.NEW
import standard_batch5 as batch5
NATIVE+=batch5.NATIVE
REUSED+=batch5.REUSED
ADAPTED+=batch5.ADAPTED
NEW_SCRIPTS+=batch5.NEW
import standard_batch6 as batch6
ADAPTED+=batch6.ADAPTED
NEW_SCRIPTS+=batch6.NEW
LIMITED=set(batch3.LIMITED+batch4.LIMITED+batch6.LIMITED)
NEW_SCRIPTS+=['BE_204','BE_004']
LIMITED.add('BE_004')
import standard_batch8 as batch8
NATIVE+=batch8.NATIVE
REUSED+=batch8.REUSED
NEW_SCRIPTS+=batch8.NEW
import standard_batch12 as batch12
NEW_SCRIPTS+=sorted(batch12.NEW)
from standard_fixed_pools_manifest import NEW as FIXED_CARDS,TOKENS as FIXED_TOKENS
NEW_SCRIPTS+=sorted(FIXED_CARDS)
from standard_dormant_manifest import NEW as DORMANT_CARDS,TOKENS as DORMANT_TOKENS
NEW_SCRIPTS+=sorted(DORMANT_CARDS)
import standard_batch15 as batch15
NEW_SCRIPTS+=sorted(batch15.NEW)
REUSED+=sorted(batch15.REUSED)
import standard_batch16 as batch16
NEW_SCRIPTS+=sorted(batch16.NEW)
LIMITED.update(batch16.LIMITED)
from standard_auras_manifest import NEW as AURA_CARDS,TOKENS as AURA_TOKENS
NEW_SCRIPTS+=sorted(AURA_CARDS)
from standard_batch17 import NEW as BATCH17
NEW_SCRIPTS+=sorted(BATCH17)
from standard_darkgift_manifest import NEW as GIFT_CARDS,LIMITED as GIFT_LIMITED
NEW_SCRIPTS+=sorted(GIFT_CARDS)
LIMITED.update(GIFT_LIMITED)
from standard_void_soul_manifest import NEW as SOUL_CARDS,LIMITED as SOUL_LIMITED,ADAPTED as SOUL_ADAPTED
NEW_SCRIPTS+=sorted(SOUL_CARDS)
ADAPTED+=sorted(SOUL_ADAPTED)
LIMITED.update(SOUL_LIMITED)
from standard_hand_copy_manifest import NEW as HAND_COPY_CARDS
NEW_SCRIPTS+=sorted(HAND_COPY_CARDS)
from standard_demon_finish_manifest import NEW as DEMON_FINISH_CARDS
NEW_SCRIPTS+=sorted(DEMON_FINISH_CARDS)
from standard_repeat_spell_manifest import NEW as REPEAT_CARDS,LIMITED as REPEAT_LIMITED,RULE_LIMITATION
NEW_SCRIPTS+=sorted(REPEAT_CARDS)
LIMITED.update(REPEAT_LIMITED)
from standard_second_power_manifest import NEW as SECOND_POWER_CARDS,TOKENS as SECOND_POWER_TOKENS
NEW_SCRIPTS+=sorted(SECOND_POWER_CARDS)
from standard_colossal_manifest import NEW as COLOSSAL_CARDS,TOKENS as COLOSSAL_TOKENS,LIMITED as COLOSSAL_LIMITED,RULE_LIMITATION as COLOSSAL_RULE_LIMITATION
NEW_SCRIPTS+=sorted(COLOSSAL_CARDS)
LIMITED.update(COLOSSAL_LIMITED)
from standard_fire_batch_manifest import NEW as FIRE_CARDS,TOKENS as FIRE_TOKENS,LIMITED as FIRE_LIMITED
NEW_SCRIPTS+=sorted(FIRE_CARDS)
LIMITED.update(FIRE_LIMITED)
from standard_mech_pool_manifest import NEW as MECH_CARDS,TOKENS as MECH_TOKENS,LIMITED as MECH_LIMITED,RULE_PENDING as MECH_RULE_PENDING
NEW_SCRIPTS+=sorted(MECH_CARDS)
LIMITED.update(MECH_LIMITED)
from standard_weapons_manifest import NEW as WEAPON_CARDS,REUSED as WEAPON_REUSED,NATIVE as WEAPON_NATIVE,TOKENS as WEAPON_TOKENS
NEW_SCRIPTS+=sorted(WEAPON_CARDS)
REUSED+=sorted(WEAPON_REUSED)
NATIVE+=sorted(WEAPON_NATIVE)
RULE_PENDING={cid:RULE_LIMITATION for cid in REPEAT_CARDS}
RULE_PENDING.update(MECH_RULE_PENDING)
from standard_hand_entry_manifest import NEW as HAND_ENTRY_CARDS,LIMITED as HAND_ENTRY_LIMITED,RULE_LIMITATION as HAND_ENTRY_RULE_LIMITATION,RAT_LIMITATION
NEW_SCRIPTS+=sorted(HAND_ENTRY_CARDS)
LIMITED.update(HAND_ENTRY_LIMITED)
RULE_PENDING['BE_997']=HAND_ENTRY_RULE_LIMITATION
RULE_PENDING['JAIL_205']=RAT_LIMITATION
from standard_illusion_tribes_manifest import RULE_PENDING as ILLUSION_TRIBE_RULES
RULE_PENDING.update(ILLUSION_TRIBE_RULES)
from standard_topdeck_manifest import NEW as TOPDECK_CARDS,LIMITED as TOPDECK_LIMITED,RULE_PENDING as TOPDECK_RULES
NEW_SCRIPTS+=sorted(TOPDECK_CARDS)
LIMITED.update(TOPDECK_LIMITED)
RULE_PENDING.update(TOPDECK_RULES)
from standard_rewind_manifest import NEW as REWIND_CARDS,LIMITED as REWIND_LIMITED,RULE_PENDING as REWIND_RULES,TOKENS as REWIND_TOKENS
NEW_SCRIPTS+=sorted(REWIND_CARDS)
LIMITED.update(REWIND_LIMITED)
RULE_PENDING.update(REWIND_RULES)
from standard_history_manifest import NEW as HISTORY_CARDS,TOKENS as HISTORY_TOKENS,RULE_PENDING as HISTORY_RULES
NEW_SCRIPTS+=sorted(HISTORY_CARDS)
LIMITED.update(HISTORY_CARDS)
RULE_PENDING.update(HISTORY_RULES)
RULE_PENDING.update({cid:COLOSSAL_RULE_LIMITATION for cid in COLOSSAL_CARDS})
RULE_PENDING['JAIL_446']='第二英雄技能、残骸支付与独立回合次数已实现；重复战吼暂按替换并刷新第二技能处理，等待实战视频验证。'
from standard_kindred_manifest import ALL as KINDRED_CARDS,TOKENS as KINDRED_TOKENS
NEW_SCRIPTS+=sorted(KINDRED_CARDS)
from standard_assemble_manifest import SOURCES as ASSEMBLE_SOURCES,NEW_CARDS as ASSEMBLE_CARDS,TOKENS as ASSEMBLE_TOKENS
NEW_SCRIPTS+=sorted(ASSEMBLE_SOURCES|ASSEMBLE_CARDS)
from standard_assemble_expansion_manifest import RESURRECTION_CARDS
NEW_SCRIPTS+=sorted(RESURRECTION_CARDS)
LIMITED.update(ASSEMBLE_SOURCES)
from standard_assemble_generation_manifest import LIMITED as GENERATION_LIMITED
LIMITED.update(GENERATION_LIMITED)
NEW_SCRIPTS+=['CORE_GIL_531','EDR_856','EDR_524','EDR_493']
LIMITED.add('EDR_493')
RULE_PENDING['EDR_524']='同身份手牌匹配、仅洗回对手一张原牌及附魔重置已实现；多候选暂按实体等概率选择，拼装按相同配方匹配，满牌库暂不移动，以上边界待客户端核实。'
RULE_PENDING['EDR_493']='手牌随从逐张变形、原位置和私密性已实现；暂保留变形前当前攻击/生命上限/费用，移除原关键词与其他附魔，手牌增益、动态减费和变形替换交互待客户端核实。'
LIMITED.add('CORE_GIL_531')
RULE_PENDING['EDR_856']='牌库原牌发现与赠礼已实现；同名但附魔不同的多份牌暂按同一候选身份去重，具体副本抽样权重待实测；选择时满手暂按销毁选中原牌处理，待客户端核实。'
NEW_SCRIPTS+=['JAIL_398']
RULE_PENDING['JAIL_398']='战场亡语、手牌/牌库弃置、爆牌及明确摧毁已接入；普通移区不触发，不计入战场死亡/复活/残骸。复制取得该亡语、区域外亡语倍增和多个区域外死亡的细分顺序仍待实机核实。'
SUPPORTED=set(NATIVE+REUSED+ADAPTED+NEW_SCRIPTS)
HEROES={k:(name,'HERO_%02d'%n) for k,name,n in [('MAGE','法师',8),('WARRIOR','战士',1),('DRUID','德鲁伊',6),('HUNTER','猎人',5),('PALADIN','圣骑士',4),('PRIEST','牧师',9),('ROGUE','潜行者',3),('SHAMAN','萨满祭司',2),('WARLOCK','术士',7),('DEMONHUNTER','恶魔猎手',10),('DEATHKNIGHT','死亡骑士',11)]}
# Starter neutral fillers are explicit: native keyword support is not a class filter.
NEUTRALS=['CORE_CS2_179','CORE_EX1_010','CORE_EX1_028','CORE_GVG_085','CORE_LOOT_137','Core_CS2_200']+['CORE_CS2_189','CORE_EX1_011','CORE_EX1_096','CORE_LOOT_413','CORE_ULD_191','CORE_ULD_271','CORE_UNG_205','CORE_UNG_848']
DEFAULTS={
 'MAGE':['CORE_CS2_023','CORE_CS2_024','CORE_CS2_028','CORE_CS2_029','CORE_CS2_032']+NEUTRALS[:10],
 'WARRIOR':['CORE_AT_064','CORE_CS2_108','CORE_EX1_391','CORE_EX1_606']+NEUTRALS[:11]}

for hero,group in CLASS_CARDS.items():DEFAULTS[hero]=group+NEUTRALS[:15-len(group)]
for hero,extra in batch3.EXAMPLES.items():DEFAULTS[hero]=list(dict.fromkeys(extra+DEFAULTS[hero]))[:15]
for hero,extra in batch4.EXAMPLES.items():DEFAULTS[hero]=list(dict.fromkeys(extra+DEFAULTS[hero]))[:15]
for hero,extra in batch5.EXAMPLES.items():DEFAULTS[hero]=list(dict.fromkeys(extra+DEFAULTS[hero]))[:15]
CTHUN_TOKENS={'BE_013t1','BE_013t2','BE_013t3','BE_013t4','BE_013t5','BE_013t2e1'}
AUXILIARY=KINDRED_TOKENS|batch8.TOKENS|CTHUN_TOKENS|batch6.TOKENS|batch5.TOKENS|batch4.TOKENS|batch3.TOKENS|{v[1] for v in HEROES.values()}|{v[1]+'bp' for v in HEROES.values()}|{'HERO_11bpt','CS2_058','CS2_058e','CS2_009e'}
AUXILIARY|=ASSEMBLE_TOKENS|{'EX1_110t','EX1_131t'}
AUXILIARY.add('BE_004p')
AUXILIARY|=batch12.TOKENS
AUXILIARY|=FIXED_TOKENS
AUXILIARY|=DORMANT_TOKENS
AUXILIARY|=batch15.TOKENS
AUXILIARY|=AURA_TOKENS
from standard_darkgift_manifest import TOKENS as DARKGIFT_TOKENS
AUXILIARY|=DARKGIFT_TOKENS
from standard_void_soul_manifest import TOKENS as SOUL_TOKENS
AUXILIARY|=SOUL_TOKENS
AUXILIARY|=SECOND_POWER_TOKENS
AUXILIARY|=COLOSSAL_TOKENS
AUXILIARY|=FIRE_TOKENS
AUXILIARY|=MECH_TOKENS
AUXILIARY|=WEAPON_TOKENS
AUXILIARY|=REWIND_TOKENS
AUXILIARY|=HISTORY_TOKENS

def annotation(cid,previous=None):
 result=_legacy_annotation(cid,previous)
 import os
 if os.environ.get('HEARTHSTONE_RULE_CLASSES')=='1':
  from card_rules.local import MIGRATED
  if cid in MIGRATED:
   result.update(architecture='rule_class',playtestPending=True,verifiedPlayable=False,
                 verification='新架构迁移：仅语法和启动检查；本次未跑对局回归，待用户试玩。旧脚本验证不作为新后端的实测结论。')
   result['limitations']=[*result.get('limitations',[]),'已切换新架构，迁移后的对局表现待试玩。']
 return result


def _legacy_annotation(cid,previous=None):
 old=dict(previous or {})
 from standard_history_manifest import INTERNAL as HISTORY_INTERNAL,ALIASES as HISTORY_ALIASES,REUSED as HISTORY_REUSED,PROJECT as HISTORY_PROJECT
 from standard_history_manifest import RESOURCE_LIMITED,RESOURCE_RULES
 if cid in SUPPORTED or cid in HISTORY_INTERNAL:old.pop('reason',None)
 if cid in HISTORY_INTERNAL:
  parent=annotation(HISTORY_ALIASES[cid]) if cid in HISTORY_ALIASES else {}
  return {**old,'status':'mechanism_only','verifiedPlayable':True,'deckLegal':False,
   'implementation':'adapted_existing_script' if parent else 'reused_fireplace' if cid in HISTORY_REUSED else 'new_project_script' if cid in HISTORY_PROJECT else 'engine_keyword',
   'sourceImplementation':parent.get('implementation'),
   'sourceCommit':parent.get('sourceCommit') if parent else PIN if cid in HISTORY_REUSED else None,
   'sourceCardId':HISTORY_ALIASES.get(cid,cid),'fidelity':'limited_pool' if cid in RESOURCE_LIMITED else 'limited_rules' if cid in RESOURCE_RULES else parent.get('fidelity','primary_effect_verified'),
   'limitations':['仅可由原机制获取并在对局中使用；不可用于标准组牌。历史候选池范围仍有待核实边界。']+parent.get('limitations',[])+(['后续普通发现／随机生成仅使用已实现的标准候选；完整标准候选尚未全部实现。'] if cid in RESOURCE_LIMITED else [])+([RESOURCE_RULES[cid]] if cid in RESOURCE_RULES else []),
   'verification':'test_standard_history.py / test_history_nature.py / test_history_generation.py / test_history_repeat.py 与对应标准版本效果回归；不承诺穷举所有交互'}
 if cid not in SUPPORTED:
  return {**old,'status':'not_implemented','verifiedPlayable':False,'reason':batch6.PENDING.get(cid,'尚未完成当前版本效果和交互适配')}
 return {**old,'status':'supported','verifiedPlayable':True,'implementation':'project_script' if cid in NEW_SCRIPTS else 'engine_keyword' if cid in NATIVE else 'adapted_fireplace' if cid in ADAPTED else 'reused_fireplace',
 'fidelity':'limited_pool' if cid in LIMITED else 'limited_rules' if cid in RULE_PENDING else 'primary_effect_verified','limitations':(['历史候选池受限：只接入逐张核实的历史资源，完整历史池尚未实现；这些资源不能用于标准组牌。'] if cid in HISTORY_CARDS else ['11 张标准职业回溯牌均已接入；部分候选自身仍有生成池和规则限制，池未完全闭合。'] if cid=='END_036' else ['16 张标准回溯牌候选均已接入；其中部分候选自身仍有发现／生成池和待核实规则，池未完全闭合。'] if cid=='TIME_035' else ['23 张标准机械候选均已接入；部分候选自身仍有发现／生成池限制，池未完全闭合。'] if cid=='BE_900' else ['拉夏独立受限池：按所提供试玩服视频接入 14 种，其中 2 种另有开发者确认；正式服完整池与权重未核实。立即替换为被动技能，一次圣盾与扰魔已实现。'] if cid=='BE_004' else ['拼装仅使用已实现组件；已按用户提供试玩服视频接入主体／组件资格和明确互斥，新组合待试玩。包含机制所需非标准组件，不开放非标准组牌；正式服完整池及权重未确认。所列 7 张复活卡已支持配方继承；拉夏另有独立受限池。'] if cid in ASSEMBLE_SOURCES else ['发现／随机生成仅从已实现的合法标准候选中抽选，标准候选尚未全部实现'] if cid in LIMITED else [])+([RULE_PENDING[cid]] if cid in RULE_PENDING else []),
 'sourceCommit':None if cid in NEW_SCRIPTS else PIN,'sourceCardId':None if cid in NEW_SCRIPTS else batch6.SOURCE.get(cid,(cid[5:] if cid.upper().startswith('CORE_') else cid)),'verification':'test_standard_effects.py / test_standard_classes.py / test_standard_mechanics.py / test_standard_secrets.py / test_standard_candidates.py / test_standard_taunts.py / test_standard_cthun.py / test_standard_foundations.py / test_standard_kindred.py / test_standard_assemble.py / test_assemble_expansion.py / test_assemble_advanced.py / test_choice_continuations.py / test_standard_rajh.py / test_assemble_stateful.py / test_assemble_combat.py / test_assemble_generation.py / test_assemble_delayed.py / test_standard_temporary.py / test_candidates12.py / test_standard_mana.py / test_fixed_pools.py / test_standard_dormant.py / test_standard_autocast.py / test_standard_heroes.py / test_candidates15.py / test_candidates16.py / test_standard_auras.py / test_mega_windfury.py / test_darkgift_foundation.py / test_darkgift_sources.py / test_standard_wallow.py / test_standard_void_soul.py / test_standard_hand_copy.py / test_standard_repeat_spell.py / test_standard_demon_finish.py / test_standard_second_power.py / test_standard_colossal.py / test_standard_fire_batch.py / test_standard_mech_pool.py / test_standard_weapons.py / test_standard_hand_entry.py / test_standard_illusion_tribes.py / test_standard_topdeck.py / test_standard_rewind.py / test_standard_morchie.py / test_standard_history.py / test_pool_closure.py：主效果回归；不承诺穷举所有组合'}

def install(db):
 from fireplace.cards import get_script_definition
 from fireplace.cards.utils import Hit,ENEMY_MINIONS,ALL_MINIONS,SELF
 class Flamestrike:play=Hit(ENEMY_MINIONS,5)
 class PrimordialDrake:play=Hit(ALL_MINIONS-SELF,2)
 from hearthstone import cardxml
 from pathlib import Path
 modern,_=cardxml.load(path=str(Path(__file__).parent/'data/standard-carddefs.xml'),locale='zhCN')
 from hearthstone.enums import CardType,GameTag
 # Modern client stores weapon durability under HEALTH; old engine expects DURABILITY.
 for card in modern.values():
  if card.tags.get(GameTag.ELUSIVE):
   card.tags[GameTag.CANT_BE_TARGETED_BY_SPELLS]=True
   card.tags[GameTag.CANT_BE_TARGETED_BY_HERO_POWERS]=True
  if card.type==CardType.WEAPON and GameTag.DURABILITY not in card.tags:
   card.tags[GameTag.DURABILITY]=card.tags.pop(GameTag.HEALTH)
 from standard_effects import CUSTOM
 from standard_choices import CUSTOM as CHOICE_CUSTOM
 from standard_secrets import CUSTOM as SECRET_CUSTOM
 from standard_candidates import CUSTOM as CANDIDATE_CUSTOM, ENCHANTS
 from standard_taunts import CUSTOM as TAUNT_CUSTOM, ENCHANTS as TAUNT_ENCHANTS
 ENCHANTS={**ENCHANTS,**TAUNT_ENCHANTS}
 from standard_cthun import CUSTOM as CTHUN_CUSTOM
 from standard_foundations import CUSTOM as FOUNDATION_CUSTOM, ENCHANTS as FOUNDATION_ENCHANTS
 from standard_kindred import CUSTOM as KINDRED_CUSTOM, ENCHANTS as KINDRED_ENCHANTS
 from standard_assemble import CUSTOM as ASSEMBLE_CUSTOM, ENCHANTS as ASSEMBLE_ENCHANTS
 from standard_resurrection import CUSTOM as RESURRECTION_CUSTOM
 from standard_rajh import CUSTOM as RAJH_CUSTOM
 from standard_candidates12 import CUSTOM as CANDIDATES12,ENCHANTS as CANDIDATES12_ENCHANTS
 from standard_temporary import CUSTOM as TEMPORARY_CUSTOM,ENCHANTS as TEMPORARY_ENCHANTS
 ENCHANTS={**ENCHANTS,**FOUNDATION_ENCHANTS,**KINDRED_ENCHANTS,**ASSEMBLE_ENCHANTS}
 CUSTOM={**CUSTOM,**CHOICE_CUSTOM,**SECRET_CUSTOM,**CANDIDATE_CUSTOM,**TAUNT_CUSTOM,**CTHUN_CUSTOM,**FOUNDATION_CUSTOM,**KINDRED_CUSTOM,**ASSEMBLE_CUSTOM}
 CUSTOM.update(RESURRECTION_CUSTOM)
 CUSTOM.update(RAJH_CUSTOM)
 CUSTOM.update(CANDIDATES12);ENCHANTS.update(CANDIDATES12_ENCHANTS)
 CUSTOM.update(TEMPORARY_CUSTOM);ENCHANTS.update(TEMPORARY_ENCHANTS)
 from standard_fixed_pools import CUSTOM as FIXED_CUSTOM
 CUSTOM.update(FIXED_CUSTOM)
 from standard_dormant import CUSTOM as DORMANT_CUSTOM
 CUSTOM.update(DORMANT_CUSTOM)
 from fireplace.cards.classic.rogue import EX1_129 as FanOfKnives
 CUSTOM['EX1_129']=FanOfKnives
 from fireplace.cards.classic.warlock import EX1_tk33 as Inferno
 CUSTOM['EX1_tk33']=Inferno
 from fireplace.cards.utils import Summon,CONTROLLER
 class ModernJaraxxus:play=Summon(CONTROLLER,'EX1_323w')
 # Only the donor halves use the minion compiler's keyword reset tags.
 CUSTOM['CORE_EX1_323']=ModernJaraxxus
 from standard_candidates15 import CUSTOM as CANDIDATES15,ENCHANTS as CANDIDATES15_ENCHANTS
 CUSTOM.update(CANDIDATES15);ENCHANTS.update(CANDIDATES15_ENCHANTS)
 from standard_candidates16 import CUSTOM as CANDIDATES16,ENCHANTS as CANDIDATES16_ENCHANTS
 CUSTOM.update(CANDIDATES16);ENCHANTS.update(CANDIDATES16_ENCHANTS)
 from standard_auras import CUSTOM as AURAS,ENCHANTS as AURA_ENCHANTS
 CUSTOM.update(AURAS);ENCHANTS.update(AURA_ENCHANTS)
 from standard_candidates17 import CUSTOM as CANDIDATES17,ENCHANTS as CANDIDATES17_ENCHANTS
 CUSTOM.update(CANDIDATES17);ENCHANTS.update(CANDIDATES17_ENCHANTS)
 from standard_darkgift import ENCHANTS as DARKGIFT_ENCHANTS
 ENCHANTS.update(DARKGIFT_ENCHANTS);CUSTOM.update(DARKGIFT_ENCHANTS)
 from standard_darkgift_sources import CUSTOM as GIFT_SOURCES,ENCHANTS as GIFT_ENCHANTS
 CUSTOM.update(GIFT_SOURCES);ENCHANTS.update(GIFT_ENCHANTS)
 from standard_void_soul import CUSTOM as SOUL_CUSTOM
 CUSTOM.update(SOUL_CUSTOM)
 from standard_hand_copy import CUSTOM as HAND_COPY_CUSTOM,ENCHANTS as HAND_COPY_ENCHANTS
 CUSTOM.update(HAND_COPY_CUSTOM);ENCHANTS.update(HAND_COPY_ENCHANTS)
 from standard_repeat_spell import ENCHANTS as REPEAT_ENCHANTS
 ENCHANTS.update(REPEAT_ENCHANTS)
 from standard_demon_finish import CUSTOM as DEMON_FINISH_CUSTOM,ENCHANTS as DEMON_FINISH_ENCHANTS
 CUSTOM.update(DEMON_FINISH_CUSTOM);ENCHANTS.update(DEMON_FINISH_ENCHANTS)
 from standard_second_power import CUSTOM as SECOND_POWER_CUSTOM
 CUSTOM.update(SECOND_POWER_CUSTOM)
 from standard_colossal import CUSTOM as COLOSSAL_CUSTOM
 CUSTOM.update(COLOSSAL_CUSTOM)
 from standard_fire_batch import CUSTOM as FIRE_CUSTOM
 CUSTOM.update(FIRE_CUSTOM)
 from standard_mech_pool import CUSTOM as MECH_CUSTOM,ENCHANTS as MECH_ENCHANTS
 from standard_pool_closure import CUSTOM as POOL_CLOSURE_CUSTOM,ENCHANTS as POOL_CLOSURE_ENCHANTS
 CUSTOM.update(POOL_CLOSURE_CUSTOM);ENCHANTS.update(POOL_CLOSURE_ENCHANTS)
 from standard_offboard import CUSTOM as OFFBOARD_CUSTOM
 CUSTOM.update(OFFBOARD_CUSTOM)
 CUSTOM.update(MECH_CUSTOM);ENCHANTS.update(MECH_ENCHANTS)
 from standard_weapons import CUSTOM as WEAPON_CUSTOM,ENCHANTS as WEAPON_ENCHANTS
 CUSTOM.update(WEAPON_CUSTOM);ENCHANTS.update(WEAPON_ENCHANTS)
 from standard_hand_entry import CUSTOM as HAND_ENTRY_CUSTOM
 CUSTOM.update(HAND_ENTRY_CUSTOM)
 from standard_illusion_tribes import ENCHANTS as ILLUSION_TRIBE_ENCHANTS
 ENCHANTS.update(ILLUSION_TRIBE_ENCHANTS);CUSTOM.update(ILLUSION_TRIBE_ENCHANTS)
 from standard_topdeck import CUSTOM as TOPDECK_CUSTOM
 CUSTOM.update(TOPDECK_CUSTOM)
 from standard_rewind_cards import CUSTOM as REWIND_CUSTOM,ENCHANTS as REWIND_ENCHANTS
 CUSTOM.update(REWIND_CUSTOM);CUSTOM.update(REWIND_ENCHANTS);ENCHANTS.update(REWIND_ENCHANTS)
 from standard_history import CUSTOM as HISTORY_CUSTOM
 CUSTOM.update(HISTORY_CUSTOM)
 from standard_history_repeat import ENCHANTS as HISTORY_REPEAT_ENCHANTS
 ENCHANTS.update(HISTORY_REPEAT_ENCHANTS)
 import copy
 enchant=copy.deepcopy(modern['CS2_009e'])
 enchant.id=enchant.card_id='LOCAL_TAUNT_DISCOVERY'
 enchant.strings[GameTag.CARDNAME]={'zhCN':'盛气凌人','enUS':'Discovery bonus'}
 enchant.strings[GameTag.CARDTEXT]={'zhCN':'+1/+2。','enUS':'+1/+2.'}
 db[enchant.id]=db.merge(enchant.id,enchant,CUSTOM[enchant.id])
 for cid,script in ENCHANTS.items():
  local=copy.deepcopy(modern['CS2_009e']);local.id=local.card_id=cid
  local.strings[GameTag.CARDNAME]={'zhCN':'卡牌效果','enUS':'Card effect'}
  local.strings[GameTag.CARDTEXT]={'zhCN':'','enUS':''}
  db[cid]=db.merge(cid,local,script)
 for cid in AUXILIARY:
  card=modern[cid]
  db[cid]=db.merge(cid,card,CUSTOM.get(cid));db.dbf[card.dbf_id]=cid
 for cid in NATIVE:
  db[cid]=db.merge(cid,modern[cid]);db.dbf[modern[cid].dbf_id]=cid
 for cid in REUSED+ADAPTED+NEW_SCRIPTS:
  card=modern[cid]
  script=CUSTOM[cid] if cid in CUSTOM else Flamestrike if cid=='CORE_CS2_032' else PrimordialDrake if cid=='CORE_UNG_848' else get_script_definition(cid[5:],card)
  assert script is not None,cid
  db[cid]=db.merge(cid,card,script)
 from standard_history import install as install_history
 install_history(db,modern)
