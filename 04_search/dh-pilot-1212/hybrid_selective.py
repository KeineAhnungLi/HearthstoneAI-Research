"""V3 = selective interventions, same evaluation and proof code as v2."""
from hybrid_policy import Strategy
from hybrid_proof import panels,token,cn
from watfin_faces import face,judge

class Selective(Strategy):
    def __init__(self,deck,role,mode='selective',catalog=None):
        super().__init__(deck,role,'hybrid' if mode=='selective' else mode,catalog)
        self.conserve=mode=='selective' and role=='dh'
    def act(self,b,s,v,preferred):
        if not self.conserve:return super().act(b,s,v,preferred)
        frog=self.last_offer
        i,info=super().act(b,s,v,preferred)
        if frog and s.get('choice') and self.catalog:
            # Never fall back to a template id for a disputed Watfin offer. Use
            # visible names and stats only. A genuine Irida overrides +1/+1.
            faces=[face(c,'visibleRaces') for c in s['choice']['cards']]
            hit=judge(faces,self.catalog) if len(faces)==3 else None
            e,p,fields=panels(v['context'])
            if len(faces)==3 and len(v['context']['offers'])==3:
                seekers=[j for j,f in enumerate(faces) if f[0] in ('Irida, Sinseeker','Irida Sinseeker','伊莉达·寻罪')
                    and f in self.catalog.get(f[0],set()) and (not hit or j!=hit[0])]
                if seekers and self.m.void_n is None and p['self']['deck']>2:
                    pos=seekers[0];method='visible_key_card'
                elif hit is not None:pos=hit[0];method='visible_frog'
                else:
                    pos=max(range(3),key=lambda j:((faces[j][2] or 0)+(faces[j][3] or 0)-1.5*(faces[j][1] or 0),faces[j][0]))
                    method='visible_fallback'
                ref=v['context']['offers'][pos]
                found=[j for j,a in enumerate(v['legal_actions']) if a['selected']==[ref]]
                if len(found)==1:return found[0],dict(reason=method)
        c=info.get('comparison')
        if not c or not c['accepted'] or not c['options']:return i,info
        # Compare the leading continuation to the best continuation we actually
        # priced for the policy's first action. No extrapolation from missing rows.
        options=c['options'];chosen=options[0]
        baseline=next((row for row in options if row['labels'][0]==token(v,preferred)),None)
        if v['legal_actions'][preferred]['kind']=='end_turn':baseline=dict(labels=[],score=c['base'],terms=c['base_terms'])
        if i==preferred and not self.seq:return i,info
        # Retain original on uncertain marginal improvements. Don't charge for
        # a resource the baseline continuation spends as well. Values in the
        # same score units as "one extra card in hand".
        def reserve(row):
            labels=row['labels']
            names=[cn('GAME_005'),cn('TLC_902'),cn('TLC_630t')]
            return sum(w*sum('·'+name in l and l.startswith('打出') for l in labels)
                       for name,w in zip(names,(3.,.75,.5)) if name)
        why=None
        if baseline is None and i!=preferred:why='baseline_outside_panel'
        elif baseline and i!=preferred:
            gap=chosen['score']-baseline['score']
            spend=max(0.,reserve(chosen)-reserve(baseline)) if c['stage']=='tempo' else 0.
            threshold=(1.0+spend) if c['stage']=='tempo' else 3.0
            info['comparison']['advantage']=round(gap,3)
            info['comparison']['threshold']=threshold
            if gap<threshold:why='insufficient_advantage'
        if why:
            self.seq=[]
            info['reason']='preserve_policy'
            info['abstention']=why
            info['comparison']['accepted']=False
            return preferred,info
        return i,info
