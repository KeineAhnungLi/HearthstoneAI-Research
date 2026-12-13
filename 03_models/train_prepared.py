"""Train the original DeckPolicy on a released historical prepared dataset."""
import argparse
import gzip
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'code'))

import torch
from train_deck_policy import train_one


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--epochs', type=int, default=6)
    parser.add_argument('--batch-size', type=int, default=48)
    parser.add_argument('--seed', type=int, default=1123)
    parser.add_argument('--device', choices=('cpu', 'cuda'), default='cpu')
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--width', type=int, choices=(32, 64, 128), default=128)
    parser.add_argument('--layers', type=int, default=2)
    args = parser.parse_args()
    torch.set_num_threads(args.threads)
    with gzip.open(args.dataset, 'rt', encoding='utf-8') as stream:
        bundle = json.load(stream)
    group = bundle['group']
    rows, manifest = bundle['prepared']
    train_one(group, args, prepared=(rows, manifest))


if __name__ == '__main__':
    main()
