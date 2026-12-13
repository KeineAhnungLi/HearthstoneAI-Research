"""Two distinct tools. Exact live-turn certificate first, conditional setup second."""
from burn_planner import plan_burn, RULESET
from burn_mage_turn import search_route
from collections import Counter

class MageTurn:
    def __init__(self):
        self.counters=Counter()
        self.pending=[]
        self.events=[]
        self.scanned=set()
        self.started=set()
    def decide(self,session,obs,proposal,step):
        inp=obs['input'];a=inp['legal_actions']; c=inp['context']; m=inp['legal_mask']
        bc=proposal['action_index']
        if c['phase']!='action' or c['activeSide']!='self' or c.get('ruleset')!=RULESET or obs['turn_layer']['context_limitations']:
            self.pending.clear();return bc
        entities={e['ref']:e for e in c['entities']}
        me,op=[next(p for p in c['players'] if p['side']==s) for s in ('self','opponent')]
        hero=entities[op['hero']]
        hp=hero['health']+(hero.get('armor') or 0)
        own=entities[me['hero']]; life=own['health']+(own.get('armor') or 0)
        turn=c['turn']
        def use(i,reason,**details):
            assert m[i]
            self.counters[reason]+=1
            if i!=bc:self.counters['changed']+=1
            self.events.append(dict(step=step,turn=turn,enemy_effective=hp,own_effective=life,bc=bc,selected=i,
                                    reason=reason,card=entities.get(a[i].get('source'),{}).get('id'),**details))
            return i
        # Follow only exact linear engine actions while a unique live handle still matches.
        if self.pending:
            t,handle=self.pending.pop(0)
            hits=[j for j,x in enumerate(session.raw['actions']) if x==handle and m[j]]
            if t==turn and len(hits)==1:return use(hits[0],'certified_follow')
            self.pending.clear();self.counters['stale_route']+=1
        if len(a)<2 or op.get('secretCount'):return bc
        key=(turn,hp,tuple(me['hand']),me['mana'],len(op['field']))
        if key in self.scanned:return bc
        self.scanned.add(key)
        board=sum(max(0,entities[k].get('atk') or 0) for k in me['field'])
        # Even at full enemy life, record the price of using damage now vs setting up.
        visible=tuple(me['hand'])
        origin={x['id'] for x in c.get('knownDeck',())}
        generated=[ref for ref in visible if entities[ref]['id'] in ('EX1_277','SW_108t','GAME_005')
                   and origin and entities[ref]['id'] not in origin]
        if turn not in self.started and me['mana']>=1 and hp>15:
            self.started.add(turn)
            try:
                s=plan_burn(obs,turns=2,max_nodes=180,known_foreign_refs=generated)
            except (KeyError,ValueError,TypeError,IndexError):
                s={}
            if s.get('status')=='modeled':
                current=s['current_turn']['lower']
                horizon=s['horizon']['lower']
                same=s['horizon']['by_root_action'].get(bc)
                self.counters['early_comparisons']+=1
                self.events.append(dict(step=step,turn=turn,reason='early_shadow',bc=bc,selected=bc,
                    damage_now=current['net_face_damage'],damage_over_two=horizon['net_face_damage'],
                    bc_over_two=same['lower']['net_face_damage'] if same else None,
                    limits=s['limits'],route=horizon['steps'],adversarial_response_simulated=False))
        if hp>max(13,board+me['mana']*4+5) and me['maxMana']<5 and not any(
            entities[ref].get('cost')==0 or entities[ref].get('spellpower') for ref in visible):return bc
        self.counters['engine_calls']+=1
        try:
            route,status=search_route(session.bridge,max_ms=1400,fixed_nodes=300,card_class='mage')
        except (KeyError, ValueError,RuntimeError,IndexError,TypeError):
            self.counters['certificate_error']+=1;return bc
        self.counters['engine_'+status]+=1
        if route:
            hits=[j for j,x in enumerate(session.raw['actions']) if x==route[0] and m[j]]
            if len(hits)==1:
                self.pending=[(turn,x) for x in route[1:]]
                return use(hits[0],'certified_start',length=len(route))
            self.counters['unmatched_certificate']+=1;return bc
        # Do not claim to solve the opponent's response. Consider only lethal setups and
        # give up on unknown targets, a dangerous public board, or incomplete search.
        if hp>23 or me['mana']<1:return bc
        try:
            result=plan_burn(obs,turns=2,max_nodes=480,assume_board_survives=False,known_foreign_refs=generated)
        except (ValueError,TypeError,KeyError,IndexError):
            self.counters['projection_error']+=1;return bc
        self.counters['projection_calls']+=1
        if result['status']!='modeled':self.counters['projection_fallback']+=1;return bc
        horizon=result['horizon']; current=result['current_turn']; best=horizon['lower']
        limits=result['limits']
        self.counters.update('limit_'+s for s in limits)
        if best['lethal_turn_offset']!=1 or current['lower']['lethal_turn_offset']==0 or not best['steps']:return bc
        plan=best['steps'];alt=plan[0]['root_action_index'];base=horizon['by_root_action'].get(bc)
        if alt is None or not m[alt] or alt==bc:return bc
        self.counters['different_setup']+=1
        reasons=[]
        if status!='no_lethal_in_scope':reasons.append('uncertain_live_search')
        if not base or base['upper']['lethal_turn_offset'] is not None:reasons.append('bc_unresolved_or_also_lethal')
        if not horizon['search_complete'] or not current['search_complete']:reasons.append('search_incomplete')
        if set(limits)-{'unknown_draw_or_choice','discover_choice_required'}:reasons.append('limits')
        if any(entities[r].get('atk',0) or entities[r].get('deathrattle') for r in op['field']) or life<=10:reasons.append('pressure')
        if any(x['kind']=='attack' and x.get('target')==op['hero'] and m[j] for j,x in enumerate(a)):reasons.append('attack_available')
        if a[bc]['kind']!='end_turn' and a[bc].get('target')!=op['hero']:reasons.append('different_purpose')
        if plan[0]['card'] not in ('CATA_458','CATA_EVENT_401','JAIL_312','TLC_364') and a[alt]['kind']!='end_turn':
            reasons.append('not_setup')
        if reasons:
            self.events.append(dict(reason='projection_only',step=step,turn=turn,bc=bc,selected=bc,proposal=alt,
                conditions=reasons,limits=limits,route=plan))
            return bc
        return use(alt,'conditional_setup',route=plan,bc_ceiling=base['upper']['net_face_damage'],
                   adversarial_response_simulated=False)
