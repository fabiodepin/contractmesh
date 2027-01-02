"""Export bundled integrations to an explicitly selected new directory."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

from contractmesh.paths import templates_dir


def register_integrations(sub):
    parser = sub.add_parser("integrations", help="export optional planning integrations")
    parser.add_argument("integration", choices=["spec-kit", "superpowers"])
    parser.add_argument("destination", type=Path, help="new directory for inspection and installation")
    parser.set_defaults(func=export)


def export(args):
    source = templates_dir() / ("spec-kit" if args.integration == "spec-kit"
                                else "skills/contractmesh-decisions")
    destination = args.destination.absolute()
    try:
        # macOS aliases /var and /tmp. Accept resolved parent directories
        # while requiring the destination itself to be new.
        if destination.is_symlink():
            raise ValueError("Choose a new directory, not a symbolic link")
        shutil.copytree(source, destination)
    except (ValueError, OSError) as exc:
        print(f"Cannot export integration: {exc}", file=sys.stderr)
        return 1
    print(f"Exported {args.integration} to {destination}. Review the files before activation.")
    return 0
