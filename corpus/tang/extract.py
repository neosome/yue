#!/usr/bin/env python3
"""Extract examples and vocabulary from Jason Tang's *Guide to Cantonese Grammar*.

Reads the guide's LaTeX chapters and writes:

* ``examples.tsv`` -- every example, with Jyutping, gloss and translation
* ``vocab.tsv`` -- vocabulary lists, in-text mentions and unknown words
* a [incr tsdb()] skeleton (``item`` + ``relations``) for testing the grammar
* optionally, two derived LaTeX versions of the guide (``--latex``):
  ``v1`` numbers the examples with langsci-gb4e, ``v2`` also sets the
  examples as aligned gb4e glosses
* optionally, a consistency report on the source (``--report``)

Usage::

    python3 corpus/tang/extract.py local --latex local --report local/checks.md
"""

from __future__ import annotations

import argparse
import csv
import itertools
import re
import shutil
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
GRAMMAR = HERE.parent.parent

CJK = r"\u3400-\u9fff\uf900-\ufaff\u3007"
CJK_RE = re.compile(f"[{CJK}]")
SYL = r"[a-z]+[1-6]"
SYL_RE = re.compile(rf"\b{SYL}\b")
# One syllable, possibly with alternative pronunciations: aa6/a6
SYL_ALT_RE = re.compile(rf"\b{SYL}(?:/{SYL})*\b")
WORD_RE = re.compile(r"[A-Za-z]+[0-9]?")
FINAL_PUNCT = "。！？"
STRIP_PUNCT = "。，！？、「」"
PUNCT_SPLIT_RE = re.compile(rf"([{STRIP_PUNCT}])")
RULES = ("midrule", "cmidrule", "toprule", "bottomrule", "addlinespace")
RULE_RE = re.compile(rf"^\s*\\({'|'.join(RULES)})" r"(?:\([^)]*\))?(?:\{[^}]*\})?")
MULTICOL_RE = re.compile(r"\\multicolumn\{(\d+)\}\{[^}]*\}\{(.*)\}\s*$", re.DOTALL)
EXAMPLE_RE = re.compile(
    r"\\begin\{example\}\{([^}]*)\}(.*?)\\end\{example\}", re.DOTALL
)
HEADING_RE = re.compile(r"\\(chapter|section|subsection)\*?\{")

# Words the segmenter keeps apart even though the guide lists them as units:
# aspect markers, classifiers and numerals are separate tokens in the grammar.
SINGLETONS = "緊住開過咗完晒哂吓埋到極親嘅啲個隻架位本部杯碗對封件間零一二兩三四五六七八九十百千萬億"
# Forms not used to segment.  唔係 is a vocabulary entry that is a phrase
# for the grammar.  The others are words in the grammar's lexicon (都係
# "still", 唔同 "different", 講畀 "tell", 有啲 "somewhat", 一啲 and 一下
# as adverbs), but in every example of the guide they are two words (都 係
# "also is", 唔 同 "not with", 有 啲 "has some", 一 啲 人 "some people").
NOT_WORDS = {"唔係", "都係", "唔同", "講畀", "有啲", "一啲", "一下"}
# Words in the examples that no vocabulary list has, found by reading the
# segmenter's output; without them their characters are split or misjoined.
EXTRA_WORDS = {"文件", "完成", "分鐘", "阿明", "家明", "搞笑", "嘢", "中國", "鐘頭"}
# A calendar year is spelt digit by digit and is one token for the grammar.
YEAR_RE = re.compile(r"[零〇一二三四五六七八九]{4}年")
NUMERALS = "零〇一二兩三四五六七八九十百千萬億廿卅"
CONTRACTIONS = {"卅": 2}  # characters that stand for more than one syllable

# Layout of blocks the heuristics get wrong, keyed by example number.
#   igt   -- one sentence, one word (or phrase) per column
#   side  -- independent items side by side, one per column
#   list  -- one item per row (form, Jyutping, meaning)
#   table -- as igt for extraction, but kept as a table in v2
LAYOUT_OVERRIDES: dict[int, str] = {125: "side"}
# Blocks of single words that read better as a table than as glosses in v2.
KEEP_AS_TABLE = {54}


def clean(text: str) -> str:
    """Return *text* with its LaTeX markup reduced to plain characters."""
    text = text.replace("{*}", "*").replace(r"$\rightarrow$", "→")
    text = text.replace(r"\string^", "^").replace(r"\%", "%")
    text = re.sub(r"\\textit\{([^}]*)\}", r"\1", text)
    text = text.replace("``", '"').replace("''", '"').replace("`", "'")
    return re.sub(r"\s+", " ", text).strip()


def strip_comments(text: str) -> str:
    """Remove LaTeX comments, keeping escaped percent signs."""
    return re.sub(r"(?<!\\)%.*", "", text)


def kind(text: str) -> str:
    """Classify a cell: z (Chinese), j (Jyutping), e (English), m (mixed), ''."""
    text = clean(text)
    if not text.strip("=→* "):
        return ""
    words = WORD_RE.findall(text)
    syllables = [w for w in words if re.fullmatch(SYL, w)]
    if CJK_RE.search(text):
        return "m" if syllables else "z"
    if words and len(syllables) / len(words) >= 0.7:
        return "j"
    return "e"


@dataclass
class Row:
    """One table row: its cells, and the rules that precede it."""

    cells: list[str]
    pre: set[str]
    span: int = 1  # >1 when the row is a single \multicolumn cell
    offset: int = 0  # column the spanning cell starts in

    @property
    def kind(self) -> str:
        kinds = {kind(c) for c in self.cells} - {""}
        if self.span > 1 and kinds != {"j"}:
            return "X"
        for k in "zje":
            if kinds == {k}:
                return k.upper()
        return "M" if kinds else ""

    def cell(self, col: int) -> str:
        return self.cells[col] if col < len(self.cells) else ""


