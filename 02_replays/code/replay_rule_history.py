"""Prefix-only native observations -> typed rule evidence (never replay actions).

Coverage is per fact family. A missing identity invalidates that family's coverage;
unknown information is not filled using a later observation outside the prefix.
"""
import copy
from collections import Counter
import xml.etree.ElementTree as ET

ADAPTER_VERSION = 26
BONUS_EFFECT_TAGS = frozenset({190, 189, 194, 363, 1211, 791, 685, 1085})

LEYLINE_UPGRADES = {
    'MEND_501': (4741, 'discount', 1),
    'MEND_503': (4283, 'extraTriggers', 1),
    'MEND_506': (4288, 'effectIncrease', 1),
    'MEND_505t': (4283, 'extraTriggers', 1),
    'MEND_505t2': (4741, 'discount', 2),
    'MEND_505t3': (4288, 'effectIncrease', 2),
}


def opposing_resistance_auras(obs, player):
    """Return exact public Resistance Aura sources still in their clock."""
    return tuple(sorted(eid for eid, actor in obs.entities.items()
        if actor['cardId'] == 'TTN_851' and not actor['hidden']
        and actor['tags'].get('49') == 7 and actor['tags'].get('50') == 3-player
        and actor['tags'].get('202') == 5 and actor['tags'].get('535') == 2
        and 0 <= actor['tags'].get('534', 0) < 2))


def spellweaver_sinestra_discounts(obs, target):
    """Physical permanent -1 layers from the Soldier that created the spell."""
    owner = obs.tag(target, 50)
    creator = obs.tag(target, 313)
    if (owner not in (1, 2) or obs.tag(target, 1284) != 127003
            or obs.entities.get(creator, {}).get('cardId') != 'CATA_158t'
            or obs.tag(creator, 50) != owner):
        return ()
    return tuple(sorted(
        eid for eid, actor in obs.entities.items()
        if actor['cardId'] == 'GBL_003e' and not actor['hidden']
        and obs.tag(eid, 49) == 1 and obs.tag(eid, 202) == 6 and obs.tag(eid, 40) == target
        and obs.tag(eid, 50) == owner and obs.tag(eid, 313) == creator
        and obs.tag(eid, 1284) == 127003 and obs.tag(eid, 338) == 0))


def upgrade_checkpoint(checkpoint, artifact, cutoff=None):
    """Upgrade old checkpoints using only observations at or before their boundary."""
    if checkpoint.get('ruleHistory',{}).get('adapterVersion',0)>=ADAPTER_VERSION:return checkpoint
    from replay_training import Observation
    cutoff=checkpoint['eventIndex'] if cutoff is None else cutoff
    obs=Observation(artifact)
    for row in artifact['events']:
        if row['index']>cutoff:break
        obs.apply(row)
    fresh=obs.checkpoint()
    for key in ('decisionPlayer','initialDeckMembershipVerified','initialDeckMembershipPlayer'):
        if key in checkpoint:fresh[key]=checkpoint[key]
    return fresh


