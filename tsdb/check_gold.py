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
The exit status is 1 if any treebanked analysis is missing.
"""

import argparse
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from delphin import ace, derivation, itsdb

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
    if tree.entity.startswith("root") and len(tree.daughters) == 1:
        return tree.daughters[0]
    return tree


def compile_grammar(ace_bin: str, out: Path) -> None:
    """Compile the grammar this file belongs to.

    Args:
        ace_bin: The ACE executable.
        out: The grammar image to write.

    Raises:
        RuntimeError: If ACE fails or writes no image.
    """
    done = subprocess.run(
        [ace_bin, "-G", str(out), "-g", str(GRAMMAR / "ace" / "config.tdl")],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0 or not out.exists():
        raise RuntimeError("ACE could not compile the grammar:\n" + done.stderr[-2000:])


def check_profile(
    profile: Path, dat: Path, ace_bin: str, limit: int
) -> tuple[int, int, list[str]]:
    """Parse the accepted items of a profile and look for their analyses.

    Args:
        profile: A treebank profile (item, parse, result, tree relations).
        dat: The compiled grammar.
        ace_bin: The ACE executable.
        limit: The largest number of analyses to ask ACE for.

    Returns:
        The number of accepted items, the number whose treebanked analysis
        is ranked first, and one line for each item whose treebanked
        analysis is missing.
    """
    suite = itsdb.TestSuite(str(profile))
    accepted = {int(t["parse-id"]) for t in suite["tree"] if int(t["t-active"]) > 0}
    gold = {
        int(r["parse-id"]): shape(top_rule(derivation.from_string(r["derivation"])))
        for r in suite["result"]
    }
    items = {int(p["parse-id"]): int(p["i-id"]) for p in suite["parse"]}
    text = {int(i["i-id"]): i["i-input"] for i in suite["item"]}
    first, missing = 0, []
    with ace.ACEParser(
        str(dat),
        cmdargs=["-n", str(limit)],
        executable=ace_bin,
        stderr=subprocess.DEVNULL,
    ) as parser:
        wanted = sorted(accepted & set(gold))
        for parse_id in wanted:
            item = items[parse_id]
            results = parser.interact(text[item]).results()
            shapes = [shape(top_rule(r.derivation())) for r in results]
            if gold[parse_id] not in shapes:
                missing.append(
                    f"{profile.name} item {item} ({len(shapes)} analyses): {text[item]}"
                )
            elif shapes[0] == gold[parse_id]:
                first += 1
    return len(wanted), first, missing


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
    all_missing: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        dat = args.dat
        if dat is None:
            dat = Path(tmp) / "grammar.dat"
            compile_grammar(ace_bin, dat)
        for profile in profiles:
            total, first, missing = check_profile(profile, dat, ace_bin, args.limit)
            logger.info(
                "%s: %d accepted items, treebanked analysis found in %d, ranked first in %d",
                profile,
                total,
                total - len(missing),
                first,
            )
            all_missing += missing
    for line in all_missing:
        logger.error("MISSING %s", line)
    return 1 if all_missing else 0


if __name__ == "__main__":
    sys.exit(main())