@dataclass
class Item:
    """One example: a sentence, phrase or word with its annotations."""

    zh: list[str]  # raw cells; a single cell unless the layout is igt
    jp: list[str] = field(default_factory=list)
    en: list[str] = field(default_factory=list)
    headers: list[list[str]] = field(default_factory=list)
    free: list[str] = field(default_factory=list)  # free translations
    notes: list[str] = field(default_factory=list)
    variants: list[str] = field(default_factory=list)  # alternative spellings
    ident: str = ""

    @property
    def starred(self) -> bool:
        return clean(self.zh[0]).startswith("*")

    @property
    def text(self) -> str:
        return "".join(clean(c) for c in self.zh).lstrip("*").strip()

    @property
    def jyutping(self) -> str:
        return " ".join(filter(None, (clean(c) for c in self.jp)))

    @property
    def gloss(self) -> str:
        return " ".join(filter(None, (clean(c) for c in self.en)))

    @property
    def translation(self) -> str:
        if self.free:
            return " ".join(clean(f).strip("()'") for f in self.free)
        return self.gloss

    @property
    def type(self) -> str:
        return "s" if self.text.rstrip(")」")[-1:] in FINAL_PUNCT else "frag"


@dataclass
class Block:
    """One example environment in the source."""

    number: int
    chapter: int
    section: str
    colspec: str
    raw: str
    rows: list[Row]
    local: int = 0  # number within the chapter, as printed
    layout: str = ""
    items: list[Item] = field(default_factory=list)


# ---------------------------------------------------------------- parsing


def parse_rows(body: str) -> list[Row]:
    """Split the body of a tabular into rows of cells."""
    rows, pending = [], set()
    for chunk in re.split(r"\\\\(?:\[[^\]]*\])?", strip_comments(body)):
        while match := RULE_RE.match(chunk):
            pending.add(match.group(1))
            chunk = chunk[match.end() :]
        if not chunk.strip():
            continue
        cells = [c.strip() for c in chunk.split("&")]
        row = Row(cells, pending)
        spans = [(i, MULTICOL_RE.match(c)) for i, c in enumerate(cells)]
        spans = [(i, m) for i, m in spans if m]
        if spans:
            index, match = spans[0]
            row.cells[index] = match.group(2).strip()
            if all(not c for i, c in enumerate(cells) if i != index):
                row.span, row.offset = int(match.group(1)), index
        rows.append(row)
        pending = set()
    return rows


def split_groups(rows: list[Row]) -> list[tuple[list[Row], list[Row]]]:
    """Split rows at \\addlinespace into (header rows, content rows) groups."""
    groups: list[list[Row]] = []
    for row in rows:
        if not groups or "addlinespace" in row.pre:
            groups.append([])
        groups[-1].append(row)
    result = []
    for group in groups:
        ruled = [i for i, r in enumerate(group) if r.pre & {"midrule", "cmidrule"}]
        cut = ruled[-1] if ruled else 0
        result.append((group[:cut], group[cut:]))
    return result


def split_stanzas(rows: list[Row]) -> list[list[Row]]:
    """Split content rows into stanzas, each starting at a new Chinese line."""
    stanzas: list[list[Row]] = []
    for row in rows:
        if row.kind == "Z" and (not stanzas or _has_jp(stanzas[-1])):
            stanzas.append([])
        if not stanzas:
            stanzas.append([])
        stanzas[-1].append(row)
    return stanzas


def _has_jp(rows: list[Row]) -> bool:
    return any(r.kind == "J" for r in rows)


def guess_layout(block: Block) -> str:
    """Guess how the columns and rows of a block relate to each other."""
    if block.number in LAYOUT_OVERRIDES:
        return LAYOUT_OVERRIDES[block.number]
    groups = split_groups(block.rows)
    content = [r for _, rows in groups for r in rows]
    if any(r.kind == "M" for r in content):
        return "list"
    if block.colspec.strip().startswith("r"):
        return "table"
    if any(headers for headers, _ in groups):
        return "igt"
    first = next((r for r in content if r.kind == "Z"), None)
    if first is None:
        return "list"
    filled = [clean(c) for c in first.cells if kind(c)]
    if len(filled) < 2:
        return "side"
    last_final = filled[-1].rstrip(")")[-1] in FINAL_PUNCT
    earlier_final = any(p in c for c in filled[:-1] for p in FINAL_PUNCT)
    return "igt" if last_final and not earlier_final else "side"


def column_runs(rows: list[Row]) -> list[list[int]]:
    """Return the runs of adjacent columns that have Chinese in them."""
    width = max(len(r.cells) for r in rows)
    used = [any(kind(r.cell(c)) for r in rows if r.kind == "Z") for c in range(width)]
    runs: list[list[int]] = []
    for col, flag in enumerate(used):
        if flag and (not runs or runs[-1][-1] != col - 1):
            runs.append([])
        if flag:
            runs[-1].append(col)
    return runs


def header_cells(headers: list[Row], cols: list[int]) -> list[list[str]]:
    """Pick the header cells that stand above the given columns."""
    result = []
    for row in headers:
        if row.span > 1:
            line = [row.cells[row.offset] if c == row.offset else "" for c in cols]
        else:
            line = [row.cell(c) for c in cols]
        if any(line):
            result.append(line)
    return result


