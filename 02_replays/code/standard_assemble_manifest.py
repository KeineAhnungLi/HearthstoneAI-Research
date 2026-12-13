"""Explicit executable halves; internal components are not deck permissions."""
SOURCES={'BE_044','BE_045','BE_087','BE_114','BE_229','BE_257','BE_262','BE_553','BE_571','BE_702','BE_740','BE_851'}
NEW_CARDS={'BE_701','CORE_ICC_210','TIME_428','TIME_601','TIME_603','JAIL_720','JAIL_872'}
INTERNAL={'BT_014','TLC_EVENT_402'}
TOKENS=INTERNAL|{'BE_087t','BE_553t','GAME_005'}
# id: (trigger, intrinsic keywords). Effects are independently registered.
HALVES={
 'BE_207':('death','reborn'), 'BE_255':('minion',''),
 'BE_572':('battle_death','taunt'), 'BE_861':('death','taunt reborn'),
 'CORE_BAR_310':('death','taunt'), 'CORE_BT_351':('hero_attack',''),
 'CORE_BT_480':('outcast',''), 'CORE_BT_493':('end',''),
 'CORE_BT_510':('attacked','taunt'), 'CORE_CFM_753':('battle',''),
 'CORE_CFM_790':('battle','taunt'), 'CORE_DMF_067':('battle_death',''),
 'CORE_DRG_256':('power',''), 'CORE_EX1_007':('damaged',''),
 'CORE_EX1_110':('death','taunt'), 'CORE_EX1_131':('combo',''),
 'CORE_EX1_310':('battle','charge'), 'CORE_EX1_319':('battle',''),
 'CORE_EX1_559':('spell_on',''), 'CORE_ICC_214':('death','taunt lifesteal'),
 'CORE_ICC_407':('battle',''), 'CORE_LOOT_013':('battle','taunt'),
 'CORE_LOOT_413':('death',''), 'CORE_NEW1_020':('spell_after',''),
 'CORE_NEW1_021':('start',''), 'CORE_RLK_657':('battle_death','rush'),
 'CORE_UNG_848':('battle','taunt'), 'CORE_WC_701':('death','rush'),
 'CORE_WW_329':('battle','taunt'), 'CORE_YOP_034':('end',''),
 'EDR_470':('power','taunt'), 'EDR_485':('death',''),
 'EDR_816':('end',''), 'EDR_971':('end',''),
 'JAIL_007':('death','taunt'), 'TLC_249':('death',''),
 'BE_701':('minion',''),
 'CORE_ICC_210':('end',''), 'TIME_428':('end',''),
 'TIME_601':('battle',''), 'TIME_603':('death',''),
 'JAIL_720':('death',''), 'JAIL_872':('hero_attack',''),
 'BT_014':('death',''), 'TLC_EVENT_402':('death',''),
 'CORE_EX1_323':('battle',''),
}
NEW_CARDS.add('CORE_EX1_323')
TOKENS.update({'EX1_323w','EX1_tk33','EX1_tk34'})
from standard_assemble_expansion_manifest import HALVES as EXTRA_HALVES,NEW_CARDS as EXTRA_CARDS,INTERNAL as EXTRA_INTERNAL,TOKENS as EXTRA_TOKENS
HALVES.update(EXTRA_HALVES)
NEW_CARDS|=EXTRA_CARDS
INTERNAL|=EXTRA_INTERNAL
TOKENS|=EXTRA_TOKENS
from standard_assemble_advanced_manifest import HALVES as ADVANCED_HALVES,NEW_CARDS as ADVANCED_CARDS,TOKENS as ADVANCED_TOKENS
HALVES.update(ADVANCED_HALVES)
NEW_CARDS|=ADVANCED_CARDS
TOKENS|=ADVANCED_TOKENS
from standard_assemble_lifecycle_manifest import HALVES as LIFECYCLE_HALVES,NEW_CARDS as LIFECYCLE_CARDS,TOKENS as LIFECYCLE_TOKENS
HALVES.update(LIFECYCLE_HALVES)
NEW_CARDS|=LIFECYCLE_CARDS
TOKENS|=LIFECYCLE_TOKENS
from standard_assemble_combat_manifest import HALVES as COMBAT_HALVES,NEW_CARDS as COMBAT_CARDS,INTERNAL as COMBAT_INTERNAL
HALVES.update(COMBAT_HALVES)
NEW_CARDS|=COMBAT_CARDS
INTERNAL|=COMBAT_INTERNAL
TOKENS|=COMBAT_INTERNAL
from standard_assemble_stateful_manifest import HALVES as STATEFUL_HALVES,NEW_CARDS as STATEFUL_CARDS,TOKENS as STATEFUL_TOKENS
HALVES.update(STATEFUL_HALVES)
NEW_CARDS|=STATEFUL_CARDS
TOKENS|=STATEFUL_TOKENS
from standard_assemble_generation_manifest import HALVES as GENERATION_HALVES,NEW_CARDS as GENERATION_CARDS,TOKENS as GENERATION_TOKENS
HALVES.update(GENERATION_HALVES)
NEW_CARDS|=GENERATION_CARDS
TOKENS|=GENERATION_TOKENS
from standard_auras_manifest import HALVES as AURA_HALVES
HALVES.update(AURA_HALVES)
NEW_CARDS.update(AURA_HALVES)
from standard_darkgift_manifest import HALVES as GIFT_HALVES
HALVES.update(GIFT_HALVES)
NEW_CARDS.update(GIFT_HALVES)
from standard_void_soul_manifest import HALVES as SOUL_HALVES
HALVES.update(SOUL_HALVES)
NEW_CARDS.update(SOUL_HALVES)
from standard_repeat_spell_manifest import HALVES as REPEAT_HALVES
HALVES.update(REPEAT_HALVES)
NEW_CARDS.update(REPEAT_HALVES)
from standard_second_power_manifest import HALVES as SECOND_POWER_HALVES
HALVES.update(SECOND_POWER_HALVES)
NEW_CARDS.update(SECOND_POWER_HALVES)
from standard_colossal_manifest import HALVES as COLOSSAL_HALVES
HALVES.update(COLOSSAL_HALVES)
NEW_CARDS.update(COLOSSAL_HALVES)
from standard_mech_pool_manifest import HALVES as MECH_HALVES
HALVES.update(MECH_HALVES)
NEW_CARDS.update(MECH_HALVES)
from standard_hand_entry_manifest import HALVES as HAND_ENTRY_HALVES
HALVES.update(HAND_ENTRY_HALVES)
NEW_CARDS.update(HAND_ENTRY_HALVES)
from standard_illusion_tribes_manifest import HALVES as ILLUSION_TRIBE_HALVES,TOKENS as ILLUSION_TRIBE_TOKENS
HALVES.update(ILLUSION_TRIBE_HALVES)
NEW_CARDS.update(ILLUSION_TRIBE_HALVES)
TOKENS.update(ILLUSION_TRIBE_TOKENS)
from standard_topdeck_manifest import HALVES as TOPDECK_HALVES
HALVES.update(TOPDECK_HALVES)
NEW_CARDS.update(TOPDECK_HALVES)
from standard_rewind_manifest import HALVES as REWIND_HALVES
HALVES.update(REWIND_HALVES)
NEW_CARDS.update(REWIND_HALVES)
from standard_history_manifest import HALVES as HISTORY_HALVES
HALVES.update(HISTORY_HALVES)
NEW_CARDS.update(HISTORY_HALVES)
