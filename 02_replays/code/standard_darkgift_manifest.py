"""Ten official constructed Dark Gifts, not every similarly named XML token.

Official expansion announcement 24179067 and rules update 24198086 (32.2).
Inner Demons and Nightmare Scales are unused definitions and are not offered.
"""
GIFTS=('EDR_100t','EDR_100t1','EDR_100t2','EDR_100t3','EDR_100t5',
       'EDR_100t6','EDR_100t7','EDR_100t8','EDR_100t9','EDR_100t13')
ENCHANT_IDS={g:g+'e' for g in GIFTS}
ENCHANT_IDS['EDR_100t8']='EDR_100t8e1'
TOKENS=set(GIFTS)|set(ENCHANT_IDS.values())
HALVES={'EDR_102':('battle',''),'END_013':('battle',''),'FIR_924':('battle',''),
        'FIR_956':('battle_gift_in_hand',''),'FIR_901':('battle_gift_in_hand','')}
NEW=set(HALVES)|{'FIR_900','EDR_456','EDR_654','FIR_922','EDR_488','FIR_939','FIR_920','EDR_528','EDR_811'}
NEW.add('EDR_487')
LIMITED={'EDR_102','END_013','FIR_924','FIR_900','EDR_456','EDR_488','FIR_939','FIR_920','EDR_811'}
TOKENS.add('FIR_901t')
POOL_SPECS={'EDR_102':[('legendary',None,None)],'END_013':[('cost_minion',None,1)],
 'FIR_924':[('demon','DEMONHUNTER',None)],'FIR_900':[('minion','DEATHKNIGHT',None)],
 'EDR_456':[('dragon','WARRIOR',None)],'EDR_488':[('deathrattle','WARLOCK',None)],
 'FIR_939':[('warrior_minion',None,None)],'FIR_920':[('rogue_gift','ROGUE',None)],
 'EDR_811':[('undead','DEATHKNIGHT',None)]}