def vertical_items(block: Block, joined: bool) -> list[Item]:
    """Read items from a block whose rows are Chinese / Jyutping / English."""
    items = []
    current_headers: list[Row] = []
    for headers, content in split_groups(block.rows):
        current_headers = headers or current_headers
        for stanza in split_stanzas(content):
            by_kind = defaultdict(list)
            for row in stanza:
                by_kind[row.kind].append(row)
            if not by_kind["Z"]:
                continue
            runs = column_runs(stanza)
            if not joined:
                runs = [[c] for run in runs for c in run]
            for n, cols in enumerate(runs):
                z_rows, j_rows, e_rows = by_kind["Z"], by_kind["J"], by_kind["E"]
                if not any(kind(z_rows[0].cell(c)) for c in cols):
                    continue
                item = Item(zh=[z_rows[0].cell(c) for c in cols])
                item.variants = ["".join(r.cell(c) for c in cols) for r in z_rows[1:]]
                if any(r.span > 1 for r in j_rows):
                    item.jp = [" ".join(r.cells[r.offset] for r in j_rows)]
                elif j_rows:
                    item.jp = [j_rows[0].cell(c) for c in cols]
                if e_rows:
                    item.en = [e_rows[0].cell(c) for c in cols]
                    notes = [" ".join(r.cell(c) for c in cols) for r in e_rows[1:]]
                    item.notes = [x for x in notes if x.strip()]
                if joined and n == 0:
                    item.headers = header_cells(
                        headers if items else current_headers, cols
                    )
                    item.free = [r.cells[r.offset] for r in by_kind["X"]]
                    if block.layout == "table" and e_rows:
                        item.free = [e_rows[0].cell(0).strip("= ")]
                items.append(item)
    return items


def split_mixed(cell: str) -> list[tuple[str, str]]:
    """Split a cell into (kind, text) parts, separating Chinese from Jyutping."""
    text = clean(cell)
    k = kind(cell)
    if k != "m":
        return [(k, text)]
    match = re.match(rf"^([^{CJK}]*)(.*?[{CJK})]+)\s+([a-z].*)$", text)
    if not match:
        return [("e", text)]
    return [
        ("", match.group(1)),
        ("z", match.group(1) + match.group(2)),
        ("j", match.group(3)),
    ]


def list_items(block: Block) -> list[Item]:
    """Read items from a block with one form / Jyutping / meaning per row."""
    items = []
    previous_gloss = ""
    for _, content in split_groups(block.rows):
        for row in content:
            parts = [p for c in row.cells for p in split_mixed(c)]
            row_gloss = next((t for k, t in parts if k == "e"), "")
            for i, (k, text) in enumerate(parts):
                if k != "z":
                    continue
                jp = (
                    parts[i + 1][1]
                    if i + 1 < len(parts) and parts[i + 1][0] == "j"
                    else ""
                )
                before = [p for p in parts[:i] if p[0] != ""]
                after = parts[i + 2 :] if jp else parts[i + 1 :]
                if before and before[-1][0] == "e":
                    gloss = before[-1][1]
                elif after and after[0][0] == "e":
                    gloss = after[0][1]
                else:
                    gloss = row_gloss
                lead = re.match(r"^[=→ ]*", text)
                marker = lead.group(0).strip()
                text = text[lead.end() :]
                if not gloss and marker:
                    gloss = previous_gloss
                gloss = gloss.strip("= ")
                items.append(Item(zh=[text], jp=[jp], en=[gloss]))
                previous_gloss = gloss or previous_gloss
    return items


def headings(text: str) -> list[tuple[int, str, str]]:
    """Return (position, level, title) for each heading in a chapter."""
    found = []
    for match in HEADING_RE.finditer(text):
        depth, end = 1, match.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            end += 1
        found.append(
            (match.start(), match.group(1), clean(text[match.end() : end - 1]))
        )
    return found


def chapter_files(source: Path) -> list[tuple[int, Path]]:
    """Return the guide's chapter files with their chapter numbers, in order."""
    return [(int(p.name[:2]), p) for p in sorted(source.glob("0[0-9] *.tex"))]


def read_blocks(source: Path) -> tuple[list[Block], dict[Path, list]]:
    """Parse every example block of every chapter, in document order."""
    blocks, spans = [], {}
    for chapter, path in chapter_files(source):
        text = path.read_text(encoding="utf-8")
        heads = headings(text)
        spans[path] = []
        for match in EXAMPLE_RE.finditer(text):
            section, sub = 0, 0
            for position, level, _ in heads:
                if position > match.start():
                    break
                if level == "section":
                    section, sub = section + 1, 0
                elif level == "subsection":
                    sub += 1
            label = ".".join(str(n) for n in (chapter, section, sub) if n)
            block = Block(
                number=len(blocks) + 1,
                chapter=chapter,
                section=label,
                colspec=match.group(1),
                raw=match.group(0),
                rows=parse_rows(match.group(2)),
            )
            block.local = len(spans[path]) + 1
            block.layout = guess_layout(block)
            if block.layout == "list":
                block.items = list_items(block)
            else:
                block.items = vertical_items(block, joined=block.layout != "side")
            for n, item in enumerate(block.items):
                item.ident = f"{block.chapter}.{block.local}{_suffix(block, n)}"
            blocks.append(block)
            spans[path].append((match.span(), block))
    return blocks, spans


def _suffix(block: Block, n: int) -> str:
    if len(block.items) == 1:
        return ""
    if block.layout in ("list", "table"):
        return f"-{n + 1}"
    return _letters(n)


