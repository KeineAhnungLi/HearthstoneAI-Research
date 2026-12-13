"""Pool restrictions transcribed from the user-supplied trial-client video.

Source: https://www.bilibili.com/video/BV1G3po6rEUS/
The author distinguishes body-only, donor-only, and event exclusion groups.
This is a dated implementation reference, not a claim about live server weights.
"""
SOURCE_URL='https://www.bilibili.com/video/BV1G3po6rEUS/'

# The video labels these cards 仅作主体. Neither half may be offered as a donor.
BODY_ONLY={
    'CATA_488', 'CATA_304', 'CATA_300', 'JAIL_912', 'JAIL_457',
    'CORE_EX1_319', 'CORE_LOOT_013', 'JAIL_435', 'TIME_872', 'JAIL_718',
    'CORE_CFM_790', 'CORE_NEW1_021', 'TIME_049',
}
DONOR_ONLY={'JAIL_446'}  # Other spells/weapons/heroes remain donor-only by type.

# Keys are lower-half providers. Values identify excluded upper-half events.
# 亡语 is deliberately NOT classified as 回合外扳机.
EXCLUSIONS={
    'CORE_RLK_083':('spell',),             # 00:05
    'CORE_RLK_066':('outside_turn',),      # 00:10
    'CATA_469':('outside_turn','attack'),  # 00:20
    'DINO_416':('death',),                 # 00:25
    'RLK_720':('attack','death'),          # 00:30
    'CORE_BT_351':('death',),              # 00:45
    'CORE_BT_321':('outside_turn',),       # 00:50
    'TLC_840':('attack',),
    'JAIL_733':('card_gain',),             # 00:55
    'END_008':('outside_turn',),           # 01:00 / 01:45
    'JAIL_730':('card_gain',),             # 01:10
    'TLC_630':('card_gain',),
    'TLC_903':('outside_turn','death'),    # 01:15
    'CORE_TTN_866':('death',),             # 01:25
    'CORE_CATA_001':('outside_turn',),
    'CATA_130':('death',),                 # 01:30
    'BE_855':('outside_turn','death'),     # 01:40
    'END_013':('outside_turn',),           # 02:10 / 03:30
    'BE_552':('card_gain',),
    'MEND_301':('outside_turn',),          # 02:20
    'EDR_853':('spell',),                 # 02:25
    'EDR_014':('death',),
    'TIME_605':('death',),                 # 02:30
    'CATA_484':('outside_turn',),          # 02:40
    'TLC_461':('outside_turn','spell'),
    'CATA_487':('death',),
    'BE_150':('outside_turn',),            # 02:45
    'TLC_226':('spell','death'),           # 02:50
    'CATA_483':('death',),
    'FIR_913':('spell',),                 # 02:55
    'END_026':('spell',),                 # 03:00 / 04:00
    'JAIL_123':('outside_turn',),          # 03:05
    'CORE_EX1_559':('spell',),
    'FIR_961':('death',),                 # 03:15
    'DINO_404':('outside_turn','death'),
    'BE_152':('outside_turn',),            # 03:20
    'CORE_ONY_022':('outside_turn',),
    'CATA_474':('card_gain',),             # 03:30
    'CORE_BAR_878':('spell',),             # 03:35
    'CATA_478':('death',),                 # 03:40
    'CORE_RLK_814':('death',),             # 03:50
    'CATA_305':('death',),                 # 03:55
    'CORE_BAR_313':('death',),             # 04:00
    'CATA_300':('death',),                 # 04:05
    'CAP_003':('attack',),                 # 04:15
    'JAIL_720':('card_gain',),             # 04:20
    'CORE_CFM_781':('attack',),            # 04:25
    'TIME_213':('death',),                 # 04:35
    'TIME_013':('outside_turn','spell'),   # 04:40
    'CORE_CATA_004':('attack',),           # 04:45
    'CORE_WON_096':('outside_turn',),      # 05:00
    'JAIL_513':('death',),                 # 05:10
    'FIR_924':('outside_turn',),
    'END_019':('death',),                 # 05:15 / 05:45
    'FIR_956':('outside_turn','death'),    # 05:40
    'TIME_871':('death',),
    'JAIL_435':('death',),                 # 05:45
    'EDR_471':('death',),                 # 05:50
    'EDR_102':('outside_turn',),           # 05:55
    'TIME_062':('death',),                 # 06:00
    'BE_734':('outside_turn','death'),
    'BE_996':('death',),                  # 06:10
    'CS3_025':('attack',),                 # 06:15
    'JAIL_462':('outside_turn','death'),
    'TIME_720':('outside_turn','spell'),   # 06:20
    'TIME_051':('death',),                 # 06:25
    'BE_204':('outside_turn',),
    'BE_999':('attack','death'),           # 06:30
    'BE_994':('death',),                  # 06:45
    'JAIL_718':('spell',),
    'BE_255':('death',),                  # 06:55
    'CORE_NEW1_020':('spell',),            # 07:05
    'TLC_427':('card_gain',),              # 07:15
    'EDR_470':('death',),
    'TIME_049':('death',),
    'CORE_SCH_713':('death',),             # 07:20
    'CORE_LOE_039':('outside_turn',),      # 07:25
    'BE_008':('outside_turn',),            # 07:30 / 07:55
    'EDR_780':('death',),                 # 07:35
    'TLC_256':('spell','death'),
}

RAJH_VIDEO={
    'BE_997','TLC_254','TLC_623','CORE_RLK_083','FIR_955','TLC_833',
    'BE_008','TIME_100','CORE_BAR_878','EDR_462','CORE_TTN_843','CATA_133',
    'BE_701','CORE_EX1_559',
}


def primary_allowed(cid, source_id, card_type):
    from hearthstone.enums import CardType
    if cid in DONOR_ONLY:return False
    if card_type==CardType.MINION:return True
    # Description explicitly permits this weapon as a body. The Rogue source
    # is marked uncertain by the author; retain its existing exclusion only.
    return cid=='JAIL_380' and source_id!='BE_702'


def compatible(first, second):
    from standard_assemble_manifest import HALVES
    trigger=HALVES[first][0]
    from standard_assemble import DEATH_TRIGGERS
    categories=set()
    if trigger in DEATH_TRIGGERS:categories.add('death')
    if trigger in {'spell_on','spell_after','spell_minion_after','fel_after','fire_after','holy_after'}:categories.add('spell')
    if trigger in {'self_attack_on','self_attack_after','survived_minion_attack','adjacent_attack','stealth_friend_attack'}:categories.add('attack')
    if trigger in {'hand_entry','draw'}:categories.add('card_gain')
    # The author explicitly includes end-turn and excludes deathrattle. The
    # other members of this group are unresolved, so do not invent a full set.
    if trigger.startswith('end') or trigger=='all_end':categories.add('outside_turn')
    return not categories.intersection(EXCLUSIONS.get(second,()))


def resolve_offturn_choice(source):
    """An assembled effect's own-turn choice stays manual; off-turn is random."""
    from fireplace.actions import MulliganChoice
    if not getattr(source,'assemble_recipe',None):return
    game=source.game
    choice=source.controller.choice
    if not choice or isinstance(choice,MulliganChoice) or choice.player.current_player:return
    if choice.source is not source or getattr(choice,'choice_kind',None)=='assemble':return
    if choice.cards:
        choice.choose(game.random.choice(choice.cards))
        game.resume_choice(choice)
