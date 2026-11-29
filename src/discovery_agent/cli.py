"""Dispatch the research namespace without changing legacy pilot arguments."""

import sys


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] == "research":
        from discovery_agent import research_cli

        return research_cli.main(args[1:])
    from discovery_agent import pilot

    return pilot.main(args)