def _letters(n: int) -> str:
    return (_letters(n // 26 - 1) if n >= 26 else "") + "abcdefghijklmnopqrstuvwxyz"[
        n % 26
    ]


def read_draft(source: Path) -> list[Item]:
    """Read the examples of the unfinished chapter, which has no Jyutping."""
    path = source / "different_things.tex"
    if not path.exists():
        return []
    paragraphs = [p.strip() for p in path.read_text(encoding="utf-8").split("\n\n")]
    items = []
    for i, paragraph in enumerate(paragraphs):
        if not paragraph.startswith(r"\example"):
            continue
        item = Item(zh=[paragraph[len(r"\example") :]], ident=f"d{len(items) + 1}")
        following = paragraphs[i + 1 : i + 3]
        if following and not following[0].startswith("\\"):
            item.en = [following[0]]
        if len(following) > 1 and following[1].startswith("(lit."):
            item.notes = [following[1]]
        items.append(item)
    return items


# ------------------------------------------------------------- vocabulary


@dataclass
class Entry:
    """A vocabulary entry gathered from one or more places in the guide."""

    orth: str
    jyutping: str
    glosses: list[str] = field(default_factory=list)
    sources: set[str] = field(default_factory=set)
    sections: list[str] = field(default_factory=list)


class Vocabulary:
    """Vocabulary entries keyed by form and pronunciation."""

    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], Entry] = {}

    def add(self, orth: str, jp: str, gloss: str, source: str, section: str) -> None:
        orth, jp, gloss = orth.strip(), jp.strip(" ."), clean(gloss).strip(" .")
        if not CJK_RE.search(orth):
            return
        for form, reading in pair_variants(orth, jp):
            entry = self.entries.setdefault((form, reading), Entry(form, reading))
            if gloss and gloss not in entry.glosses:
                entry.glosses.append(gloss)
            entry.sources.add(source)
            if section not in entry.sections:
                entry.sections.append(section)

    def compounds(self, stems: set[str], words: set[str]) -> set[str]:
        """Return words mentioned in the text that are not phrases.

        A form counts as a phrase when it can be split into shorter known
        words, unless the grammar has it as a word itself.

        Args:
            stems: Forms used for segmentation (the hand-built lexicon).
            words: Every form in the grammar's lexicons.
        """
        known = stems | self.words({"list"}) | set(SINGLETONS)
        kept = set()
        for word in sorted(self.words({"text"}), key=len):
            if word in words or (len(word) <= 4 and not splits(word, known | kept)):
                kept.add(word)
        return kept

    def words(self, sources: set[str]) -> set[str]:
        return {
            e.orth
            for e in self.entries.values()
            if e.sources & sources and re.fullmatch(f"[{CJK}]+", e.orth)
        }


def splits(word: str, known: set[str]) -> bool:
    """Say whether *word* can be split into two or more known words."""
    return any(
        word[:i] in known and (word[i:] in known or splits(word[i:], known))
        for i in range(1, len(word))
    )


def alternatives(text: str) -> list[str]:
    """Expand slash-separated alternatives, e.g. 上個禮拜/星期."""
    parts = [p.strip() for p in text.split("/")]
    if len(parts) == 2 and parts[0].endswith("禮拜") and parts[1] == "星期":
        parts[1] = parts[0][:-2] + "星期"
    return [p for p in parts if p]


def pair_variants(orth: str, jp: str) -> list[tuple[str, str]]:
    """Pair up slash-separated spellings with slash-separated readings."""
    forms = alternatives(orth)
    grouped = len(SYL_ALT_RE.findall(jp))
    if any(syllable_count(CJK_RE.findall(form)) == grouped for form in forms):
        return [(form, jp) for form in forms]  # aa6/a6: one syllable, two ways
    readings = [r.strip() for r in jp.split("/")]
    if len(forms) == len(readings) and len(forms) > 1:
        head = readings[0].split()
        fixed = []
        for form, reading in zip(forms, readings):
            missing = len(CJK_RE.findall(form)) - len(reading.split())
            fixed.append(
                " ".join(head[:missing] + reading.split()) if missing > 0 else reading
            )
        return list(zip(forms, fixed))
    return [(form, jp) for form in forms]


VOCAB_ENV_RE = re.compile(
    r"\\begin\{vocab\}(.*?)\\end\{vocab\}"
    r"|\\textbf\{Vocabulary\}\s*\\begin\{enumerate\}(.*?)\\end\{enumerate\}",
    re.DOTALL,
)
MENTION_RE = re.compile(
    rf"((?:\([{CJK}]+\))?[{CJK}][{CJK}/()]*)\s*\(((?:[^()]|\([^()]*\))*)\)"
    r"(?:\s*`([^'\n]+)'|:\s*([^.\n]+))?"
)
BARE_MENTION_RE = re.compile(rf"([{CJK}]+)\s+\\textit\{{((?:{SYL}\s*)+)\}}")


def read_vocabulary(source: Path, blocks: list[Block]) -> Vocabulary:
    """Collect vocabulary lists, word lists and in-text mentions."""
    vocab = Vocabulary()
    for number, path in chapter_files(source):
        chapter = str(number)
        text = strip_comments(path.read_text(encoding="utf-8"))
        for match in VOCAB_ENV_RE.finditer(text):
            for line in (match.group(1) or match.group(2)).split(r"\item")[1:]:
                left, _, gloss = clean(line).partition(" - ")
                for orth, jp in re.findall(r"([^()\s/][^()]*?)\s*\(([^)]*)\)", left):
                    vocab.add(orth.strip(" /"), jp, gloss, "list", chapter)
        prose = EXAMPLE_RE.sub(" ", VOCAB_ENV_RE.sub(" ", text))
        for orth, inner, quoted, described in MENTION_RE.findall(prose):
            inner = clean(inner)
            if not SYL_RE.search(inner):
                continue
            jp, gloss = re.match(r"^([a-z0-9 /()]*)[;,]?\s*(.*)$", inner).groups()
            vocab.add(
                orth, jp, gloss.strip("'") or quoted or described, "text", chapter
            )
        for orth, jp in BARE_MENTION_RE.findall(prose):
            vocab.add(orth, jp, "", "text", chapter)
    for block in blocks:
        if block.layout == "list":
            for item in block.items:
                vocab.add(item.text, item.jyutping, item.gloss, "table", block.section)
    return vocab


