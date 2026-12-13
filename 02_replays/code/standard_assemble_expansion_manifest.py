"""Explicit second-wave components. Non-minions can donate, never be a base."""
HALVES={
 'BE_152':('end',''),'BE_349':('hero_attack',''),'BE_552':('hero_attack',''),
 'BE_855':('battle',''),'BE_859':('death','taunt'),'BE_998':('damaged','elusive'),
 'CAP_003':('self_attack_after','stealth'),'CATA_133':('end','elusive'),
 'CATA_304':('battle','lifesteal'),'CATA_305':('end_full',''),
 'CATA_475':('end',''),'CATA_476':('end',''),'CATA_999':('end',''),
 'CORE_AV_337':('death','taunt'),'CORE_BAR_551':('battle',''),
 'CORE_BAR_878':('holy_after',''),'CORE_EX1_383':('death','shield taunt'),
 'CORE_KAR_061':('battle','taunt'),'CORE_LOOT_368':('death','taunt'),
 'CORE_NX2_028':('hero_attack',''),'CORE_OG_031':('death',''),
 'CORE_TTN_843':('draw',''),'CORE_ULD_133':('end_mana',''),
 'CORE_YOD_026':('death',''),'CS3_024':('death','taunt shield'),
 'CS3_025':('self_attack_on','rush'),'DINO_132':('end','taunt'),
 'DINO_421':('death','taunt elusive'),'EDR_253':('hero_attack',''),
 'EDR_471':('damaged','taunt elusive'),'EDR_492':('battle',''),
 'EDR_861':('death',''),'EDR_890':('death',''),'END_008':('power',''),
 'END_021':('battle',''),'FIR_778':('death','taunt'),
 'JAIL_376':('death',''),'JAIL_440':('damaged',''),'JAIL_450':('hero_attack',''),
 'JAIL_513':('battle','taunt'),'JAIL_883':('all_end',''),
 'RLK_223':('battle_death','reborn'),'RLK_511':('death',''),
 'RLK_708':('battle_death',''),'TIME_051':('battle','rush'),
 'TIME_059':('battle','elusive'),'TIME_062':('battle_dragon',''),
 'TIME_100':('end','shield'),'TIME_605':('battle','rush elusive'),
 'TIME_720':('battle','taunt'),'TIME_871':('battle','taunt'),
 'TLC_225':('death',''),'TLC_237':('death',''),'TLC_233':('battle',''),
 'TLC_256':('spell_after',''),'TLC_427':('battle',''),
 'TLC_443':('death','reborn'),'TLC_478':('hero_attack',''),
 'TLC_480':('end',''),'TLC_623':('end',''),'TLC_822':('end',''),
 'TLC_833':('hero_attack',''),'TLC_840':('self_attack_after','stealth'),
 'TTN_907':('end_no_attack',''),
}
INTERNAL={'CORE_BAR_551','TTN_907'}
# These already have tested standalone scripts; add their halves, retain originals.
EXISTING={'CORE_AV_337','CORE_EX1_383','CORE_KAR_061','CORE_LOOT_368','CORE_TTN_843',
 'CORE_ULD_133','CORE_YOD_026','CS3_024','EDR_471','TIME_720','TIME_871'}
NEW_CARDS=set(HALVES)-INTERNAL-EXISTING
TOKENS=INTERNAL|{'BE_152t','BE_349t','CATA_476t','AV_337t','BAR_878t','EX1_383t',
 'CS2_065','OG_031a','TTN_843t1','EDR_492t','HERO_11bpt','TLC_249','WW_001t',
 'TLC_237t','TLC_443t','TLC_903t'}
LIVE_EFFECTS={'BE_855','CATA_304','CATA_305','JAIL_513','JAIL_883','TIME_051','TIME_062',
 'TIME_605','TIME_720','TIME_871','TLC_256','EDR_471'}
RESURRECTION_CARDS={'CORE_CATA_002','EDR_238','TLC_818','EDR_891','EDR_892','CAP_806','EDR_455'}
