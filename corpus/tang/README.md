# Examples and vocabulary from Jason Tang's *Guide to Cantonese Grammar*

Extracted, with the author's permission, from the LaTeX source of Jason
Tang's *Guide to Cantonese Grammar* (draft; chapters 3–6 have examples).
The source itself is not in this repository.

| File | Contents |
|------|----------|
| `examples.tsv` | every example: id, section, layout, type (`s` sentence, `frag` phrase or word), well-formedness, text, segmented text, Jyutping, word gloss, translation, notes |
| `vocab.tsv` | vocabulary: form, Jyutping, gloss, guessed part of speech, source, sections, whether the form is already in `lexicon.tdl` |
| `vocab-to-check.tsv` | the vocabulary not yet in the grammar (2026-11-26), grouped by the question that has to be answered first, with an empty `decision` column; written by hand, not by the script |
| `../../tsdb/skeletons/tang/` | the examples as an [incr tsdb()] skeleton |
| `extract.py` | the script that produced all of the above |

Example ids are *chapter.number*, with a letter for sub-examples
(`3.6b`) or a row number for tables (`5.1-3`); `d1`–`d7` come from an
unfinished chapter and have no Jyutping.

In the skeleton, optional material in parentheses and alternatives
separated by a slash are expanded into separate items, and duplicates are
dropped.  Punctuation is kept, each mark as a token of its own.
Starred examples have `i-wf` 0 and no star in `i-input`.

## Things to know

* **Segmentation is automatic**: longest match against `lexicon.tdl` and
  the guide's vocabulary lists, with aspect markers, classifiers and
  numerals always split off.  It needs checking against the grammar's
  tokenisation.
* `source` in `vocab.tsv` says where an entry comes from: `list` (a
  vocabulary list), `text` (mentioned in the prose), `table` (a table of
  forms) or `example` (found only inside an example, so without a gloss
  unless it filled a whole cell).  `table` and `text` entries include
  some phrases.
* `pos_guess` is read off the wording of the gloss (`to …` is a verb,
  `counter for …` a classifier) and is empty otherwise.

## Regenerating

    python3 corpus/tang/extract.py PATH/TO/GUIDE
