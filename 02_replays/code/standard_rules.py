"""Deck requirements are separate from generated-card permissions."""
RUNE_NAMES=('BLOOD','FROST','UNHOLY')
def runes(card):return tuple(int(card.get('tags',{}).get('COST_'+k,0)) for k in RUNE_NAMES)
def rune_union(cards):return tuple(max((runes(c)[i] for c in cards),default=0) for i in range(3))
def fits_runes(card,profile):return all(a<=b for a,b in zip(runes(card),profile))
