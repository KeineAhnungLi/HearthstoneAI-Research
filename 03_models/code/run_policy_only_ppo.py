"""Run the existing online PPO trainer with policy control on both seats."""
import sys
from pathlib import Path

# The shared match interface imports the parent Hearthstone package's card manifest.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import dh_scale_ppo


def main():
    # Set the daily default before parsing so the regular batch/seed checks still apply.
    if not any(arg == "--games" or arg.startswith("--games=") for arg in sys.argv[1:]):
        sys.argv.extend(["--games", "10016"])
    args = dh_scale_ppo.args_from_cli()
    # This standalone process uses the same tool configuration for both the
    # rollout workers and the checkpoint protocol, including resume validation.
    dh_scale_ppo.TOOLS = dict(dh_scale_ppo.TOOLS, lethal=False, opponent_lethal=False,
                              turn_safety=False, opponent_turn_safety=False, auto_rank_tools=False)
    dh_scale_ppo.train(args)


if __name__ == "__main__":
    main()
