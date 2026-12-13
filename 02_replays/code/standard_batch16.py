"""Explicit standard candidates; dependent collection pools remain labelled."""
NEW={'CATA_138','DINO_406','CORE_KAR_077','BE_201','BE_854','JAIL_706',
     'TIME_449','MEND_805','CORE_WW_374','EDR_455','EDR_941','JAIL_451','TLC_434','TIME_432'}
LIMITED={'CORE_KAR_077','BE_201','BE_854','JAIL_706','CORE_WW_374','JAIL_451','TLC_434'}
POOL_SPECS={
 'CORE_KAR_077':[('cost_minion',None,2)],'BE_201':[('cost_minion',None,5)],
 'BE_854':[('cost_minion',None,3)],'JAIL_706':[('cost_spell',None,4)],
 'CORE_WW_374':[('cost_minion',None,i) for i in range(9)],
 'JAIL_451':[('cost_minion','DEATHKNIGHT',5)],'TLC_434':[('undead','DEATHKNIGHT',None)],
}
