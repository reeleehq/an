# About this build

This documentation was built on **2026-12-22 01:19 UTC** from commit 68c6e4f on branch main, for **an 0.1.468** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 68c6e4f09386963da949785ddbce012736042413 |
| Branch              | main                                     |
| Tags at this commit | 0.1.468                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/reeleehq/an           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | reeleehq/an                                                                   |
| Run          | 50941763346                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 6251fc032b1430322ecaabb0562ff0703c537cfe (in the history of the built commit) |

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

Latest release: 0.1.468, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/reeleehq/an && cd an
git checkout 68c6e4f09386963da949785ddbce012736042413
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
