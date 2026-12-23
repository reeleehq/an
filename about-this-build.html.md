# About this build

This documentation was built on **2026-12-23 10:13 UTC** from commit a871873 on branch main, for **an 0.1.474** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | a8718730217c7d23d2fb7f61047a64b126012830 |
| Branch              | main                                     |
| Tags at this commit | 0.1.474                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/reeleehq/an           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | reeleehq/an                                                                   |
| Run          | 51304204103                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 6e81f4502a6697c91bca3ed79dffa5e9fee6d885 (in the history of the built commit) |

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

Latest release: 0.1.474, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/reeleehq/an && cd an
git checkout a8718730217c7d23d2fb7f61047a64b126012830
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
