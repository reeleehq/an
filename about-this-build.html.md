# About this build

This documentation was built on **2026-12-23 10:42 UTC** from commit b0134ec on branch main, for **an 0.1.476** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.476) is ahead of the latest release on PyPI (0.1.475): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | b0134ec731a227709fd3bd4797909c815a49ca30 |
| Branch              | main                                     |
| Tags at this commit | 0.1.476                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/reeleehq/an           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | reeleehq/an                                                                   |
| Run          | 51309693472                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | bfde885354cbd6f38a714af5431e942b76a93cc5 (in the history of the built commit) |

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

Latest release: 0.1.475, older than the documented version (0.1.476).

## Reproduce

```bash
git clone https://github.com/reeleehq/an && cd an
git checkout b0134ec731a227709fd3bd4797909c815a49ca30
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
