"""Original-mechanism tokens. None are legal deck-building candidates."""
DREADSEEDS=('EDR_840t','EDR_840t1','EDR_840t2')
FEL_BEASTS=('TLC_446t2','TLC_446t3','TLC_446t4')
POOLS={'dreadseed':DREADSEEDS,'fel_beast':FEL_BEASTS}
NEW={'EDR_840','EDR_820'}
TOKENS=set(DREADSEEDS+FEL_BEASTS)|{'EDR_820a','EDR_820b','EDR_840te'}
SOURCES={'EDR_840':'dreadseed','EDR_820':'dreadseed','EDR_841':'dreadseed','TLC_479':'fel_beast'}
