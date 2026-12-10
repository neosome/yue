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

## Publications

* Sio, Joanna Ut-Seong & Sanghoun Song. 2015. Divergence in expressing definiteness between Mandarin and Cantonese. In Stefan Müller (ed.), Proceedings of
the 22nd International Conference on Head-Driven Phrase Structure Grammar, Nanyang Technological University (NTU), Singapore, 177–194. Stanford, CA:
CSLI Publications. DOI: [10.21248/hpsg.2015.11](https://doi.org/10.21248/hpsg.2015.11)

* Bond, Francis & Sio, Joanna Ut-Seong. 2024. A Construction-based Approach to Cantonese Classifiers. Proceedings of the 31st International Conference on Head-Driven Phrase Structure Grammar 60–75. DOI: [10.21248/hpsg.2024.4](https://doi.org/10.21248/hpsg.2024.4)

