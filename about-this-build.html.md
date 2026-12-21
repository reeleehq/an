# About this build

This documentation was built on **2026-12-21 14:32 UTC** from commit cfbce8a on branch main, for **an 0.1.467** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.467) is ahead of the latest release on PyPI (0.1.466): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | cfbce8a1174da076ffaa30f7667ad8b5a8940693 |
| Branch              | main                                     |
| Tags at this commit | 0.1.467                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/reeleehq/an           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | reeleehq/an                                                                   |
| Run          | 50821167043                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 6f85c83fd9b8be7b43f79d76cb762ebb391d2c07 (in the history of the built commit) |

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

Latest release: 0.1.466, older than the documented version (0.1.467).

## Reproduce

```bash
git clone https://github.com/reeleehq/an && cd an
git checkout cfbce8a1174da076ffaa30f7667ad8b5a8940693
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
