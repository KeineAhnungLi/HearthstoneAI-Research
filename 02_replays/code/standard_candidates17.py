"""Modern Mega-Windfury card adapter; core four-attack cap is reused."""
from fireplace.cards.utils import *

class AirSupport:
    requirements={PlayReq.REQ_TARGET_IF_AVAILABLE:0,PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_FRIENDLY_TARGET:0}
    play=Buff(TARGET,'LOCAL_AIR_SUPPORT')

CUSTOM={'CATA_564':AirSupport}
ENCHANTS={'LOCAL_AIR_SUPPORT':buff(mega_windfury=True,cannot_attack_heroes=True)}
