"""Ongoing spells with explicit duration rules; no inferred text execution."""
NEW={'END_011','TTN_851','JAIL_327','TIME_700','TLC_466'}
TOKENS={'TIME_700t','UNG_829t3'}
HALVES={'TIME_019':('battle_if_aura','')}
# The Warlock story is an objective, not a Paladin Aura for conditional cards.
PALADIN_AURAS=NEW-{'TLC_466'}
