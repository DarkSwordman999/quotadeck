"""QuotaDeck CLI and desktop entry point."""

import argparse
import json
from .storage import data_dir, Settings
from .service import collect_all
from .claude_hook import run_hook, install_hook, uninstall_hook


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=[
            "widget",
            "window",
            "availability",
            "demo",
            "demo-widget",
            "snapshot",
            "fcc-observe",
            "claude-hook",
            "install-claude-hook",
            "remove-claude-hook",
        ],
        nargs="?",
        default="widget",
    )
    args = parser.parse_args()
    if args.command == "claude-hook":
        run_hook()
    elif args.command == "install-claude-hook":
        print(install_hook())
    elif args.command == "remove-claude-hook":
        print(uninstall_hook())
    elif args.command == "fcc-observe":
        from .fcc_launch import start_observed_fcc
        start_observed_fcc(Settings.load(data_dir()).fcc_port)
    elif args.command == "snapshot":
        root = data_dir()
        results = collect_all(Settings.load(root), root)
        if "fcc" in results:
            from .telemetry import merge_observations
            results["fcc"] = merge_observations(results["fcc"], root)
        print(
            json.dumps(
                {key: value.to_dict() for key, value in results.items()},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        from .ui import run

        raise SystemExit(run(demo=args.command in ("demo","demo-widget"),mode="availability" if args.command=="availability" else "widget" if args.command in ("widget","demo-widget") else "window"))


if __name__ == "__main__":
    main()
