"""Route a visible observation to an 80%-overlap deck-family model.

The submitted own deck must be supplied by the caller, never read from hidden
opponent state. Returns a recommendation; does not execute moves by itself.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from deck_policy import PolicyRunner


class FamilyPolicy:
    def __init__(self, directory, device='cpu'):
        self.directory=Path(directory);self.device=device;self.loaded={}
        self.results=json.loads((self.directory/'results.json').read_text('utf-8'))

    def recommend(self, observation, own_deck, class_name=None):
        counts=Counter()
        for card in own_deck:
            cid=card.get('id') or card.get('cardId');count=card.get('count')
            if not isinstance(cid,str) or not cid or not isinstance(count,int) or count<=0:
                raise ValueError('Own deck requires real card IDs and positive integer counts')
            counts[cid]+=count
        if sum(counts.values())!=30:raise ValueError('These models were trained on 30-card decks')
        candidates=[]
        for record in self.results:
            deck=record['deck']
            if class_name and deck['class_name']!=class_name:continue
            representative=Counter({c['cardId']:c['count'] for c in deck['cards']})
            overlap=sum((counts&representative).values())/max(sum(counts.values()),sum(representative.values()))
            if overlap>=deck.get('overlap_threshold',1.0):candidates.append((overlap,deck))
        if not candidates:raise ValueError('No trained deck family reaches the required overlap')
        overlap,deck=max(candidates,key=lambda c:c[0]);key=deck['class_name']+'-'+deck['fingerprint']
        if key not in self.loaded:self.loaded[key]=PolicyRunner(self.directory/key/'best.pt',self.device)
        inp=observation.get('input',observation)
        inp=dict(inp,context=dict(inp['context'],knownDeck=[{'id':k,'count':v} for k,v in sorted(counts.items())]))
        result=self.loaded[key].choose(inp)
        result.update(deck_family=key,overlap_to_representative=overlap)
        if 'turn_layer' in observation:
            result['handle']=observation['turn_layer']['handles'][result['action_index']]
        return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--models',required=True);p.add_argument('--input',required=True)
    p.add_argument('--deck',required=True);p.add_argument('--class-name',choices=['rogue','shaman']);p.add_argument('--device',default='cpu');p.add_argument('--output')
    a=p.parse_args();deck=json.loads(Path(a.deck).read_text('utf-8'));deck=deck.get('cards',deck) if isinstance(deck,dict) else deck
    result=FamilyPolicy(a.models,a.device).recommend(json.loads(Path(a.input).read_text('utf-8')),deck,a.class_name)
    text=json.dumps(result,ensure_ascii=False,indent=2)
    if a.output:Path(a.output).write_text(text,encoding='utf-8')
    else:print(text)