def grammar_stems(pattern: str = "lexicon*.tdl") -> set[str]:
    """Return the orthographic forms in the grammar's lexicons.

    Args:
        pattern: Which lexicon files to read; ``lexicon.tdl`` alone is the
            hand-built lexicon, without the generated ``lexicon-auto.tdl``.
    """
    stems: list[str] = []
    for path in sorted(GRAMMAR.glob(pattern)):
        lexicon = path.read_text(encoding="utf-8")
        stems += re.findall(r'STEM < "([^"]+)" >', lexicon)
    return {s.strip() for s in stems if CJK_RE.search(s)}


# ----------------------------------------------------------- segmentation


@dataclass
class Unit:
    """One character of an example with the punctuation attached to it."""

    char: str
    pre: str = ""
    post: str = ""


class Segmenter:
    """Longest-match segmenter over the grammar's and the guide's words."""

    def __init__(self, words: set[str]) -> None:
        self.words = (words - NOT_WORDS) | EXTRA_WORDS | set(SINGLETONS)
        self.words = {w for w in self.words if len(w) == 1 or set(w) - set(NUMERALS)}
        self.longest = max(5, *(len(w) for w in self.words))

    def is_word(self, form: str) -> bool:
        """Say whether a string of characters is a word the segmenter knows."""
        return form in self.words or bool(YEAR_RE.fullmatch(form))

    @staticmethod
    def units(text: str) -> list[Unit]:
        """Split text into characters, attaching punctuation to neighbours."""
        units, prefix = [], ""
        for token in re.findall(rf"[{CJK}]|[A-Za-z0-9,.^%-]+|\S", text):
            if CJK_RE.match(token) or token[0].isalnum():
                units.append(Unit(token, prefix))
                prefix = ""
            elif token in "(「" or not units:
                prefix += token
            else:
                units[-1].post += token
        return units

    def segment(self, text: str) -> list[list[Unit]]:
        """Segment text into words, each a list of units."""
        units = self.units(text.lstrip("*"))
        words, i, unknown = [], 0, False
        while i < len(units):
            for size in range(min(self.longest, len(units) - i), 0, -1):
                span = units[i : i + size]
                broken = any(u.post for u in span[:-1]) or any(u.pre for u in span[1:])
                if not broken and self.is_word(chars(span)):
                    words.append(span)
                    unknown = False
                    break
            else:
                size, span = 1, units[i : i + 1]
                latin = not CJK_RE.match(span[0].char)
                if unknown and not latin and not span[0].pre and not words[-1][-1].post:
                    words[-1].extend(span)
                else:
                    words.append(span)
                unknown = not latin
            i += size
        return words


def chars(word: list[Unit]) -> str:
    """Return the characters of a segmented word, without punctuation."""
    return "".join(u.char for u in word)


def show(word: list[Unit]) -> str:
    """Return the surface string of a segmented word, with its punctuation."""
    return "".join(u.pre + u.char + u.post for u in word)


def unknown_words(blocks: list[Block], seg: Segmenter) -> Counter[str]:
    """Count the words of the examples that the segmenter does not know."""
    counts: Counter[str] = Counter()
    for block in blocks:
        for item in block.items:
            for cell in item.zh:
                for word in seg.segment(clean(cell)):
                    form = chars(word)
                    if not seg.is_word(form) and CJK_RE.search(form):
                        counts[form] += 1
    return counts


def syllable_count(chars: Iterable[str]) -> int:
    """Count the syllables that *chars* stand for (卅 is a contraction of two)."""
    return sum(CONTRACTIONS.get(c, 1) for c in chars)


def syllables_for(jp: str, count: int) -> list[str]:
    """Split Jyutping into syllables, to match *count* characters if possible.

    A slash joins alternative pronunciations of one syllable (aa6/a6)
    unless that leaves too few syllables, as in cam4 jat6/kam4 jat6.
    """
    grouped = SYL_ALT_RE.findall(jp)
    return grouped if len(grouped) == count else SYL_RE.findall(jp)


def align(words: list[list[Unit]], jp: str) -> list[str] | None:
    """Return the Jyutping of each word, or None if the counts differ."""
    chars = [u for w in words for u in w]
    expected = syllable_count(u.char for u in chars)
    syllables = syllables_for(jp, expected)
    if len(syllables) != expected or not all(CJK_RE.match(u.char) for u in chars):
        return None
    result, i = [], 0
    for word in words:
        size = syllable_count(u.char for u in word)
        reading = " ".join(syllables[i : i + size])
        if word[0].pre.endswith("(") and word[-1].post.startswith(")"):
            reading = f"({reading})"
        result.append(reading)
        i += size
    return result


def expansions(item: Item) -> list[str]:
    """Expand optional (parenthesised) parts and slash alternatives."""
    options = []
    for n, cell in enumerate(item.zh):
        text = clean(cell).lstrip("*") if n == 0 else clean(cell)
        cell_options = []
        for alternative in alternatives(text) or [""]:
            pieces = re.split(r"\(([^()]*)\)", alternative)
            optional = range(1, len(pieces), 2)
            for keep in itertools.product((True, False), repeat=len(optional)):
                chosen = dict(zip(optional, keep))
                cell_options.append(
                    "".join(p for i, p in enumerate(pieces) if chosen.get(i, True))
                )
        options.append(cell_options)
    return [" ".join(filter(None, combo)) for combo in itertools.product(*options)]


