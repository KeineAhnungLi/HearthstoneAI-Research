"""Played-spell repeats, not free random casts."""
HALVES={cid:('battle','') for cid in ('EDR_464','BE_337','JAIL_123')}
NEW=set(HALVES)
LIMITED={'JAIL_123'}
POOL_SPECS={'JAIL_123':[('big_spell','MAGE',None)]}
RULE_LIMITATION='重复施法主流程已测试；两发之间死亡结算暂按用户提示延后，异源叠加与反制边界尚待原客户端确认。'
