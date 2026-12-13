"""The lean-anything command line."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .unit import UnitError, find_unit

USAGE = """\
lean-anything: rewrite functions from Python, JavaScript, TypeScript or Ruby in Lean, checked
against the original at every step, then prove things about the code that runs.

  analyze FILE              what can be ported today, and what stays in Python (Python files)
  bridge FILE FN...         set up a unit: unit.json and a Lean package with stubs
  record UNIT               run the original and save what each call does
  diff UNIT                 replay every recorded case against the port
  props UNIT FN:PROP...     check properties against the original, then freeze them
  freeze UNIT               freeze the passing port as the reference for later rewrites
  gate UNIT                 the definition of done
  enable UNIT / disable UNIT  switch callers to the port, or back (Python units)
  selftest                  plant wrong ports and check that the gate refuses each
  doctor                    check that Lean and the languages' runtimes are set up

UNIT is a folder under lean-anything/ (its name, or its path). Run from your project's folder.
"""


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    test_cmd = None
    if "--" in argv:
        i = argv.index("--")
        argv, test_cmd = argv[:i], argv[i + 1 :]
    ap = argparse.ArgumentParser(prog="lean-anything", description=USAGE,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"lean-anything {__version__}")
    sub = ap.add_subparsers(dest="cmd", metavar="COMMAND")

    p = sub.add_parser("analyze", help="what can be ported today")
    p.add_argument("file")

    p = sub.add_parser("bridge", help="set up a unit")
    p.add_argument("file")
    p.add_argument("functions", nargs="+")
    p.add_argument("--name", help="the unit's name (default: the first function's)")
    p.add_argument("--types", action="append", metavar="SIGNATURE",
                   help='types for a function without annotations: "f(a: int, b: str) -> bool" '
                        '(also int64, uint8, ... for fixed-width integers)')
    p.add_argument("--force", action="store_true", help="set up an existing unit again (keeps Port.lean)")
    p.add_argument("--no-build", action="store_true")

    p = sub.add_parser("record", help="run the original and save what each call does")
    p.add_argument("unit")
    p.add_argument("--count", type=int, default=300, help="generated inputs per function (default 300)")
    p.add_argument("--seed", type=int)
    p.add_argument("--inputs", type=Path, help="a file of calls, one per line: {\"fn\": ..., \"args\": [tagged values]}")
    p.add_argument("--from-tests", action="store_true",
                   help="also record the calls the original's own tests make: give the test command after --")
    p.add_argument("--allow-dropped", action="store_true", help="leave out calls that time out or crash")

    p = sub.add_parser("diff", help="replay every recorded case against the port")
    p.add_argument("unit")
    p.add_argument("--limit", type=int, default=8, help="differences to show")

    p = sub.add_parser("props", help="check properties against the original, then freeze them")
    p.add_argument("unit")
    p.add_argument("props", nargs="+", metavar="FN:PROP")
    p.add_argument("--held-out", type=int, default=200, help="fresh inputs per function to check them on")
    p.add_argument("--seed", type=int)

    p = sub.add_parser("freeze", help="freeze the passing port as the reference")
    p.add_argument("unit")

    p = sub.add_parser("gate", help="the definition of done")
    p.add_argument("unit")
    p.add_argument("--seed", type=int, help="seed for the held-out inputs (default: random, printed)")
    p.add_argument("--held-out", type=int, default=200, help="fresh inputs per function (default 200)")
    p.add_argument("--recording-changed", action="store_true", help="accept a new recording (your decision)")
    p.add_argument("--props-changed", action="store_true", help="accept changed properties (your decision)")
    p.add_argument("--reference-changed", action="store_true", help="accept a re-frozen reference (your decision)")
    p.add_argument("--accept-known-diffs", type=int, metavar="N", help="accept N known differences (your decision)")
    p.add_argument("--no-baseline-update", action="store_true")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("enable", help="switch callers to the port")
    p.add_argument("unit")
    p.add_argument("--force", action="store_true", help="enable without a passing gate")
    p = sub.add_parser("disable", help="switch callers back to the original")
    p.add_argument("unit")

    p = sub.add_parser("selftest", help="plant wrong ports and check that the gate refuses each")
    p.add_argument("--keep", action="store_true", help="keep the scratch project")
    p.add_argument("--only", action="append", help="run only rows whose name contains this")

    sub.add_parser("doctor", help="check that Lean and the languages' runtimes are set up")

    a = ap.parse_args(argv)
    if a.cmd is None:
        ap.print_help()
        return 0
    if test_cmd is not None and not (a.cmd == "record" and a.from_tests):
        ap.error("only `record --from-tests` takes a command after --")
    try:
        return dispatch(a, test_cmd)
    except UnitError as e:
        print(f"lean-anything: {e}")
        return 1
    except (FileNotFoundError, ValueError) as e:
        print(f"lean-anything: {e}")
        return 1
    except KeyboardInterrupt:
        return 130


def dispatch(a, test_cmd) -> int:
    if a.cmd == "analyze":
        from .analyze import cmd_analyze
        if not a.file.endswith(".py"):
            print("analyze: reads Python files only. For other languages, start with bridge")
            return 1
        return cmd_analyze(a.file)
    if a.cmd == "bridge":
        from .bridge import cmd_bridge
        return cmd_bridge(a.file, a.functions, name=a.name, types=a.types, force=a.force, build=not a.no_build)
    if a.cmd == "doctor":
        from .doctor import cmd_doctor
        return cmd_doctor()
    if a.cmd == "selftest":
        from .selftest import cmd_selftest
        return cmd_selftest(keep=a.keep, only=a.only)
    unit = find_unit(a.unit)
    if a.cmd == "record":
        from .record import cmd_record
        if a.from_tests and not test_cmd:
            print("record: give the test command after --, for example: --from-tests -- -m pytest -q tests")
            return 1
        return cmd_record(unit, count=a.count, seed=a.seed, inputs=a.inputs,
                          from_tests=test_cmd if a.from_tests else None, allow_dropped=a.allow_dropped)
    if a.cmd == "diff":
        from .commands import cmd_diff
        return cmd_diff(unit, a.limit)
    if a.cmd == "props":
        from .commands import cmd_props
        return cmd_props(unit, a.props, held_out=a.held_out, seed=a.seed)
    if a.cmd == "freeze":
        from .commands import cmd_freeze
        return cmd_freeze(unit)
    if a.cmd == "gate":
        from .gate import Options, cmd_gate
        return cmd_gate(unit, Options(seed=a.seed, held_out=a.held_out, recording_changed=a.recording_changed,
                                      props_changed=a.props_changed, reference_changed=a.reference_changed,
                                      accept_known_diffs=a.accept_known_diffs,
                                      update_baseline=not a.no_baseline_update, as_json=a.json))
    if a.cmd in ("enable", "disable") and not unit.language.enable:
        print(f"{a.cmd}: switches callers in place for Python units only. A {unit.language.label} caller "
              "calls the port through bindings generated from the Lean package (see docs/new-language.md)")
        return 1
    if a.cmd == "enable":
        from .enable import cmd_enable
        return cmd_enable(unit, force=a.force)
    if a.cmd == "disable":
        from .enable import cmd_disable
        return cmd_disable(unit)
    raise AssertionError(a.cmd)


if __name__ == "__main__":
    sys.exit(main())
