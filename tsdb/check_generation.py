"""Generation test: the grammar gives back the treebanked sentences.

Every accepted item of a treebank profile is parsed, the semantics (MRS)
of its treebanked analysis is given to the generator, and the outputs are
compared with the sentence the item started from.  Each item is counted
once:

    exact     the sentence is among the outputs
    marks     it is among them once punctuation marks are left out (the
              quotation and title marks are not generated, see trigger.mtr)
    other     there are outputs, none of them the sentence
    none      there is no output (no realisation, or time or memory ran out)

and, for the ranking model, how often the first output is the sentence.

The generator writes the tokens the grammar sees: 食唔々 for 食唔食 and
貓々AA for 貓貓.  They are written out before the comparison.

Usage, from the grammar's top directory:

    uv run --with pydelphin tsdb/check_generation.py            # tsdb/gold/*
    uv run --with pydelphin tsdb/check_generation.py tsdb/silver/tang
    uv run --with pydelphin tsdb/check_generation.py --dat yue.dat --show other

ACE is taken from the environment variable ACE, or `ace` on the path.
The exit status is 0: this is a report, there is no pass mark yet.
"""

import argparse
import logging
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from check_gold import GRAMMAR, gold_items, shape, top_rule
from delphin import ace

logger = logging.getLogger(__name__)

MARKS = re.compile(r"[。！？，、「」《》：…!?.,:“”‘’『』︰﹗]")
STATUSES = ("exact", "marks", "other", "none")


def spellings(tokens: str) -> set[str]:
    """Return the sentences a string of generated tokens can be written as.

    Args:
        tokens: One output of the generator, tokens separated by spaces.

    Returns:
        The strings without spaces, with A唔々 written as A唔A (and, for a
        word of several characters, also as its first character, 唔 and
        the word: 鍾唔鍾意) and A々AA as AA.
    """
    out = {""}
    for tok in tokens.split():
        doubled = re.fullmatch(r"(.+)々(?:AA|aa)", tok)
        a_not_a = re.fullmatch(r"(.+)唔々", tok)
        if doubled:
            forms = [doubled.group(1) * 2]
        elif a_not_a:
            word = a_not_a.group(1)
            forms = [word + "唔" + word]
            if len(word) > 1:
                forms.append(word[0] + "唔" + word)
        else:
            forms = [tok]
        out = {o + f for o in out for f in forms}
    return out


@dataclass
class Result:
    """What the generator gave for one item.

    Attributes:
        profile: The name of the item's profile.
        item: The item's number.
        text: The item's sentence.
        status: One of STATUSES.
        first: Whether the first output is the sentence.
        outputs: The generator's outputs, best first.
    """

    profile: str
    item: int
    text: str
    status: str = "none"
    first: bool = False
    outputs: list[str] = field(default_factory=list)


def generate(mrs: str, dat: Path, ace_bin: str, limits: tuple[int, int]) -> list[str]:
    """Generate from one MRS in a process of its own.

    Args:
        mrs: The semantics, as ACE writes it.
        dat: The compiled grammar.
        ace_bin: The ACE executable.
        limits: The largest number of outputs and the seconds allowed.

    Returns:
        The outputs, best first; none if ACE gave up or took too long.
    """
    count, seconds = limits
    command = [ace_bin, "-g", str(dat), "-e", "-n", str(count), f"--timeout={seconds}"]
    try:
        done = subprocess.run(
            command,
            check=False,
            input=mrs,
            capture_output=True,
            text=True,
            timeout=seconds + 30,
        )
    except subprocess.TimeoutExpired:
        return []
    return [line for line in done.stdout.splitlines() if line.strip()]


def judge(result: Result) -> None:
    """Set the status of a result from its outputs.

    Args:
        result: A result with its outputs filled in; changed in place.
    """
    if not result.outputs:
        return
    target = "".join(result.text.split())
    result.first = target in spellings(result.outputs[0])
    written = set().union(*(spellings(o) for o in result.outputs))
    if target in written:
        result.status = "exact"
    elif MARKS.sub("", target) in {MARKS.sub("", w) for w in written}:
        result.status = "marks"
    else:
        result.status = "other"


def check_profile(
    profile: Path, dat: Path, ace_bin: str, limits: tuple[int, int], jobs: int
) -> list[Result]:
    """Generate from the treebanked analysis of each accepted item.

    Args:
        profile: A treebank profile (item, parse, result, tree relations).
        dat: The compiled grammar.
        ace_bin: The ACE executable.
        limits: The largest number of outputs and the seconds allowed.
        jobs: The number of generator processes to run at a time.

    Returns:
        One result for each accepted item whose treebanked analysis the
        grammar still gives; the others are reported by check_gold.py.
    """
    results, semantics = [], []
    with ace.ACEParser(
        str(dat), cmdargs=["-n", "1000"], executable=ace_bin, stderr=subprocess.DEVNULL
    ) as parser:
        for item, text, gold in gold_items(profile):
            for reading in parser.interact(text).results():
                if shape(top_rule(reading.derivation())) == gold:
                    results.append(Result(profile.name, item, text))
                    semantics.append(reading["mrs"])
                    break
            else:
                logger.warning(
                    "%s item %d: treebanked analysis not found", profile, item
                )
    with ThreadPoolExecutor(jobs) as pool:
        outputs = pool.map(lambda m: generate(m, dat, ace_bin, limits), semantics)
        for result, out in zip(results, outputs, strict=True):
            result.outputs = out
            judge(result)
    return results


def main() -> int:
    """Command-line entry point.

    Returns:
        0.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "profiles", nargs="*", type=Path, help="profiles (default: tsdb/gold/*)"
    )
    parser.add_argument(
        "--dat", type=Path, help="compiled grammar (default: compile it)"
    )
    parser.add_argument("--limit", type=int, default=1000, help="outputs per item")
    parser.add_argument("--timeout", type=int, default=10, help="seconds per item")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    parser.add_argument(
        "--show", choices=STATUSES, action="append", default=[], help="list these items"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ace_bin = os.environ.get("ACE", "ace")
    profiles = args.profiles or sorted(
        p for p in (GRAMMAR / "tsdb" / "gold").iterdir() if p.is_dir()
    )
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
            results = check_profile(
                profile, dat, ace_bin, (args.limit, args.timeout), args.jobs
            )
            counts = Counter(r.status for r in results)
            logger.info(
                "%s: %d items, exact %d, but for marks %d, other %d, none %d; "
                "first output exact %d",
                profile,
                len(results),
                *(counts[s] for s in STATUSES),
                sum(r.first for r in results),
            )
            for r in results:
                if r.status in args.show:
                    best = r.outputs[0] if r.outputs else ""
                    logger.info(
                        "  %s %d %s: %s | %s", r.status, r.item, r.profile, r.text, best
                    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
