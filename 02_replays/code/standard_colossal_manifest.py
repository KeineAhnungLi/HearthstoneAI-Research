"""Explicit standard Colossals and mechanism-only appendages."""
HALVES={'CATA_300':('colossal_heal',''),'CATA_488':('end_colossal','')}
NEW=set(HALVES)
APPENDAGES={'CATA_300':(('CATA_300t1',-1),('CATA_300t2',1),('CATA_300t3',2)),
            'CATA_488':(('CATA_488t',-1),('CATA_488t2',1))}
TOKENS={cid for limbs in APPENDAGES.values() for cid,offset in limbs}
LIMITED={'CATA_488'}
POOL_SPECS={'CATA_488':[('fire',None,None)]}
RULE_LIMITATION='巨型出场、复制、复活、拼装上半段及附肢主效果已接入；附肢左右站位与满场截断顺序暂按显式固定布局，尚待原客户端实战核实。'
