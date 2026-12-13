"""Conservative version of the public Mage tactics. Inherit the frozen first pass."""
from copy import deepcopy
from tactics.policy import (Decision, hp, attack, instant, forecast, BURST, SETUPS, REMOVAL, RULESET)
class Precise(Decision):
    def __init__(self,mode='full'):
        super().__init__(mode)
        self.finish_turn=None
    def choose(self,obs,proposal):
        v=obs['input'];c=v['context'];acts=v['legal_actions'];mask=v['legal_mask']
        base=int(proposal['action_index'])
        if (c['phase']!='action' or c.get('activeSide')!='self' or c['ruleset']!=RULESET
            or len(acts)<2 or obs['turn_layer'].get('context_limitations')):
            return super().choose(obs,proposal)
        e={x['ref']:x for x in c['entities']}
        us,opp=c['players'];hero=opp['hero'];enemy=hp(e[hero]);life=hp(e[us['hero']])
        def source(i):return e.get(acts[i].get('source'),{})
        def card(i):return source(i).get('id')
        def target(i):return acts[i].get('target')
        legal=[i for i,a in enumerate(mask) if a]
        hand=[e[r] for r in us['hand']];our_board=[e[r]for r in us['field']if not e[r].get('dormant')]
        dh=e[hero].get('id','').startswith('HERO_10')
        # Never filter on remaining mana or a face target when a route could be
        # continued: free missiles, attacks via taunts and discounts all matter.
        old_deck=deepcopy(self.deck)
        d=super().choose(obs,proposal)
        original=d['index']
        def change(i,reason,**meta):
            if i!=original:
                self.deck=old_deck
                self.deck.update(c,us,hand)
                self.deck.commit(acts[i],source(i))
            return dict(index=i,reason=reason,public=d['public'],**meta)
        if d['reason'] in ('visible_finish','instant_lethal'):
            self.finish_turn=c['turn']
            return d
        currency=any(x.get('cost')==0 and x['id'] in BURST|SETUPS|{'GAME_005'} for x in hand)
        wall=any(e[r].get('taunt') for r in opp['field']) and any(x.get('atk') for x in our_board)
        follow=self.finish_turn==c['turn']
        if not opp.get('secretCount') and (follow or currency or wall or enemy<=12):
            exact=instant(obs,budget=260 if follow else 128)
            if exact:
                self.finish_turn=c['turn']
                return change(exact['index'],'instant_lethal',proof={k:exact[k] for k in ('nodes','line','damage')})
        if d['reason']=='modeled_finish':
            self.finish_turn=c['turn']
            return d
        # A projection is advisory: try to re-plan without the 1-mana gate for
        # free actions. Do not claim a proof or execute a stale action index.
        if follow and not opp.get('secretCount'):
            p=forecast(obs,base_index=base,budget=720)
            if p and p['now']['lethal_probability']==1 and p['by_action'][p['index']]['complete_within_scope']:
                return change(p['index'],'modeled_finish',forecast=dict(index=p['index'],why=p['reason'],
                    complete=p['complete_within_scope'],limits=p['limits'],continuation=True))
        # If removal is already acceptable to BC or deals with lifesteal, keep it.
        # Threat estimates intentionally have no hidden-hand features.
        q=d['public'];incoming=q['incoming'];margin=life-incoming
        if d['reason'] in ('reduce_pressure','buy_time','freeze_threat') and base!=original and not q['drain']:
            anchor=card(base) in ('CATA_458','BE_251','BE_EVENT_101','TLC_364','BE_270','JAIL_321','CATA_452')
            costs_ping=acts[original]['kind']=='hero_power' and hp(e.get(target(original),{}))>1
            # DH can present immediate hero/charge damage. A wide board alone
            # needn't justify dropping a planned draw, AoE setup or spell buff.
            allow=(dh and not (anchor and costs_ping and margin>6)) or margin<=0 or (
                margin<=4 and not costs_ping and not anchor)
            if not allow:
                return change(base,'bc',kept_against=d['reason'])
        if d['reason']=='refresh_draw' and acts[base]['kind']!='end_turn' and card(base) in ('TLC_364','CATA_458','CATA_452'):
            return change(base,'bc',kept_against=d['reason'])
        # Two mana for a ping can lose a setup step with a partially spent
        # spell discount. Compare cheaper nonlethal Seer activators first.
        if d['reason']=='activate_seer' and acts[base]['kind']=='hero_power':
            victim=e[target(base)]
            aura=sum(x.get('spellpower') or 0 for x in [*our_board,e[us['hero']]])
            cheap=[i for i in legal if acts[i]['kind']=='play' and target(i)==target(base) and
                card(i) in ('SW_108t','CORE_SW_108','CATA_485') and (source(i).get('cost')or 0)<2 and
                2+aura+(source(i).get('spellpower')or 0)<hp(victim)]
            if cheap and any(x['id']in ('JAIL_312','TLC_364','EX1_277','TIME_855','CATA_452')for x in hand):
                return change(min(cheap,key=lambda i:(card(i)=='CATA_485',source(i)['cost'])),'cheap_seer')
        return d
