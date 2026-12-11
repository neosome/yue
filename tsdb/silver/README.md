# Silver treebanks

The profiles here were treebanked by a language model, not by a speaker.
They are kept apart from `tsdb/gold`, which holds profiles a speaker has
been through. Use them to train the parse-ranking model and as a starting
point for checking; do not cite them as gold.

All choices were made in December 2026 by Claude Fable 5.2 (Anthropic),
working with Francis Bond. No speaker of Cantonese has checked them.

## Profiles

| Profile | Text | Items | Accepted | Rejected | Grammar |
|---|---|---|---|---|---|
| `tang` | examples of Jason Tang's guide (`tsdb/skeletons/tang`) | 352 | 303 | 23 | `de47235` |
| `ud` | UD Cantonese-HK, test set | 1,004 | 325 | 56 | `0471d80` |
| `hbl5` | Hambaanglaang stories 00001, 00007, 00117, 00136, 00260 | 98 | 47 | 5 | `0471d80` |
| `hbl223` | the other 223 Hambaanglaang stories; 95 of them treebanked | 7,609 | 902 | 254 | `086d709` |

Items that are neither accepted nor rejected either do not parse or were
left open (too many readings, or no decision).

## How they were made

1. **Forest.** Each profile was made with `mkprof` from a skeleton and
   parsed with `art -f` and
   `ace --rooted-derivations --udx --disable-generalization -O`
   (ACE 0.9.31), the settings FFTB needs.
2. **Choices through FFTB.** The choices were sent to a running `fftb`
   (0.9.31) with the HTTP calls its own web page makes
   (`/private/parse`, `/session`, `/comment`, `/save`). The profiles
   therefore hold ordinary FFTB decisions and can be opened and corrected
   in FFTB.
3. **What the model saw.** For each item: the sentence, a translation
   where there is one, and the trees FFTB shows (rule names with lexical
   types as leaves). The readings of an item were listed by choosing
   discriminants until one tree was left.
4. **Accept, reject, leave open.** An item is accepted when one reading
   is right in the grammar's own terms, rejected when no reading is, and
   left open when the model could not decide or there were too many
   readings to list (over 12 or over 30, by profile).
5. **A reason for every item.** The comment field of FFTB (the last
   field of the `tree` relation) starts with "Claude (not checked by a
   speaker)" or "Claude agent (not checked by a speaker)" and says in one
   line why the reading was chosen or what is wrong.
6. **Cleaning.** The `edge` relation (the packed forest) is emptied, as
   in the ERG's gold profiles. The profiles with the forest are in
   `out/tsdb/` of the `yue-cmn` repository, on the machine they were made
   on.

## Differences between the profiles

- **`tang`**: every parsed item was read. Choices follow Tang's English.
- **`ud`**: readings were first compared with the UD tree: fewest
  constituents that cross a UD word-with-dependents span, then agreement
  in the large part-of-speech classes. That decided 26 of the 125
  ambiguous items accepted; the model chose the rest from the trees. The
  187 accepted items with one reading that agrees with UD were not read.
- **`hbl5`**: every parsed item with up to 12 readings was read. Choices
  follow Hambaanglaang's English.
- **`hbl223`**: the profile holds every story not in `gold/hbl256` or
  `hbl5`. The 95 stories with the most parsed ambiguous items were
  treebanked (3,350 items, 1,397 with a parse, 1,184 with 1 to 12
  readings); the other 128 stories are in the profile but not annotated.
  The work was split over twelve Claude agents, each given about 100
  items and the same written conventions
  (`Notes/2026-12-10-hbl223-conventions-brief.md` in `yue-cmn`), in two
  passes:
  1. *Choosing.* For an item with several readings the agent saw the
     part where the trees differ and picked one, rejected all or left
     the item open. Two of the twelve parts (196 items) were done twice
     by independent agents: they agreed on 189 items, and on the reading
     in all 96 items where both picked among several. The 7 items they
     disagreed on are left open.
  2. *Whole-parse check.* For each of the 571 items accepted among
     several readings, a different agent saw the full chosen tree and
     answered keep or reject. 43 were rejected (7.5%); their comment
     starts "whole-parse check".
  Accepted in the end: 902 (374 with one reading, 528 chosen among
  several). The choices follow Hambaanglaang's English.

## Known weaknesses

- The choices are one model's, with the conventions it was given. Where a
  construction has two defensible analyses (verb + directional word,
  同 + person before a verb, where a final particle attaches), the
  conventions decide, and a speaker may decide otherwise. The notes below
  list the conventions so a whole class can be overruled at once.
- A single reading that looks right can still be wrong (a word in the
  wrong class with the same shape of tree).
- FFTB counts some trees it cannot build ("Reconstruction failed on that
  tree"); those readings could not be chosen.
- In `hbl223` the single-reading items (374 accepted) had one pass only.

## Rechecking

Open the profile with its forest in FFTB (from `out/` in `yue-cmn`):

    bash tools/fftb -g tsdb/yue-COMMIT.dat --browser \
      --webdir tools/acetools-x86-0.9.31/assets/ tsdb/PROFILE-COMMIT

After a grammar change, parse a new profile and carry the decisions over
with `fftb ... new --gold old --auto`. When a speaker has been through a
whole profile, move it to `tsdb/gold`.

Notes with the choices, the conventions and the rejected items are in
`Notes/` of the `yue-cmn` repository:
`2026-12-10-tang-silver-treebank.md`, `2026-12-10-ud-silver-treebank.md`,
`2026-12-10-hbl5-silver-treebank.md`,
`2026-12-10-hbl223-silver-treebank.md` (with the rejected items as a
worklist for the grammar, also as `2026-12-10-hbl223-rejected.tsv`).

## Training

The ranking model `yue.mem` is trained on `tsdb/gold` and the profiles
here with `scripts/train_ranker.py` of the `yue-cmn` repository:

    uv run --with numpy --with scipy scripts/train_ranker.py \
        tsdb/gold/hbl256 GRAMMAR.dat yue.mem \
        --also tsdb/silver/hbl5 --also tsdb/silver/hbl223 \
        --also tsdb/silver/tang --also tsdb/silver/ud \
        --generation 100

Only accepted items with more than one reading affect the model.  With
`--generation` the model is also trained on the generator's choices: for
each accepted item, its first 100 outputs from the semantics of the
treebanked analysis, with that analysis as the right one.  `GRAMMAR.dat`
is compiled with the model it replaces.
