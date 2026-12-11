# Cantonese HPSG

This is a computational grammar of Cantonese, developed by Joanna Sio.



## Treebanks and regression test

`tsdb/gold` holds profiles treebanked by a speaker, `tsdb/silver` profiles
treebanked by a language model (see `tsdb/silver/README.md`).  The parse
ranking model `yue.mem` is trained on both.

After changing the grammar, check that it still gives every treebanked
analysis (needs ACE 0.9.31, as `ace` on the path or in the variable `ACE`):

    uv run --with pydelphin tsdb/check_gold.py                    # tsdb/gold
    uv run --with pydelphin tsdb/check_gold.py tsdb/silver/tang   # one profile

The script compiles the grammar, parses the accepted items and fails if a
treebanked analysis is no longer among the analyses of its item.

## Generation

The grammar generates as well as parses (`ace -g yue.dat -e`, with an MRS
on standard input).  To see how far, generate from the treebanked
analysis of every accepted item and compare with its sentence:

    uv run --with pydelphin tsdb/check_generation.py tsdb/gold/hbl256 tsdb/silver/*/

On 2026-12-10, of the 1,595 treebanked items, 1,351 came back with their
own sentence among the outputs, 186 more apart from punctuation marks, 10
with other sentences only and 48 with none; the first output was the
sentence for 837.

What makes it work, and what to keep in mind when changing the grammar:

- **Trigger rules** (`trigger.mtr`).  A lexical entry with no relation
  (an aspect marker, 嘅, a punctuation mark) is only used by the
  generator if a rule there names it.  A new entry of that kind needs a
  rule.
- **Relations of rules.**  A relation that a rule adds must be in its
  `C-CONT`, which is where the generator looks for it.
- **Nothing may repeat for free.**  A word or rule that adds no relation
  and can apply to its own output (咗 after 咗) is tried without end.
- **The property mapping** (`semi.vpm`).  The generator accepts an output
  that says more than the input.  The mapping reads an aspect value of
  the input as exactly that value, and no value as no marker or no
  question.
- **Generic entries.**  Those with a CARG (numerals, years, days) are
  listed in `ace/config.tdl` and generated; an unknown word whose
  predicate is made from the word is not.
- **Tokens.**  The outputs are the grammar's tokens: 食唔々 for 食唔食,
  貓々AA for 貓貓.  `check_generation.py` shows how to write them out.

Not generated: quotation and title marks.  The grammar lets them stand on
any word and nothing in the semantics says where they were, so they have
no trigger rule; a sentence comes back without them.  The ERG (2025)
does the same: its quotation marks are in `lkb/nogen-lex.set`, and it
generates only the comma and one final mark.

## Publications

* Sio, Joanna Ut-Seong & Sanghoun Song. 2015. Divergence in expressing definiteness between Mandarin and Cantonese. In Stefan Müller (ed.), Proceedings of
the 22nd International Conference on Head-Driven Phrase Structure Grammar, Nanyang Technological University (NTU), Singapore, 177–194. Stanford, CA:
CSLI Publications. DOI: [10.21248/hpsg.2015.11](https://doi.org/10.21248/hpsg.2015.11)

* Bond, Francis & Sio, Joanna Ut-Seong. 2024. A Construction-based Approach to Cantonese Classifiers. Proceedings of the 31st International Conference on Head-Driven Phrase Structure Grammar 60–75. DOI: [10.21248/hpsg.2024.4](https://doi.org/10.21248/hpsg.2024.4)