class RuleHistory:
    def __init__(self):
        self.facts=[];self.stack=[];self.incomplete=set();self.started=False;self.zones={};self.pending_copies={};self.unknown_discovery_turns=set();self.turn_boundaries=set()
        self.unknown_cast_turns=set()
        self.unknown_play_turns=set()
        self.treasure_sources={}
        self.treasure_survivors={}
        self.combat_counts={1:0,2:0}
        self.hero_combat_counts={1:0,2:0}
        self.herald_unverified=set()
        self.future_turn_owners=[]
        self.leyline_upgrades = {pid: dict(discount=0, extraTriggers=0, effectIncrease=0) for pid in (1, 2)}
        self.leyline_unverified = set()
        self.armor_unverified_turns = set()
        self.unverified_hero_damage_turns = set()
        self.hero_power_turn_counts = {}
        self.unverified_hero_power_turns = set()

    def fact(self,obs,kind,eid=0,**kw):
        e=obs.entities.get(eid,{})
        f=dict(kind=kind,event=obs.index,turn=obs.tag(obs.game,20),controller=obs.tag(eid,50)+1,
               active=obs.players.get(obs.current(),0),entity=eid,cardId=e.get('cardId',''),
               initialOwner=e.get('initialDeckOwner') or e.get('inheritedDeckOwner',0),tags=copy.deepcopy(e.get('tags',{})),**kw)
        self.facts.append(f);return f

    def before(self,obs,row):
        op=row['op'];eid=row.get('entity',0)
        if op in ('create_game','reset_game'):
            self.__init__()
            self.started=op=='create_game' and row.get('game',{}).get('tags',{}).get('20',0)<=1
            return
        if self.stack and (steal := self.stack[-1].get('violet_steal')):
            if (op=='tag_change' and eid==steal['victim'] and row['tag'] in BONUS_EFFECT_TAGS
                    and row['value']==0 and obs.tag(eid,row['tag'])>0):
                steal['removed'].add(row['tag'])
        if (op=='tag_change' and row['tag'] in (27,292)
                or op in ('full_entity','show_entity','change_entity') and '292' in row.get('tags',{})):
            self.observe_hero_armor(obs,row)
        if self.stack and 'slimeBefore' in self.stack[-1]:
            frame=self.stack[-1]
            if op=='full_entity' and not row.get('cardId') and eid not in frame['existing']:
                if int(row.get('tags',{}).get('49',0))==6:
                    frame['slimeNewHidden'].add(eid)
            if (op=='tag_change' and row['tag']==49 and row['value']==3 and obs.tag(eid,49)==6
                    and eid in frame['slimeNewHidden']):
                frame['slimeEnteredHand'].add(eid)
            if (op=='tag_change' and row['tag']==360 and row['value']==1
                    and obs.tag(eid,2747)==frame['source'] and eid in frame['slimeBefore']):
                frame['slimeMarkedBySpell'].add(eid)
        if op=='block_start':
            source=row['source'];frame=dict(type=row['blockType'],source=source,fact=None,effectIndex=row.get('effectIndex'))
            if not self.stack and row['blockType']==7 and obs.kind(source)==10 and obs.tag(source,49)==1:
                owner=obs.tag(source,50)
                if owner in (1,2) and owner==obs.current():
                    player=obs.players[owner]
                    frame['hero_power'] = dict(start=row['index'], player=player, source=source,
                                               cost=obs.entities[source]['tags'].get('48'),
                                               mana=obs.tag(player,25), uses=obs.tag(player,394),
                                               effect=False)
            if (len(self.stack)==1 and row['blockType']==3
                    and (power:=self.stack[0].get('hero_power')) and source==power['source']):
                power['paid']=obs.tag(power['player'],25)-power['mana']
                power['effect']=True
            if row['blockType'] in (3, 7):
                for enclosing in reversed(self.stack):
                    if 'treasureReceipts' in enclosing:
                        for draw in enclosing['treasureReceipts']:
                            if draw['card'] == source:
                                draw['activated'] = True
                        break
            definition=obs.definition(source)
            target = row.get('target')
            if (row['blockType']==3 and obs.entities.get(source,{}).get('cardId')=='JAIL_101'
                    and target and obs.kind(target)==4 and obs.tag(target,49)==1
                    and obs.tag(target,50)==3-obs.tag(source,50)):
                frame['violet_steal'] = dict(victim=target, removed=set())
            frame['discoverIntent']=row['blockType'] in (3,5) and (obs.tag(source,415,definition.get('tags',{}).get('DISCOVER',0))
                or obs.entities.get(source,{}).get('cardId')=='BE_257')
            frame['turn']=obs.tag(obs.game,20);frame['owner']=obs.tag(source,50)
            if row['blockType']==3 and (upgrade := LEYLINE_UPGRADES.get(obs.entities.get(source,{}).get('cardId'))):
                frame['leyline_upgrade'] = upgrade
                frame['leyline_delta'] = 0
            if (row['blockType']==3 and obs.entities.get(source,{}).get('cardId')=='END_037'
                    and frame['owner'] in (1,2)):
                frame['murozondTurnReceipt']=[]
            if frame['type']==1:
                frame['combat_receipts']=0
                frame['combat_damage_seen']=False
                frame['target']=row.get('target')
                frame['hero_attacker']=obs.kind(source)==3
            if frame['type']==3:
                frame['herald_receipts']=set()
            elif (frame['type']==5 and row.get('triggerKeyword')==217
                  and obs.entities.get(source,{}).get('cardId')=='CATA_158'):
                frame['herald_receipts']=set()
                frame['herald_deathrattle']=True
            if row['blockType']==3 and obs.entities.get(source,{}).get('cardId')=='BE_EVENT_103':
                frame.update(treasureDraws=[],treasureMarkers={},treasureBindings={})
                if self.stack and self.stack[-1]['source']==source and self.stack[-1]['type']==7:
                    frame.update(treasureReceipts=[],treasureNamedBindings=[])
            if row['blockType']==13:
                frame['preparePaid']=0
            if obs.entities.get(source,{}).get('cardId')=='JAIL_509e' and row.get('effectIndex')==3:
                frame['retainedDraw']=obs.tag(obs.players.get(obs.tag(source,50),0),2166);frame['created']=[]
            if row['blockType']==5 and row.get('effectIndex',0)==0 and obs.entities.get(source,{}).get('cardId')=='CATA_458':
                # Native battlecry trigger, not the enclosing POWER or PLAY block.
                # Spell identity may still be hidden; attach conditional deck evidence.
                for x,e in obs.entities.items():
                    if obs.tag(x,49)==2 and obs.tag(x,50)==obs.tag(source,50) and obs.kind(x)!=6:
                        e['kalecDeckBuffs']=e.get('kalecDeckBuffs',0)+1
                        e['kalecDeckSource']=source
            if obs.entities.get(source,{}).get('cardId')=='CAP_805' and row['blockType']==3:
                frame['slimeBefore']={}
                for x, victim in obs.entities.items():
                    if obs.kind(x)!=4 or obs.tag(x,49)!=1 or obs.tag(x,1518):
                        continue
                    card_id=victim.get('cardId','')
                    if card_id.startswith('JAIL_504tt') and (size:=victim.get('observedJadeSize')):
                        # Jade's physical definition encodes its generated size.
                        # Its current enchantments and damage are not carried.
                        card_id=f'CFM_712_t{size:02d}'
                    frame['slimeBefore'][x]=dict(cardId=card_id,owner=obs.tag(x,50),
                                                 upper=obs.tag(x,4572),lower=obs.tag(x,4573))
                frame['slimeDead']={};frame['existing']=set(obs.entities)
                frame['slimeNewHidden']=set();frame['slimeEnteredHand']=set()
                frame['slimeMarkedBySpell']=set()
            old_god_power = (obs.tag(source,49)==1 and obs.entities.get(source,{}).get('cardId') in ('BE_784','BE_013','BE_017','BE_009')
                             and row.get('subOption') in (0,1,2,3))
            if row['blockType']==7 and not old_god_power:
                frame['fact']=self.fact(obs,'play',source,cost=obs.tag(source,48),position=obs.tag(source,263)-1,
                    handCount=sum(obs.tag(x,49)==3 and obs.tag(x,50)==obs.tag(source,50) and obs.kind(x)!=6 for x in obs.entities),
                    mana=0,zone=obs.tag(source,49))
            elif row['blockType']==3 and obs.kind(source)==5:
                own_play = next((x for x in reversed(self.stack) if x['type']==7 and x['source']==source),None)
                if own_play:
                    own_play['has_cast_fact']=True
                frame['fact']=self.fact(obs,'cast',source,playerCast=own_play is not None)
            self.stack.append(frame)
        elif op=='block_end':
            if not self.stack:
                self.incomplete.update(('plays','casts','friendly_combat_count'))
                marker=(obs.tag(obs.game,20),0)
                self.unknown_cast_turns.add(marker)
                self.unknown_play_turns.add(marker)
                return
            frame=self.stack.pop();f=frame['fact']
            if power:=frame.get('hero_power'):
                paid=power.get('paid')
                if (paid is not None and paid>=0 and (paid>0 or power['cost']==0)
                        and obs.tag(power['player'],394)==power['uses']+1
                        and frame['turn']==obs.tag(obs.game,20)
                        and frame['owner']==obs.current()):
                    self.fact(obs,'hero_power_payment',power['source'],start=power['start'],mana=paid)
                else:
                    self.unverified_hero_power_turns.add((frame['turn'],power['player']))
            if 'leyline_upgrade' in frame and frame['owner'] in self.leyline_upgrades:
                _, key, amount = frame['leyline_upgrade']
                if frame['leyline_delta'] == amount:
                    self.leyline_upgrades[frame['owner']][key] += amount
                else:
                    self.leyline_unverified.add(frame['owner'])
            if frame.get('murozondTurnReceipt')==[(1,2),(2,1)] and not frame.get('countered'):
                owner=obs.players[frame['owner']]
                opponent=obs.players[3-frame['owner']]
                self.future_turn_owners[:0]=[opponent,opponent,owner]
            if 'combat_receipts' in frame:
                if frame['owner'] in (1,2) and frame['combat_receipts']==1 and frame['combat_damage_seen']:
                    self.combat_counts[frame['owner']]+=1
                    self.hero_combat_counts[frame['owner']]+=int(frame['hero_attacker'])
                else:
                    self.incomplete.add('friendly_combat_count')
            if 'treasureDraws' in frame:
                draws=frame['treasureDraws']
                bindings=frame['treasureBindings']
                if len(draws)==2 and set(draws)==set(bindings) and len(set(bindings.values()))==2:
                    obs.entities[frame['source']].setdefault('observedTreasureFiendPairs',[]).append(
                        dict(firstCard=draws[0],secondCard=draws[1],
                             firstMarker=bindings[draws[0]],secondMarker=bindings[draws[1]]))
                self.close_treasure_fiend_survivor(obs,frame)
            if 'preparePaid' in frame and obs.tag(frame['source'],49)==3:
                # Payment and physical card identity are public even when its face is hidden.
                obs.entities[frame['source']]['observedPrepare']={
                    'paid':frame['preparePaid'],'turn':frame['turn'],'event':obs.index}
            if frame.get('discoverIntent') and not frame.get('discoverCompleted'):
                self.unknown_discovery_turns.add((frame['turn'],frame['owner']))
            if frame.get('retainedDraw') and frame.get('created'):
                stored=frame['created'][0];original=frame['retainedDraw'];ledger=obs.entities[frame['source']]
                ledger.setdefault('retainedEntities',[]).append(stored);ledger['retainedEvidence']='native_godfrey_capture_block_and_last_draw'
                self.pending_copies.setdefault(original,[]).append(stored)
                self.resolve_copy(obs,original)
            if 'slimeBefore' in frame:
                # The recall follows the physical deaths inside the destroy
                # block, which can differ from the board's left-to-right order.
                victims=[frame['slimeBefore'][entity] for entity in frame['slimeDead']]
                captures={pid:[{k:v for k,v in info.items() if k!='owner'} for info in victims
                    if info['owner']==pid] for pid in (1,2)}
                markers={}
                for x,e in obs.entities.items():
                    if x in frame['existing'] or obs.tag(x,313)!=frame['source']:continue
                    if e.get('cardId')=='CAP_805e':
                        owner=next((pid for pid,entity in obs.players.items() if entity==obs.tag(x,40)),None)
                        if owner in captures and obs.tag(x,1284)==127092 and obs.tag(x,49)==1:
                            markers.setdefault(owner,[]).append(x)
                    elif e.get('cardId')=='CAP_805t' or obs.kind(x)==5 and obs.tag(x,49)==3:owner=obs.tag(x,50)
                    else:continue
                    if owner in captures:
                        e['slimeCapturedCards']=copy.deepcopy(captures[owner]);e['slimeCaptureEvidence']='native_destroy_block_prefix'
                for owner in captures:
                    hidden=[e for x,e in obs.entities.items() if x in frame['slimeEnteredHand']
                            and not e.get('cardId') and e.get('hidden') and obs.tag(x,49)==3
                            and obs.tag(x,50)==owner and obs.tag(x,385)==frame['source']]
                    if len(hidden)!=1 or not captures[owner] or not all(card['cardId'] for card in captures[owner]):
                        continue
                    public_marker=len(markers.get(owner,[]))==1
                    opposing_recalls=[i for i,e in obs.entities.items() if i not in frame['existing']
                        and e.get('cardId')=='CAP_805t' and obs.tag(i,50)==3-owner and obs.tag(i,49) in (3,6)
                        and obs.tag(i,313)==frame['source'] and obs.tag(i,1284)==127092]
                    own_victims={i for i,details in frame['slimeBefore'].items() if details['owner']==owner}
                    paired_destruction=(not markers.get(owner) and len(opposing_recalls)==1 and own_victims
                        and own_victims<=frame['slimeMarkedBySpell'] and own_victims<=frame['slimeDead'].keys())
                    if public_marker or paired_destruction:
                        # Keep the hand face hidden. A separately identified recall spell
                        # can consume this payload after a checkpoint or its play reveal.
                        hidden[0]['slimeCapturedCards']=copy.deepcopy(captures[owner])
                        hidden[0]['slimeCaptureEvidence']='native_destroy_block_prefix'
                        if paired_destruction:
                            hidden[0]['pairedSlimeRecall']=dict(source=frame['source'],opposingSpell=opposing_recalls[0],
                                victims=sorted(own_victims))
            if 'voidCards' in frame:
                for e in obs.entities.values():
                    if e.get('cardId')=='JAIL_719e2' and obs.tag(e['entity'],313)==frame['source'] and obs.tag(e['entity'],49)==1:
                        e['retainedEntities']=list(frame['voidCards']);e['retainedEvidence']='native_deck_to_void_moves'
            if f:
                source=frame['source']
                if not f['cardId']:f['cardId']=obs.entities.get(source,{}).get('cardId','');f['controller']=obs.tag(source,50)+1
                if f['kind']=='play' and obs.kind(source)==10:self.facts.remove(f)
                else:
                    if not f['cardId']:
                        self.incomplete.add('plays' if f['kind']=='play' else 'casts')
                        uncertain = self.unknown_cast_turns if f['kind']=='cast' else self.unknown_play_turns
                        uncertain.add((frame['turn'],obs.tag(source,50)))
                    if (f['kind']=='play' and f['cardId'] and not frame.get('has_cast_fact')
                            and obs.kind(source)==5 and obs.tag(source,49)==7 and obs.tag(source,1749)==1
                            and not frame.get('countered')):
                        # A Sigil may arm directly in SECRET without a POWER
                        # block until the next turn. Its player cast already happened.
                        cast = self.fact(obs,'cast',source,playerCast=True)
                        self.fact(obs,'cast_end',source,start=cast['event'],countered=False)
                    self.fact(obs,f['kind']+'_end',source,start=f['event'],countered=frame.get('countered',False))
            elif frame['type']==3 and frame['source']>3 and obs.kind(frame['source']) in (0,5):
                self.unknown_cast_turns.add((frame['turn'],obs.tag(frame['source'],50)))
        elif op=='full_entity' and row.get('cardId') in ('CATA_780t','CATA_525t','CATA_158t',
                                                       'CATA_565t','CATA_725t','CATA_580t'):
            tags=row.get('tags',{})
            if tags.get('49')==6 and tags.get('1284',0)>0:
                frame=next((item for item in reversed(self.stack) if 'herald_receipts' in item
                            and tags.get('313')==item['source']),None)
                if frame is not None and (not frame.get('herald_deathrattle')
                        or row['cardId']=='CATA_158t' and tags.get('1284')==123549
                        and frame['owner']==tags.get('50')):
                    frame['herald_receipts'].add(tags.get('50'))
        elif op=='tag_change' and row['tag']==272:
            frame=next((f for f in reversed(self.stack) if 'murozondTurnReceipt' in f
                        and obs.players.get(f['owner'])==eid),None)
            if frame is not None:
                frame['murozondTurnReceipt'].append((obs.tag(eid,272),row['value']))
        elif op=='tag_change' and row['tag']==20 and eid==obs.game and self.future_turn_owners:
            if (row['value']==obs.tag(obs.game,20)+1
                    and obs.players.get(obs.current())==self.future_turn_owners[0]):
                self.future_turn_owners.pop(0)
            else:
                self.future_turn_owners.clear()
        elif op=='tag_change' and row['tag'] in (4283, 4288, 4741) and eid in obs.players.values():
            # The discount tag is shared with other mechanics, including
            # Incanter's Flow. Attribute only increments inside the native upgrade.
            frame = self.stack[-1] if self.stack else {}
            upgrade = frame.get('leyline_upgrade')
            if upgrade and upgrade[0] == row['tag'] and obs.players.get(frame['owner']) == eid:
                frame['leyline_delta'] += row['value'] - obs.tag(eid, row['tag'])
        elif op=='tag_change' and row['tag']==4327 and eid in obs.players.values():
            player=next(pid for pid,value in obs.players.items() if value==eid)
            if (row['value']!=obs.tag(eid,4327)+1
                    or not any(player in frame.get('herald_receipts',()) for frame in self.stack)):
                self.herald_unverified.add(player)
        elif op=='tag_change' and row['tag']==297 and row['value']==obs.tag(eid,297)+1:
            attack=next((frame for frame in reversed(self.stack)
                         if frame.get('source')==eid and 'combat_receipts' in frame),None)
            if attack is not None:
                attack['combat_receipts']+=1
            else:
                self.incomplete.add('friendly_combat_count')
        elif op=='tag_change' and row['tag']==318 and row['value']>0 and self.stack:
            attack=self.stack[-1]
            if ('combat_receipts' in attack and attack['combat_receipts']==1
                    and eid in (attack['source'],attack['target'])):
                attack['combat_damage_seen']=True
        elif op=='tag_change' and row['tag']==534 and obs.tag(eid,49)==7 and obs.tag(eid,4960)>0:
            total=obs.tag(eid,535)
            if total>0 and obs.tag(eid,534)<total<=row['value']:self.fact(obs,'ritual_complete',eid)
        elif op=='tag_change' and row['tag'] in (25,295):
            for frame in reversed(self.stack):
                if 'preparePaid' in frame and obs.players.get(frame['owner'])==eid:
                    delta=row['value']-obs.tag(eid,25) if row['tag']==25 else obs.tag(eid,295)-row['value']
                    frame['preparePaid']+=max(0,delta);break
                f=frame['fact']
                if row['tag']==25 and f and f['kind']=='play' and f['controller']==eid:
                    f['mana']+=max(0,row['value']-obs.tag(eid,25));break
        elif op=='tag_change' and row['tag']==49 and row['value']==6 and obs.tag(eid,49)==2:
            frame=next((f for f in reversed(self.stack) if obs.entities.get(f['source'],{}).get('cardId')=='JAIL_719' and f['type']==3),None)
            if frame is None and sum(obs.tag(x,49)==3 and obs.tag(x,50)==obs.tag(eid,50) and obs.kind(x)!=6 for x in obs.entities)>=10:
                for e in obs.entities.values():
                    if e.get('cardId')=='JAIL_509e' and obs.tag(e['entity'],49)==1 and obs.tag(e['entity'],50)==obs.tag(eid,50):
                        e.setdefault('retainedEntities',[]).append(eid);e['retainedEvidence']='native_overdraw_to_setaside'
        elif op=='tag_change' and row['tag']==49 and row['value']==4 and obs.tag(eid,49)==1 and obs.kind(eid)==4:
            for f in self.stack:
                if eid in f.get('slimeBefore',{}):f['slimeDead'].setdefault(eid, row['index'])
            if any(f['type']==6 for f in self.stack):self.fact(obs,'death',eid,cost=obs.tag(eid,48))
            else:self.incomplete.add('deaths')
        elif op=='xml_MetaData':
            attrs=row.get('raw',{}).get('attributes',{})
            packet=None
            if 'meta' not in attrs:
                # The normalized Firestone XML retains metadata in the XML
                # payload even when it omits a second raw-attributes copy.
                try:
                    packet=ET.fromstring(row.get('xml',''))
                except ET.ParseError:
                    return
                attrs=packet.attrib
            meta=int(attrs.get('meta',-1));amount=int(attrs.get('data',0))
            if meta==3:
                if packet is None:packet=ET.fromstring(row['xml'])
                ids={int(i.attrib['entity']) for i in packet.findall('Info')}
                for frame in self.stack:
                    if frame['source'] in ids:frame['countered']=True
                return
            if meta not in (1,2) or amount<=0:return
            if packet is None:packet=ET.fromstring(row['xml'])
            frame=next((f for f in reversed(self.stack) if f['source']>=2),None)
            for info in packet.findall('Info'):
                victim=int(info.attrib['entity']);health=obs.tag(victim,45)-obs.tag(victim,44)
                if meta==2:
                    if obs.kind(victim)==3:self.fact(obs,'heal',victim,oldHealth=health,newHealth=min(obs.tag(victim,45),health+amount))
                    continue
                # Before the POWER body, native PLAY damage metadata describes
                # Health payment. It is not a damage event for damage-based costs.
                if frame and frame['type']==7:continue
                kind=obs.kind(victim)
                if not kind or (kind==3 and (frame is None or not obs.kind(frame['source']))):
                    self.unverified_hero_damage_turns.add((obs.tag(obs.game,20),obs.tag(victim,50)))
                if frame is None or not obs.kind(frame['source']):self.incomplete.add('damage');continue
                source=frame['source'];armor=min(amount,obs.tag(victim,292)) if obs.kind(victim)==3 else 0
                self.fact(obs,'damage',source,victim=victim,victimController=obs.tag(victim,50)+1,
                    victimType=obs.kind(victim),sourceType=obs.kind(source),armorDamage=armor,healthDamage=amount-armor,
                    oldHealth=health,combat=frame['type']==1)

    def after(self,obs,row):
        self.track_treasure_fiend(obs,row)
        eid=row.get('entity',0)
        entity=obs.entities.get(eid,{})
        if row['op'] in ('full_entity','change_entity') or obs.tag(eid,49) in (2,3):
            entity.pop('observedVioletBonusState',None)
        if self.stack and (steal := self.stack[-1].get('violet_steal')):
            source = self.stack[-1]['source']
            if (steal['removed'] and row['op']=='tag_change' and row['tag']==49 and row['value']==1
                    and entity.get('cardId')=='JAIL_101e' and obs.tag(eid,202)==6
                    and (obs.tag(eid,40),obs.tag(eid,313),obs.tag(eid,1284),obs.tag(eid,50))
                        ==(source,source,124003,obs.tag(source,50))):
                for affected in (source,steal['victim']):
                    obs.entities[affected]['observedVioletBonusState'] = True
        well = entity.get('wellHandResidence')
        if well and (obs.tag(eid,49)!=3 or obs.tag(eid,50)!=well['owner'] or row['op']=='change_entity'):
            entity.pop('wellHandResidence',None)
        if row['op']=='full_entity' and row.get('tags',{}).get('49')==3 and len(self.stack)>=2:
            play, power=self.stack[-2:]
            source=power['source']
            if (play['type']==7 and power['type']==3 and play['source']==source
                    and obs.entities.get(source,{}).get('cardId')=='TIME_211t1'
                    and obs.kind(source)==39 and obs.tag(source,49)==1 and obs.tag(source,50)==obs.tag(eid,50)):
                entity['wellHandResidence']=dict(source=source,owner=obs.tag(eid,50),event=row['index'])
        if entity.get('cardId')=='CATA_452' and (
                row['op']=='tag_change' and row.get('tag')==48 and not row.get('definitionChange')
                or row['op'] in ('full_entity','show_entity','change_entity') and '48' in row.get('tags',{})):
            entity['spellweaver_cost_turn']=obs.tag(obs.game,20)
            entity['spellweaver_cost_auras'] = opposing_resistance_auras(obs, obs.tag(eid, 50))
            entity['spellweaver_cost_discount_actors'] = spellweaver_sinestra_discounts(obs, eid)
        if row['op']=='tag_change' and row.get('tag')==4727 and row.get('value')==0:
            obs.entities[row['entity']].pop('observedPrepare',None)
        if row['op']=='tag_change' and row.get('entity')==obs.game and row.get('tag')==20:
            self.turn_boundaries.add(row['value'])
            self.hero_power_turn_counts={eid:obs.tag(eid,394) for eid in obs.players.values()}
        if row['op']=='entities_chosen':
            c=row['control'];offer=obs.choice_offers.get((c['playerId'],c['choiceId']),{});source=offer.get('source',0)
            if offer.get('choiceType')!=1 and c.get('entities'):
                definition=obs.definition(source);tags=definition.get('tags',{})
                # A discover source plus a completed offered selection; mulligan and
                # choose-one sources are not counted. Mixed/unknown sources remain limited.
                discover=bool(obs.tag(source,415,tags.get('DISCOVER',0))) or obs.entities.get(source,{}).get('cardId')=='BE_257'
                if discover and all(x in offer.get('entities',[]) for x in c['entities']):
                    self.fact(obs,'discover_flag',source)['controller']=c['playerId']+1
                    for frame in self.stack:
                        if frame['source']==source:frame['discoverCompleted']=True
                else:self.unknown_discovery_turns.add((obs.tag(obs.game,20),c['playerId']))
        if row['op']=='full_entity' and row.get('tags',{}).get('49')==6 and self.stack and 'created' in self.stack[-1]:
            self.stack[-1]['created'].append(row['entity'])
        if row['op'] in ('full_entity','show_entity'):
            eid=row['entity']
            self.resolve_copy(obs,eid)
            for frame in self.stack:
                f=frame['fact']
                if f and frame['source']==eid and not f['cardId'] and row.get('cardId'):
                    f['cardId']=row['cardId'];f['controller']=obs.tag(eid,50)+1
                    f['tags']=copy.deepcopy(obs.entities[eid]['tags'])
                    if f['kind']=='play':f['cost']=obs.tag(eid,48)
        eid=row.get('entity',0)
        if eid and obs.kind(eid)!=6:
            previous=self.zones.get(eid,(0,0));current=(obs.tag(eid,49),obs.tag(eid,50)+1)
            if previous!=current:
                if previous[0]==3 and current[0]!=3:
                    obs.entities[eid].pop('observedPrepare',None)
                    obs.entities[eid].pop('observedCostEnchantments',None)
                if previous[0]==2 and current[0]==6:
                    void=next((f for f in reversed(self.stack) if f['type']==3
                               and obs.entities.get(f['source'],{}).get('cardId')=='JAIL_719'),None)
                    if void is not None: void.setdefault('voidCards',[]).append(eid)
                if previous[0]==2 and current[0]==3:
                    effect=next((f for f in reversed(self.stack) if f['type'] in (3,5)),None)
                    source=effect['source'] if effect else 0
                    cid=obs.entities.get(source,{}).get('cardId')
                    if effect and ((effect['type']==3 and cid=='BE_221') or
                                   (effect['type']==5 and cid=='BE_005' and effect.get('effectIndex')==0)):
                        obs.entities[eid].setdefault('observedCostEnchantments',[]).append(
                            {'cardId':'BE_221e2','source':source,'event':obs.index})
                if previous[0]==6 and current[0]!=6:
                    for e in obs.entities.values():
                        if eid in e.get('retainedEntities',[]):e['retainedEntities'].remove(eid)
                if current[0] in (4,5):
                    obs.entities[eid].pop('kalecDeckBuffs',None);obs.entities[eid].pop('kalecDeckSource',None)
                if current[0] == 1 and previous[0] != 1 and obs.kind(eid) == 4:
                    self.fact(obs, 'summon', eid)
                    if obs.tag(eid, 1336) == 1:
                        # A fresh Reborn entity must link to the same definition's
                        # witnessed death in this turn, not any summon or copy.
                        original = obs.tag(eid, 313)
                        death = next((f for f in reversed(self.facts) if f['kind'] == 'death'
                                      and f['entity'] == original and f['turn'] == obs.tag(obs.game, 20)), None)
                        if (death and death['cardId'] == obs.entities[eid]['cardId']
                                and death['controller'] == current[1] and obs.tag(original, 49) == 4):
                            self.fact(obs, 'reborn', original, returned=eid)
                        else:
                            self.incomplete.add('reborns')
                if previous[0] in (2,3):
                    self.fact(obs,'residence',eid,zone=previous[0],entered=False)['controller']=previous[1]
                if current[0] in (2,3):
                    self.fact(obs,'residence',eid,zone=current[0],entered=True)
                    if current[0]==3:self.fact(obs,'hand',eid,fromZone=previous[0])
                self.zones[eid]=current

    def track_treasure_fiend(self,obs,row):
        eid=row.get('entity',0)
        if not eid:return
        op=row['op'];tag=row.get('tag')
        if survivor := self.treasure_survivors.get(eid):
            source, held, marker, owner = survivor
            if (op == 'change_entity' or obs.tag(held,49) != 3 or obs.tag(held,50) != owner
                    or obs.tag(marker,49) != 1 or obs.tag(marker,40) != held
                    or obs.tag(marker,313) != source or obs.tag(marker,50) != owner
                    or obs.tag(marker,1284) != 129818):
                self.treasure_survivors.pop(held,None)
                self.treasure_survivors.pop(marker,None)
                entries=obs.entities[source]['observedTreasureFiendSurvivors']
                obs.entities[source]['observedTreasureFiendSurvivors']=[p for p in entries if p['marker']!=marker]
        if op=='tag_change' and tag==49 and row['value']!=3 and self.zones.get(eid,(0,0))[0]==3:
            for source in self.treasure_sources.pop(eid,()):
                pairs=obs.entities[source].get('observedTreasureFiendPairs',[])
                obs.entities[source]['observedTreasureFiendPairs']=[
                    p for p in pairs if eid not in (p['firstCard'],p['secondCard'])]
        frame=self.stack[-1] if self.stack else {}
        if 'treasureReceipts' in frame and op=='tag_change' and tag==2166 and eid==obs.players.get(frame['owner']):
            chosen=row['value']
            hand=sum(obs.tag(card,49)==3 and obs.tag(card,50)==frame['owner'] for card in obs.entities)
            frame['treasureReceipts'].append(dict(card=chosen,event=row['index'],hand=hand,
                inDeck=obs.tag(chosen,49)==2 and obs.tag(chosen,50)==frame['owner'],moves=[],activated=False))
        if 'treasureDraws' not in frame or obs.tag(eid,50)!=frame['owner']:return
        draws=frame['treasureDraws']
        markers=frame['treasureMarkers']
        if (op=='tag_change' and tag==49 or op=='show_entity') and self.zones.get(eid,(0,0))[0]!=obs.tag(eid,49):
            for draw in frame.get('treasureReceipts',()):
                if draw['card']==eid:
                    draw['moves'].append((self.zones.get(eid,(0,0))[0],obs.tag(eid,49),row['index']))
        if ((op == 'tag_change' and tag == 49 or op == 'show_entity')
                and obs.tag(eid, 49) == 3 and self.zones.get(eid, (0, 0))[0] == 2):
            if obs.tag(obs.players.get(frame['owner'],0),2166)==eid:draws.append(eid)
        elif (op == 'show_entity' and row.get('cardId') == 'BE_EVENT_103e'
              and eid in markers and obs.tag(eid, 313) == frame['source']
              and obs.tag(eid, 1284) == 129818 and obs.tag(eid, 40) in draws):
            # Some recordings publish the finished marker with ATTACHED instead
            # of exposing the paired hand card's internal glow transition.
            target = obs.tag(eid, 40)
            frame['treasureBindings'][target] = eid
            self.treasure_sources.setdefault(target, set()).add(frame['source'])
            if 'treasureNamedBindings' in frame:
                frame['treasureNamedBindings'].append((target,eid,row['index']))
        elif op=='full_entity' and obs.tag(eid,49)==6 and row.get('cardId') in ('','BE_EVENT_103e'):
            markers[eid]=0
        elif op=='tag_change' and tag==49 and row['value']==1 and eid in markers:
            markers[eid]=row['index']
        elif op=='tag_change' and tag==401 and row['value']==1 and eid in draws:
            # Native creates the marker and immediately sets EVIL_GLOW on its drawn physical card.
            marker=next((m for m,event in markers.items() if event==row['index']-1),None)
            if marker is not None:
                frame['treasureBindings'][eid]=marker
                self.treasure_sources.setdefault(eid,set()).add(frame['source'])

    def close_treasure_fiend_survivor(self,obs,frame):
        draws=frame.get('treasureReceipts',())
        markers=frame.get('treasureNamedBindings',())
        if len(draws)!=2 or len(markers)!=1 or frame.get('countered'):
            return
        first,burned=draws
        owner,source=frame['owner'],frame['source']
        held,marker,marker_event=markers[0]
        if (held!=first['card'] or held==burned['card'] or held in self.treasure_survivors
                or (first['hand'],burned['hand'])!=(9,10)
                or any(not draw['inDeck'] or draw['activated'] or len(draw['moves'])!=1 for draw in draws)
                or obs.tag(held,49)!=3 or obs.tag(held,50)!=owner or obs.tag(marker,49)!=1):
            return
        first_from,first_to,entry=first['moves'][0]
        burned_from,burned_to,exit_event=burned['moves'][0]
        if ((first_from,first_to,burned_from,burned_to)!=(2,3,2,4)
                or not first['event']<entry<burned['event']<exit_event<marker_event):
            return
        obs.entities[source].setdefault('observedTreasureFiendSurvivors',[]).append(
            dict(heldCard=held,burnedCard=burned['card'],marker=marker,firstDrawEvent=first['event'],
                 handEntryEvent=entry,burnDrawEvent=burned['event'],burnExitEvent=exit_event,markerEvent=marker_event))
        self.treasure_survivors[held]=self.treasure_survivors[marker]=(source,held,marker,owner)

    def resolve_copy(self,obs,source):
        original=obs.entities.get(source,{})
        if not original.get('cardId'):return
        for target in self.pending_copies.pop(source,[]):
            copy=obs.entities[target]
            copy['cardId']=original['cardId'];copy['hidden']=False
            copy['inheritedDeckOwner']=original.get('initialDeckOwner') or original.get('inheritedDeckOwner',0)
            copy['inferredIdentityEvidence']={'kind':'observed_retained_copy','source':source,'event':obs.index}
            for tag in ('202','48','47','45','192','190','194','189','197','363','685','791','1085'):
                if tag in original['tags']:copy['tags'][tag]=original['tags'][tag]

    def observe_hero_armor(self, obs, row):
        """Record positive public Armor deltas on the currently bound Hero."""
        entity = row['entity']
        turn = obs.tag(obs.game, 20)
        if not turn or row.get('definitionChange'):
            return
        if row.get('tag') == 27:
            player = next((pid for pid, controller in obs.players.items() if controller == entity), 0)
            former = obs.tag(entity, 27)
            hero = row['value']
            if not player or not former or former == hero:
                return
            if (obs.kind(former) != 3 or obs.kind(hero) != 3
                    or obs.tag(former, 50) != player or obs.tag(hero, 50) != player):
                self.armor_unverified_turns.add((turn, player))
                return
            old, new = obs.tag(former, 292), obs.tag(hero, 292)
        else:
            player = obs.tag(entity, 50)
            if (player not in obs.players or entity != obs.tag(obs.players[player], 27)
                    or obs.kind(entity) != 3):
                return
            hero = entity
            old = obs.tag(hero, 292)
            new = row['value'] if row['op'] == 'tag_change' else row['tags']['292']
        if old < 0 or new < 0:
            self.armor_unverified_turns.add((turn, player))
        elif new > old:
            fact = self.fact(obs, 'armor_gain', hero, amount=new-old, oldArmor=old, newArmor=new)
            fact.update(event=row['index'], controller=obs.players[player])

    def covers_previous_own_turn(self, obs, player):
        if not self.started:
            return False
        controller = obs.players[player]
        current = obs.tag(obs.game, 20)
        own_turns = {row['turn']: row['turnsTaken'] for row in obs.turn_starts
                     if row['controller'] == controller and row['turn'] <= current}
        played = obs.tag(controller, 20)
        if sorted(own_turns.values()) != list(range(1, played+1)):
            return False
        previous = max((turn for turn in own_turns if turn < current), default=None)
        return previous is None or ((previous, 0) not in self.unknown_play_turns
                                    and (previous, player) not in self.unknown_play_turns)

    def checkpoint(self,obs):
        complete_combat = (self.started and 'friendly_combat_count' not in self.incomplete
                           and not any('combat_receipts' in frame for frame in self.stack))
        turn=obs.tag(obs.game,20)
        paid_powers=Counter(f['controller'] for f in self.facts
                            if f['kind']=='hero_power_payment' and f['turn']==turn)
        return {'version':1,'adapterVersion':ADAPTER_VERSION,'coverage':[k for k in ('plays','casts','residences','damage','healing','deaths','summons','reborns') if self.started and k not in self.incomplete]
                + ['discoveries:'+str(pid+1) for pid in (1,2) if
                   any(f['kind']=='discover_flag' and f['turn']==obs.tag(obs.game,20) and f['controller']==pid+1 for f in self.facts)
                   or (self.started or obs.tag(obs.game,20) in self.turn_boundaries) and (obs.tag(obs.game,20),pid) not in self.unknown_discovery_turns]
                + ['casts_this_turn:'+str(pid+1) for pid in (1,2) if
                   (self.started or obs.tag(obs.game,20) in self.turn_boundaries)
                   and (obs.tag(obs.game,20),0) not in self.unknown_cast_turns
                   and (obs.tag(obs.game,20),pid) not in self.unknown_cast_turns]
                + ['plays_this_turn:'+str(pid+1) for pid in (1,2) if
                   obs.tag(obs.game,20) in self.turn_boundaries
                   and (obs.tag(obs.game,20),0) not in self.unknown_play_turns
                   and (obs.tag(obs.game,20),pid) not in self.unknown_play_turns]
                + [f'previous_own_turn_plays:{eid}' for pid,eid in obs.players.items()
                   if self.covers_previous_own_turn(obs,pid)]
                + [f'plays_cata_557:{eid}' for pid,eid in obs.players.items()
                   if self.started and not self.stack
                   and all(owner not in (0,pid) for _,owner in self.unknown_play_turns)
                   and not any(f['kind']=='play' and f['cardId']=='CATA_557' and f['controller']==eid
                               and not f.get('zone') for f in self.facts)]
                + [f'hero_power_this_turn:{eid}' for eid,uses in self.hero_power_turn_counts.items()
                   if not self.stack and (turn,eid) not in self.unverified_hero_power_turns
                   and obs.tag(eid,394)-uses==paid_powers[eid]]
                + [f'armor_this_turn:{eid}' for pid,eid in obs.players.items()
                   if self.started and obs.tag(obs.game,20) in self.turn_boundaries
                   and (obs.tag(obs.game,20),pid) not in self.armor_unverified_turns
                   and obs.kind(obs.tag(eid,27))==3 and obs.tag(obs.tag(eid,27),50)==pid]
                + [f'hero_damage_this_turn:{eid}' for pid,eid in obs.players.items()
                   if turn in self.turn_boundaries and not self.stack
                   and (turn,0) not in self.unverified_hero_damage_turns
                   and (turn,pid) not in self.unverified_hero_damage_turns
                   and obs.kind(obs.tag(eid,27))==3 and obs.tag(obs.tag(eid,27),50)==pid]
                + ['herald_progress:'+str(pid+1) for pid in (1,2)
                   if self.started and pid not in self.herald_unverified],
                'leylineUpgrades': {eid: self.leyline_upgrades[pid].copy() for pid, eid in obs.players.items()
                                    if self.started and not self.stack and pid not in self.leyline_unverified},
                'friendlyCombatCounts': self.combat_counts.copy() if complete_combat else {},
                'friendlyHeroCombatCounts': self.hero_combat_counts.copy() if complete_combat else {},
                'facts':copy.deepcopy(self.facts)}
