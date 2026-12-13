HALVES={'MEND_800':('death','rush'),'MEND_801':('self_shield_lost','shield'),
        'MEND_803':('battle',''),'CORE_EDR_003':('battle_double_corpses',''),
        'BE_996':('enemy_death_own_turn',''),'CAP_005':('stealth_friend_attack','stealth'),
        'TIME_213':('battle_nature_in_hand',''),'BE_994':('battle_hit_survived',''),
        'TLC_606':('battle_hit_killed',''),'JAIL_379':('battle_reveal_big_spell','')}
NEW_CARDS=set(HALVES)
TOKENS={'CS2_101t'}|{f'CS2_101t{i}' for i in range(2,9)}
LIVE_EFFECTS={'BE_996','TIME_213','BE_994'}