def tokenise(text: str, segmenter: Segmenter) -> str:
    """Segment a cell-separated string into space-separated tokens.

    Each punctuation mark is kept as a token of its own.
    """
    tokens = []
    for cell in text.split():
        for n, piece in enumerate(PUNCT_SPLIT_RE.split(cell)):
            if n % 2:
                tokens.append(piece)
            else:
                words = segmenter.segment(piece)
                tokens += [chars(w) for w in words]
    return " ".join(t for t in tokens if t)


# ----------------------------------------------------------------- output


def write_examples(
    path: Path, blocks: list[Block], draft: list[Item], seg: Segmenter
) -> None:
    """Write one row per example to a TSV file."""
    with path.open("w", encoding="utf-8", newline="") as handle:
        out = csv.writer(handle, delimiter="\t", lineterminator="\n")
        out.writerow(
            [
                "id",
                "section",
                "layout",
                "type",
                "wf",
                "text",
                "segmented",
                "jyutping",
                "gloss",
                "translation",
                "notes",
            ]
        )
        rows = [(i, b.section, b.layout) for b in blocks for i in b.items]
        rows += [(i, "draft", "side") for i in draft]
        for item, section, layout in rows:
            notes = [clean(n) for n in item.notes]
            notes += [f"also written {clean(v)}" for v in item.variants]
            out.writerow(
                [
                    item.ident,
                    section,
                    layout,
                    item.type,
                    0 if item.starred else 1,
                    item.text,
                    tokenise(expansions(item)[0], seg),
                    item.jyutping,
                    item.gloss if layout in ("igt", "table") else "",
                    item.translation,
                    " ".join(notes),
                ]
            )


def write_skeleton(
    path: Path, blocks: list[Block], draft: list[Item], seg: Segmenter
) -> int:
    """Write a [incr tsdb()] skeleton with one item per distinct string."""
    path.mkdir(parents=True, exist_ok=True)
    shutil.copy(path.parent / "mrs" / "relations", path / "relations")
    seen: set[str] = set()
    lines = []
    items = [i for b in blocks for i in b.items] + draft
    for item in items:
        texts = expansions(item) + [clean(v) for v in item.variants]
        wf = 0 if item.starred else 1
        for text in texts:
            tokens = tokenise(text, seg)
            if not tokens or tokens in seen:
                continue
            seen.add(tokens)
            fields = [
                len(lines) + 1,
                f"Tang:{item.ident}",
                "",
                "",
                1,
                item.type,
                tokens,
                "",
                "",
                "",
                wf,
                len(tokens.split()),
                item.translation.replace("@", " "),
                "Jason Tang",
                "2026-11-23",
            ]
            lines.append("@".join(str(f) for f in fields))
    (path / "item").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines)


def add_example_words(
    vocab: Vocabulary,
    blocks: list[Block],
    seg: Segmenter,
    stems: set[str],
    unknown: Counter[str],
) -> None:
    """Add to the vocabulary the words found only inside examples."""
    known = {orth for orth, _ in vocab.entries}
    for block in blocks:
        for item in block.items:
            for n, cell in enumerate(item.zh):
                words = seg.segment(clean(cell))
                readings = align(words, clean(item.jp[n]) if n < len(item.jp) else "")
                for i, word in enumerate(words):
                    form = chars(word)
                    if form in known or not (form in stems or form in unknown):
                        continue
                    whole = (
                        len(words) == 1 and block.layout == "igt" and n < len(item.en)
                    )
                    vocab.add(
                        form,
                        readings[i].strip("()") if readings else "",
                        clean(item.en[n]) if whole else "",
                        "example",
                        block.section,
                    )


def write_vocabulary(path: Path, vocab: Vocabulary, stems: set[str]) -> None:
    """Write the vocabulary."""
    with path.open("w", encoding="utf-8", newline="") as handle:
        out = csv.writer(handle, delimiter="\t", lineterminator="\n")
        out.writerow(
            [
                "orth",
                "jyutping",
                "gloss",
                "pos_guess",
                "source",
                "sections",
                "in_grammar",
            ]
        )
        read = {e.orth for e in vocab.entries.values() if e.jyutping}
        for entry in vocab.entries.values():
            if not entry.jyutping and entry.orth in read:
                continue  # the same word has an entry with its reading
            gloss = "; ".join(entry.glosses)
            out.writerow(
                [
                    entry.orth,
                    entry.jyutping,
                    gloss,
                    guess_pos(gloss),
                    ",".join(sorted(entry.sources)),
                    ",".join(entry.sections),
                    "yes" if entry.orth in stems else "",
                ]
            )


def guess_pos(gloss: str) -> str:
    """Guess a part of speech from the way a gloss is worded."""
    if gloss.startswith("counter for"):
        return "classifier"
    if gloss.startswith("to "):
        return "verb"
    return ""


# ------------------------------------------------------------------ LaTeX

V1_PREAMBLE = r"""
% Numbered examples (langsci-gb4e); the example itself is still a table
\usepackage{langsci-gb4e}
\renewenvironment{example}
  {\begin{exe}\ex\begin{tabular}[t]}
  {\end{tabular}\end{exe}}
"""

