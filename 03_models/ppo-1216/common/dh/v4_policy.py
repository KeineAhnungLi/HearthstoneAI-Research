"""v4 offline controller. Unmodified v3 network, search, proof and gate controls."""
from dataclasses import dataclass
from contextlib import contextmanager
from hybrid_proof import match,token,cn,worth,digest
from hybrid_selective import Selective
from rank_panel import Panel,legal_stop
from rank_fit import load_scorer
from v4_view import PlanView
import hybrid_policy,rank_compare

@dataclass(frozen=True)
class Gate:
    early:float=.50
    closing:float=2.
    keep:bool=True
    end:bool=True

def premium(moves):
    return sum(w for _,_,label in moves if label.startswith('打出')
               for cid,w in [('GAME_005',3.),('TLC_902',.75),('TLC_630t',.5)]
               if cn(cid) and '·'+cn(cid) in label)

class Choices(Panel):
    finished=()
    def process(self,finished):
        super().process(finished)
        self.finished=tuple(finished)
    def choose(self,pref,choices,report,gate):
        # Compare typed actions, not the truncated top five display labels.
        v=self.root
        top=next((a for a in self.finished if a['moves']==choices),None)
        if not choices or not report['accepted'] or top is None:
            return [],dict(kind='no_override')
        if match(v,choices[0])!=top['path'][0]:return [],dict(kind='stale')
        base=max((a for a in self.finished if a['path'][0]==pref),key=lambda a:a['score'],default=None)
        passing=v['legal_actions'][pref]['kind']=='end_turn'
        if passing:base={'score':report['base'],'moves':[]}
        def ready(r):
            return bool(r and r.get('path') in self.leaves and r['score']>report['base']+.02
                        and (not self.mode or r['terms']['survival_margin']>0))
        take=top
        audit=dict(kind='best',top_score=top['score'],top=[m[2] for m in choices])
        if top['path'][0]!=pref:
            if not base:return [],dict(audit,kind='unpriced')
            delta=top['score']-base['score']
            reserve=0 if self.mode else max(0.,premium(choices)-premium(base['moves']))
            # Lower the margin only for complete deterministic proposals.
            cutoff=(gate.closing if self.mode else gate.early) if ready(top) else (3. if self.mode else 1.)
            threshold=cutoff+reserve
            audit.update(advantage=round(delta,5),threshold=threshold,reserve=reserve,baseline=base['score'])
            if delta<threshold:
                if not gate.keep or passing:return [],dict(audit,kind='keep_first')
                # Keep the exact first action, then its best fully priced safe continuation.
                take=max((a for a in self.finished if a['path'][0]==pref and ready(a)),
                         key=lambda r:r['score'],default=None)
                if not take or take['score']+1e-6<base['score']:
                    return [],dict(audit,kind='no_complete_baseline')
                audit['kind']='keep_route'
        seq=list(take['moves'])
        if ready(take) and gate.end:
            row=self.leaves[take['path']]
            seq.append((row['end_key'],row['stop_key'],'结束回合'))
        audit.update(planned=[m[2] for m in seq],complete=ready(take))
        return seq,audit

@contextmanager
def selecting(gate,score,seen):
    """The bridge runs a single match per process; only this decision is scoped."""
    saved=hybrid_policy.compare
    def compare(b,s,v,preferred,void,mode,cap=None):
        panel=Choices(v,mode,score)
        choices,report=rank_compare.compare(b,s,v,preferred,void,mode,cap,panel)
        seq,decision=panel.choose(preferred,choices,report,gate)
        if panel.audit:report['rank_audit']=panel.audit
        report['v4']=decision;report['accepted']=bool(seq)
        seen.append((panel,choices,preferred))
        return seq,report
    hybrid_policy.compare=compare
    try:yield
    finally:hybrid_policy.compare=saved

class RoutePolicy(Selective):
    def __init__(self,deck,catalog,scorer=None,gate=Gate()):
        super().__init__(deck,'dh','selective',catalog)
        self.score=scorer;self.gate=gate;self.reference=None
    def act(self,b,s,v,preferred,*,seen=None):
        if seen is None:seen=[]
        end_check=None;aligned=False;projection_error=None
        if self.seq and self.turn==s['turn'] and not self.proven:
            expected=self.seq[0]
            if match(v,expected) is None:
                try:
                    if self.reference is None:raise ValueError('Missing plan context')
                    projected=self.reference.view(b,s)
                    if projected['legal_actions']==v['legal_actions'] and match(projected,expected) is not None:
                        v=projected;aligned=True
                except ValueError as exc:
                    # Never relax a mismatch. Strategy discards stale moves and replans.
                    projection_error=str(exc)
            if expected[2]=='结束回合' and match(v,expected) is not None:
                # Do not force a pass after an unobserved result or through a fresh proof opportunity.
                if not legal_stop(v) or (len(v['legal_actions'])>1 and worth(v)):
                    self.seq=[];end_check='review'
                else:end_check='verified'
        if self.last_offer and s.get('choice'):
            return super().act(b,s,v,preferred)  # preserve the public Watfin choice handler
        with selecting(self.gate,self.score,seen):
            i,detail=hybrid_policy.Strategy.act(self,b,s,v,preferred)
        if 'comparison' in detail:
            self.reference=None
            if self.seq:
                try:self.reference=PlanView(b,s,v)
                except ValueError as exc:projection_error=str(exc)
        if end_check:detail['handoff']=end_check
        if aligned:detail['fair_projection']=True
        if projection_error:detail['projection_error']=projection_error
        return i,detail
