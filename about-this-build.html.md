# About this build

This documentation was built on **2026-12-22 02:18 UTC** from commit a15eb01 on branch main, for **an 0.1.469** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | a15eb01ee215e49bc1c47832e4a89db53bd23b72 |
| Branch              | main                                     |
| Tags at this commit | 0.1.469                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/reeleehq/an           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | reeleehq/an                                                                   |
| Run          | 50951010144                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 1a4c750ff956de83e541a31fced32ef5b272ad1d (in the history of the built commit) |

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

Latest release: 0.1.469, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/reeleehq/an && cd an
git checkout a15eb01ee215e49bc1c47832e4a89db53bd23b72
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
