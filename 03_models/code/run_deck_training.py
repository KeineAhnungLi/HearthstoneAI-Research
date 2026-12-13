"""Bootstrap for isolated Windows embedded Python; does not edit its environment."""
import runpy
import sys
from pathlib import Path

root=Path(__file__).resolve().parent
sys.path.insert(0,str(root))
runpy.run_path(str(root/'train_deck_policy.py'),run_name='__main__')