V2_PREAMBLE = (
    V1_PREAMBLE
    + r"""
% Glosses with a header line: \glosshead{n} before \gll... sets the first
% n lines in \glossheadfont and draws a rule under them, as in a table.
\makeatletter
\newcommand{\glossheadfont}{\upshape}
\newcount\gh@lines
\newcommand{\gh@rule}[1]{\ifnum\gh@lines=#1\relax
  \nointerlineskip\kern1pt\hrule height\lightrulewidth\kern3pt\fi}
\newcommand{\gh@patch}[1]{%
  \patchcmd{#1}{\box\wordone}{\box\wordone\gh@rule{1}}{}{\PackageError{guide}{patch failed}{}}%
  \patchcmd{#1}{\box\wordtwo}{\box\wordtwo\gh@rule{2}}{}{\PackageError{guide}{patch failed}{}}}
\gh@patch{\threesent}\gh@patch{\foursent}\gh@patch{\fivesent}
\apptocmd{\gl@stop}{\global\gh@lines=0
  \global\let\eachwordone\upshape\global\let\eachwordtwo\upshape}{}{}
\newcommand{\glosshead}[1]{\global\gh@lines=#1\relax
  \global\let\eachwordone\glossheadfont
  \ifnum#1>1 \global\let\eachwordtwo\glossheadfont\fi}
\makeatother
"""
)


def gloss_word(text: str) -> str:
    """Protect a cell so gb4e treats it as one word."""
    text = text.strip()
    return f"{{{text}}}" if not text or " " in text else text


def gloss_line(cells: list[str]) -> str:
    """Return one line of a gloss; a lone braced word needs a second pair."""
    words = [gloss_word(c) for c in cells]
    if len(words) == 1 and words[0].startswith("{"):
        words = [f"{{{words[0]}}}"]
    return " ".join(words) + r"\\"


PUNCT_TAIL_RE = re.compile(rf"^(.*?)([{STRIP_PUNCT}]+)$")


def thin_spaces(jyutping: str) -> str:
    """Join the syllables of one word with thin spaces."""
    return re.sub(r"\s+", r"\\,", jyutping.strip())


def split_punctuation(
    rows: list[list[str]], zh: int, en: int | None = None
) -> list[list[str]]:
    """Give sentence punctuation a column of its own.

    *zh* is the index of the row with the Chinese text and *en* that of
    the English one, whose punctuation moves to the same column.
    """
    result: list[list[str]] = [[] for _ in rows]
    for col in range(len(rows[zh])):
        cells = [row[col].strip() if col < len(row) else "" for row in rows]
        match = PUNCT_TAIL_RE.match(cells[zh])
        split = match is not None and bool(match.group(1))
        marks = ["" for _ in rows]
        if split:
            cells[zh], marks[zh] = match.groups()
            if en is not None and cells[en][-1:] in (".", ",", "!", "?"):
                cells[en], marks[en] = cells[en][:-1], cells[en][-1]
        for line, cell in zip(result, cells):
            line.append(cell)
        if split:
            for line, mark in zip(result, marks):
                line.append(mark)
    return result


def item_tex(item: Item, layout: str, seg: Segmenter) -> tuple[str, list[str]]:
    """Return the judgement and the lines of one example in gb4e markup."""
    star = "*" if item.starred else ""
    zh = [re.sub(r"^(\{\*\}|\*)", "", item.zh[0])] + item.zh[1:]
    lines = []
    if layout == "igt" and len(zh) > 1:
        rows = item.headers + [zh]
        if any(c.strip() for c in item.jp):
            rows.append([thin_spaces(c) for c in item.jp])
        has_en = any(c.strip() for c in item.en)
        if has_en:
            rows.append(item.en)
        rows = split_punctuation(
            rows, len(item.headers), len(rows) - 1 if has_en else None
        )
        if item.headers:
            lines.append(rf"\glosshead{{{len(item.headers)}}}")
        if len(rows) > 1:
            lines.append("\\g" + "l" * len(rows) + " " + gloss_line(rows[0]))
            lines += ["    " + gloss_line(r) for r in rows[1:]]
        else:
            lines.append(" ".join(rows[0]))
        tail = item.free + item.notes
    else:
        words = seg.segment(clean(zh[0]))
        readings = align(words, item.jyutping)
        if readings:
            rows = [[show(w) for w in words], [thin_spaces(r) for r in readings]]
            rows = split_punctuation(rows, 0)
            lines.append(r"\gll " + gloss_line(rows[0]))
            lines.append("    " + gloss_line(rows[1]))
        else:
            lines.append(zh[0] + (r"\\" if item.jyutping else ""))
            if item.jyutping:
                lines.append(item.jp[0])
        tail = item.variants + [e for e in item.en if e.strip()] + item.notes
    if tail:
        lines.append(r"\glt " + (r"\\" + "\n").join(tail))
    return star, lines


def block_tex(block: Block, seg: Segmenter) -> str:
    """Return a block as a gb4e example, or unchanged if it is a table."""
    if block.layout in ("list", "table") or block.number in KEEP_AS_TABLE:
        return block.raw
    parts = [item_tex(item, block.layout, seg) for item in block.items]
    out = []
    nested = len(parts) > 1
    if nested:
        out.append(r"\ea")
    for n, (star, lines) in enumerate(parts):
        command = r"\ea" if n == 0 else r"\ex"
        body = "\n".join(lines)
        out.append(f"{command}[{star}]{{{body}}}" if star else f"{command} {body}")
    out.append(r"\z")
    if nested:
        out.append(r"\z")
    return "\n".join(out)


