# About this build

This documentation was built on **2026-12-14 17:22 UTC** from commit 6922fa0 on branch main, for **an 0.1.463** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 6922fa0f4ec097afe3dc4311f74ef954b8391372 |
| Branch              | main                                     |
| Tags at this commit | 0.1.463                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/reeleehq/an           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | reeleehq/an                                                                   |
| Run          | 49344872715                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 00b39f41a1860b2c0a151c596ea0db286f12794c (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                                         |
|---------------|-----------------------------------------|
| theme         | auto (Sphinx theme pydata_sphinx_theme) |
| accent        | #3552a0                                 |
| api_generator | autosummary                             |
| ignore        | tests/, scrap/, examples/               |
| agent_outputs | true                                    |
| aggregates    | md                                      |
| ai_artifacts  | true                                    |

## Package on PyPI

Latest release: 0.1.463, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/reeleehq/an && cd an
git checkout 6922fa0f4ec097afe3dc4311f74ef954b8391372
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
