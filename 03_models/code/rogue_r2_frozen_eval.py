"""Compare three frozen checkpoints on identical original-test and prospective decisions."""
from collections import Counter
import gzip
import json
import torch

from coin_rogue_activation_search import LOCAL, ROGUE
from coin_rogue_road import digest
from deck_policy import PolicyRunner, encode
from train_deck_policy import evaluate


ROOT = LOCAL/'coin-rogue-r2-1125'
MODELS = {'A':ROGUE,'B':LOCAL/'coin-rogue-road/received/model'/ROGUE.parent.name/'best.pt',
          'D':ROOT/'received/model'/ROGUE.parent.name/'best.pt'}


def read(path):
    with gzip.open(path,'rt',encoding='utf-8') as stream:
        return json.load(stream)


def main():
    torch.set_num_threads(1)
    data, manifest = read(ROOT/'expanded.json.gz')['prepared']
    prospective = read(ROOT/'prospective49.json.gz')
    panels = {'original_test':(manifest['splits']['test']['sources'],data['test']),
              'prospective49':(prospective['sources'],prospective['rows'])}
    prior = Counter(r['input']['legal_actions'][r['label']]['kind'] for r in data['train'])
    models = {arm:PolicyRunner(path) for arm,path in MODELS.items()}
    vocab = models['A'].vocab
    if any(r.vocab!=vocab for r in models.values()):
        raise ValueError('Checkpoints must share the registered vocabulary')
    report = {'weights':{arm:digest(p) for arm,p in MODELS.items()},'panels':{}}
    for name,(sources,rows) in panels.items():
        by_recorder = {g['replay_id']:g['recorder'] for g in sources}
        encoded = [encode(r['input'],vocab,r['label']) for r in rows]
        panel = {'games':len(sources),'games_with_decisions':len(set(r['replay_id'] for r in rows)),'models':{}}
        for arm,runner in models.items():
            stats,preds = evaluate(runner.model,encoded,rows,'cpu',64,prior)
            recorder_correct,recorder_total = Counter(),Counter()
            for pred in preds:
                who = by_recorder[pred['replay_id']]
                recorder_correct[who] += int(pred['correct'])
                recorder_total[who] += 1
            panel['models'][arm] = {k:stats[k] for k in ('decisions','nll','top1','by_kind',
                                     'mulligan_cards','mulligan_per_card_accuracy','game_macro_top1')}
            panel['models'][arm].update(correct=sum(p['correct'] for p in preds),
                recorder={s:{'correct':recorder_correct[s],'total':recorder_total[s]} for s in recorder_total})
        report['panels'][name] = panel
    (ROOT/'frozen-evaluation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    for name,panel in report['panels'].items():
        print(name,[(k,s['correct'],s['decisions'],round(s['nll'],3)) for k,s in panel['models'].items()])


if __name__=='__main__':
    main()