def write_latex(source: Path, target: Path, spans: dict, seg: Segmenter) -> None:
    """Write the v1 (numbered) and v2 (numbered and glossed) versions."""
    main = (source / "main.tex").read_text(encoding="utf-8")
    anchor = "% Editing"
    numbered = V1_PREAMBLE.strip() in main  # the source is already numbered
    for version, preamble in (("v1", V1_PREAMBLE), ("v2", V2_PREAMBLE)):
        out = target / version
        out.mkdir(parents=True, exist_ok=True)
        for extra in source.glob("*.png"):
            shutil.copy(extra, out / extra.name)
        if numbered:
            preamble = preamble.replace(V1_PREAMBLE, "")
        patched = main
        if preamble.strip():
            patched = main.replace(anchor, preamble.strip() + "\n\n" + anchor)
        (out / "main.tex").write_text(patched, encoding="utf-8")
        for _, path in chapter_files(source):
            text = path.read_text(encoding="utf-8")
            if version == "v2":
                for (start, end), block in reversed(spans[path]):
                    line_start = text.rfind("\n", 0, start) + 1
                    indent = text[line_start:start]
                    indent = indent if not indent.strip() else ""
                    new = block_tex(block, seg).replace("\n", "\n" + indent)
                    text = text[:start] + new + text[end:]
            (out / path.name).write_text(text, encoding="utf-8")


# ----------------------------------------------------------------- report


def write_report(
    path: Path, blocks: list[Block], vocab: Vocabulary, unknown: Counter[str]
) -> None:
    """Report places where characters and Jyutping do not line up."""
    readings: dict[str, Counter] = defaultdict(Counter)
    where: dict[tuple[str, str], list[str]] = defaultdict(list)
    mismatched, toneless = [], []

    def record(text: str, jp: str, label: str) -> None:
        chars = CJK_RE.findall(text)
        expected = syllable_count(chars)
        syllables = syllables_for(jp, expected)
        bare = [w for w in re.findall(r"[a-z]+[0-9]?", jp) if not re.fullmatch(SYL, w)]
        if bare:
            toneless.append(f"- ({label}) {text} — {jp} — `{' '.join(bare)}`")
        if not jp or "/" in text or re.search(r"[A-Za-z0-9]", text):
            return
        if expected != len(syllables):
            mismatched.append(
                f"- ({label}) {text} — {jp} — {len(chars)} characters, "
                f"{len(syllables)} syllables"
            )
            return
        rest = iter(syllables)
        for char in chars:
            size = CONTRACTIONS.get(char, 1)
            options = [s.split("/") for s in itertools.islice(rest, size)]
            for combo in itertools.product(*options):
                reading = " ".join(combo)
                readings[char][reading] += 1
                where[char, reading].append(label)

    for block in blocks:
        for item in block.items:
            record(item.text, item.jyutping, f"ex. {item.ident}")
    for entry in vocab.entries.values():
        if entry.sources & {"list", "text"}:
            record(entry.orth, entry.jyutping, f"vocab ch. {entry.sections[0]}")

    lines = [
        "# Automatic consistency checks",
        "",
        "Examples are cited as chapter.number, as numbered in the v1 and v2 PDFs.",
        "",
        "## Characters and syllables do not match in number",
        "",
        *mismatched,
        "",
        "## Jyutping syllables without a tone",
        "",
        *toneless,
        "",
        "## Characters with more than one reading",
        "",
        "Many of these are correct (tone change, different words);",
        "the rarer reading is listed with where it occurs.",
        "",
    ]
    for char, counts in sorted(readings.items()):
        if len(counts) < 2:
            continue
        (common, _), *rest = counts.most_common()
        for syllable, _ in rest:
            places = ", ".join(dict.fromkeys(where[char, syllable]))
            lines.append(f"- {char}: usually {common}, but {syllable} in {places}")
    lines += ["", "## Words not in any vocabulary list (automatic segmentation)", ""]
    lines.append(" ".join(f"{w} ({n})" for w, n in unknown.most_common()))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """Run the extraction."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "source", type=Path, help="directory with the guide's .tex files"
    )
    parser.add_argument(
        "--out", type=Path, default=HERE, help="where to write the TSV files"
    )
    parser.add_argument(
        "--skeleton",
        type=Path,
        default=GRAMMAR / "tsdb" / "skeletons" / "tang",
        help="where to write the test suite skeleton",
    )
    parser.add_argument(
        "--latex", type=Path, help="write v1/ and v2/ under this directory"
    )
    parser.add_argument("--report", type=Path, help="write a consistency report here")
    args = parser.parse_args()

    blocks, spans = read_blocks(args.source)
    draft = read_draft(args.source)
    vocab = read_vocabulary(args.source, blocks)
    stems = grammar_stems()
    hand = grammar_stems("lexicon.tdl")
    parts = stems | EXTRA_WORDS | set(SINGLETONS)
    hand |= {w for w in stems - hand if not splits(w, parts)}
    segmenter = Segmenter(hand | vocab.words({"list"}) | vocab.compounds(hand, stems))

    write_examples(args.out / "examples.tsv", blocks, draft, segmenter)
    count = write_skeleton(args.skeleton, blocks, draft, segmenter)
    unknown = unknown_words(blocks, segmenter)
    if args.report:
        write_report(args.report, blocks, vocab, unknown)
    add_example_words(vocab, blocks, segmenter, stems, unknown)
    write_vocabulary(args.out / "vocab.tsv", vocab, stems)
    if args.latex:
        write_latex(args.source, args.latex, spans, segmenter)

    layouts = Counter(b.layout for b in blocks)
    print(f"{len(blocks)} example blocks: {dict(layouts)}")
    print(
        f"{sum(len(b.items) for b in blocks) + len(draft)} examples, {count} test items"
    )
    print(f"{len(vocab.entries)} vocabulary entries")


if __name__ == "__main__":
    main()
