"""Regression test: the grammar still gives the treebanked analyses.

Every accepted item of a treebank profile is parsed again, and its
treebanked derivation must be among the analyses.  An item whose
treebanked analysis is gone is a regression: a change to the grammar has
removed an analysis that a treebanker chose.  The test also reports how
often the treebanked analysis is ranked first, which is information and
not a failure (the ranking model is trained on these profiles).

Derivations are compared by their rules, lexical entries and tokens;
edge numbers, scores and token details are ignored.

Usage, from the grammar's top directory:

    uv run --with pydelphin tsdb/check_gold.py                 # tsdb/gold/*
    uv run --with pydelphin tsdb/check_gold.py tsdb/silver/tang
    uv run --with pydelphin tsdb/check_gold.py --dat yue.dat   # do not compile

ACE is taken from the environment variable ACE, or `ace` on the path.
The exit status is 1 if any treebanked analysis is missing.  An item with
as many analyses as the limit, none of them the treebanked one, is
reported as not decided and does not fail the test: its analysis may be
beyond the limit.
"""

import argparse
import logging
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from delphin import ace, derivation, itsdb, tsql

logger = logging.getLogger(__name__)

GRAMMAR = Path(__file__).resolve().parent.parent


def shape(node: derivation.UDFNode | derivation.UDFTerminal) -> str:
    """Return a derivation as a bracketed string of rule and entry names.

    Args:
        node: The root of a derivation or one of its nodes.

    Returns:
        The string, with the tokens' forms as leaves and nothing else.
    """
    if isinstance(node, derivation.UDFTerminal):
        return node.form
    return "(" + node.entity + " " + " ".join(shape(d) for d in node.daughters) + ")"


def top_rule(tree: derivation.UDFNode) -> derivation.UDFNode:
    """Return the top rule of a derivation, below its root condition.

    Args:
        tree: A derivation as ACE or a profile gives it.

    Returns:
        The only daughter of a root node, or the tree itself.
    """
    return tree.daughters[0] if tree.is_root() else tree


def gold_items(profile: Path) -> list[tuple[int, str, str]]:
    """Read the accepted items of a treebank profile.

    Args:
        profile: A treebank profile (item, parse, result, tree relations).

    Returns:
        For each accepted item with a stored analysis: its number, its
        text and the shape of the treebanked derivation, by item number.
    """
    suite = itsdb.TestSuite(str(profile))
    rows = tsql.select("i-id i-input derivation where t-active > 0", suite)
    return sorted(
        (int(i_id), text, shape(top_rule(derivation.from_string(deriv))))
        for i_id, text, deriv in rows
    )


@dataclass
class Outcome:
    """What the check found in one profile.

    Attributes:
        total: The number of accepted items.
        first: Items whose treebanked analysis is ranked first.
        missing: One line for each item whose treebanked analysis is gone.
        undecided: One line for each item that reached the limit of
            analyses without showing its treebanked one.
    """

    total: int = 0
    first: int = 0
    missing: list[str] = field(default_factory=list)
    undecided: list[str] = field(default_factory=list)


def check_profile(profile: Path, dat: Path, ace_bin: str, limit: int) -> Outcome:
    """Parse the accepted items of a profile and look for their analyses.

    Args:
        profile: A treebank profile (item, parse, result, tree relations).
        dat: The compiled grammar.
        ace_bin: The ACE executable.
        limit: The largest number of analyses to ask ACE for.

    Returns:
        The counts and the items to report.
    """
    outcome = Outcome()
    with ace.ACEParser(
        str(dat),
        cmdargs=["-n", str(limit)],
        executable=ace_bin,
        stderr=subprocess.DEVNULL,
    ) as parser:
        for item, text, gold in gold_items(profile):
            outcome.total += 1
            results = parser.interact(text).results()
            shapes = (shape(top_rule(r.derivation())) for r in results)
            if next(shapes, None) == gold:
                outcome.first += 1
            elif gold in shapes:
                continue
            else:
                line = f"{profile.name} item {item} ({len(results)} analyses): {text}"
                (
                    outcome.undecided if len(results) >= limit else outcome.missing
                ).append(line)
    return outcome


def main() -> int:
    """Command-line entry point.

    Returns:
        0 if every treebanked analysis is found, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "profiles",
        nargs="*",
        type=Path,
        help="profiles to check (default: tsdb/gold/*)",
    )
    parser.add_argument(
        "--dat", type=Path, help="compiled grammar (default: compile it)"
    )
    parser.add_argument("--limit", type=int, default=1000, help="analyses per item")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ace_bin = os.environ.get("ACE", "ace")
    profiles = args.profiles or sorted(
        p for p in (GRAMMAR / "tsdb" / "gold").iterdir() if p.is_dir()
    )
    missing: list[str] = []
    undecided: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        dat = args.dat
        if dat is None:
            dat = Path(tmp) / "grammar.dat"
            ace.compile(
                GRAMMAR / "ace" / "config.tdl",
                dat,
                executable=ace_bin,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        for profile in profiles:
            outcome = check_profile(profile, dat, ace_bin, args.limit)
            logger.info(
                "%s: %d accepted items, treebanked analysis found in %d, ranked first in %d",
                profile,
                outcome.total,
                outcome.total - len(outcome.missing) - len(outcome.undecided),
                outcome.first,
            )
            missing += outcome.missing
            undecided += outcome.undecided
    for line in undecided:
        logger.warning(
            "NOT DECIDED (limit of %d analyses reached) %s", args.limit, line
        )
    for line in missing:
        logger.error("MISSING %s", line)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
