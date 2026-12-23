# About this build

This documentation was built on **2026-12-23 15:21 UTC** from commit a8c1f74 on branch main, for **an 0.1.477** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | a8c1f74c1d821ffbafa012da57b1d8619afe5e9c |
| Branch              | main                                     |
| Tags at this commit | 0.1.477                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/reeleehq/an           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | reeleehq/an                                                                   |
| Run          | 51365194518                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | f5135d37d0302373ce6d480aafceba306006c475 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.28  |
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

Latest release: 0.1.477, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/reeleehq/an && cd an
git checkout a8c1f74c1d821ffbafa012da57b1d8619afe5e9c
pip install "epythet==0.2.28"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
