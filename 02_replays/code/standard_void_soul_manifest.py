"""Void Soul uses standard Demons; generated spells share player progress."""
HALVES={'JAIL_730':('hero_attack',''),'JAIL_733':('death','taunt')}
NEW=set(HALVES)|{'JAIL_732','JAIL_891','CATA_200','CATA_490','JAIL_399'}
TOKENS={'JAIL_399t1'}
ADAPTED={'CORE_ULD_165'}
LIMITED={'JAIL_730','JAIL_733','JAIL_732','JAIL_891'}
POOL_SPECS={cid:[('cost_demon',None,n) for n in range(1,11)] for cid in LIMITED}
