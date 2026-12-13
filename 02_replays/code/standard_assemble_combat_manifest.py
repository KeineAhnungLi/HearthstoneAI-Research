HALVES={'BE_999':('all_start',''),'CORE_TTN_866':('end','lifesteal'),
        'JAIL_435':('battle','prepare'),'EDR_014':('battle_cost_three',''),
        'RLK_720':('end','taunt lifesteal')}
# Current client reclassifies RLK_720 into CORE despite retaining the old ID.
NEW_CARDS=set(HALVES)
INTERNAL=set()
TOKENS=set()
LIVE_EFFECTS=set(HALVES)
