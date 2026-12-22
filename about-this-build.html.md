# About this build

This documentation was built on **2026-12-22 20:50 UTC** from commit aecb574 on branch main, for **an 0.1.471** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.471) is ahead of the latest release on PyPI (0.1.470): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | aecb574994767e83f7d96a4c4d0607ef91444246 |
| Branch              | main                                     |
| Tags at this commit | 0.1.471                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/reeleehq/an           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | reeleehq/an                                                                   |
| Run          | 51163912696                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 440947a43015a5464c86072e7803bac59f2381b3 (in the history of the built commit) |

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

Latest release: 0.1.470, older than the documented version (0.1.471).

## Reproduce

```bash
git clone https://github.com/reeleehq/an && cd an
git checkout aecb574994767e83f7d96a4c4d0607ef91444246
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
