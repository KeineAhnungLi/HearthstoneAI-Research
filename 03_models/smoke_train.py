"""Run the original packed BC Transformer trainer for one CPU epoch."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'samples/general-1213'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    subprocess.run([sys.executable, '-B', str(DATA / 'train.py'), '--data', str(DATA),
                    '--out', str(args.output.resolve()), '--epochs', '1',
                    '--device', 'cpu', '--threads', '2'], check=True)
    result = args.output / 'best.pt'
    if not result.is_file():
        raise RuntimeError('Expected a trained best.pt')
    print(json.dumps({'trained_checkpoint': str(result), 'scope': 'software smoke test'}))


if __name__ == '__main__':
    main()
