# an.ir.assets

Where a third-party asset came from, and what its licence obliges.

`an` composes work it did not create — avatar art from a generator, stock images,
fonts, commissioned SVG — into a video its user ships. A licence defect is the
only failure in this package that reaches *backwards* through completed work: a
video shipped with an unattributed CC BY asset cannot be un-shipped, whereas
every rendering bug can be fixed forward.

Until now there was nowhere to record any of it. The character descriptor’s
`metadata` dict carried a comment saying it *could* hold a licence; nothing ever
put one there.

### Why the field names look borrowed

They are. The rights fields are spelled exactly as `illustration.ImageResult`
spells them — `license`, `license_url`, `attribution`, `source_page_url`,
`author`, `author_url`, `cacheable`, `provider`, `id`, `url` — because
`illustration` is the federation’s image-retrieval package and its results are
the most likely thing to become an `AssetSource`. Identical names mean the
adapter is a dict copy rather than a rename table, and a rename table is where a
field quietly stops being carried.

`tests/` pins this literally. That is the precedent `artful` already set for
shared vocabulary across packages that must not depend on each other.

Two fields are `an`’s own, because `ImageResult` has no equivalent:

- `sha256` — the digest of the bytes as they entered the project. A licence
  attached to a URL is a licence attached to whatever that URL serves *today*;
  attached to a digest, it stays attached to the thing that was actually used.
- `cost_usd` — what acquiring it cost, if anything. **\`None\` means unknown, never
  free.** That is the federation’s rule for costs and it matters here for the
  same reason it matters in a plan: a `0.0` that means “we did not check” reads
  as “this was free” to every consumer downstream.

### The long-term home

This is a local definition of something three packages need — `illustration`
retrieves third-party images, `an` composes them, `reelee` ships the result — and
that is the signature of a missing federation primitive rather than three missing
local fields. It is proposed upstream as `lacing.Artifact.rights` (lacing#34).
`Artifact` is frozen and holds real deployed data, so that change needs a
registered migration and a coordinated release; until it lands, this mirror is
what keeps `an` from shipping unattributed work in the meantime.

### Module Attributes

| [`PRIVATE_STUDY`](#an.ir.assets.PRIVATE_STUDY)                  | The recognised code for material its owner has not licensed at all — frames or art carved out of a film, a show, a book — that a user may study privately but must not publish (an#211).   |
|---------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`PUBLIC_DOMAIN`](#an.ir.assets.PUBLIC_DOMAIN)                  | The recognised code for the public domain — no rights to clear, nothing owed (an#211).                                                                                                     |
| [`LicenseClass`](#an.ir.assets.LicenseClass)                   | What a licence means for shipping the video it ends up in.                                                                                                                                 |
| [`PROVIDER_TERMS_RESTRICTIONS`](#an.ir.assets.PROVIDER_TERMS_RESTRICTIONS)    | the words a credits report prints beside it.                                                                                                                                               |
| [`NAMED_LICENSES`](#an.ir.assets.NAMED_LICENSES)                 | Licence documents a code names, whatever the `provider` (an#756).                                                                                                                          |
| [`NAMED_LICENSE_RESTRICTIONS`](#an.ir.assets.NAMED_LICENSE_RESTRICTIONS)     | the words a credits report prints beside it.                                                                                                                                               |
| [`UNCLASSED_LICENSES`](#an.ir.assets.UNCLASSED_LICENSES)             | Codes foley exports that stay `unknown` on purpose, with the reason (an#756), keyed as [`NAMED_LICENSES`](#an.ir.assets.NAMED_LICENSES) is.                                 |
| [`ATTRIBUTION_REQUIRING_LICENSES`](#an.ir.assets.ATTRIBUTION_REQUIRING_LICENSES) | Licence codes that oblige the *user of the output* to credit someone.                                                                                                                      |
| [`NONCOMMERCIAL_LICENSES`](#an.ir.assets.NONCOMMERCIAL_LICENSES)         | Licence codes for NON-COMMERCIAL use only, each owing a credit too (an#373): Creative Commons' NC family.                                                                                  |
| [`NONCOMMERCIAL_RESTRICTION`](#an.ir.assets.NONCOMMERCIAL_RESTRICTION)      | What a `noncommercial` licence restricts, printed wherever one is listed (a provider's own terms say it in their own words instead).                                                       |

### Functions

| [`provider_terms_restriction`](#an.ir.assets.provider_terms_restriction)(source)   | The restriction a provider-terms licence carries beyond its class, if any.                    |
|---------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------|
| [`license_class`](#an.ir.assets.license_class)(source)                | What this asset's licence means for shipping the video (an#211).                              |
| [`license_restriction`](#an.ir.assets.license_restriction)(source)          | What a licence restricts beyond its class's credit, for a report line (an#373).               |
| [`normalise_license`](#an.ir.assets.normalise_license)(code)              | A licence code folded to lowercase words joined by `-`.                                       |
| [`restriction_breaches`](#an.ir.assets.restriction_breaches)(source[, use])  | Why `use` breaks each of `source`'s restrictions, in order; `[]` when it meets them (an#743). |
| [`restrictions_of`](#an.ir.assets.restrictions_of)(source)              | Every restriction `source` carries beyond its class, as report lines, distinct and in order.  |
| [`requires_attribution`](#an.ir.assets.requires_attribution)(source)         | Whether shipping this asset obliges the user to credit someone.                               |

### Classes

| [`AssetSource`](#an.ir.assets.AssetSource)(\*, provider[, id, url, license, ...])   | Provenance and rights for one third-party asset.   |
|-------------------------------------------------------------------------------------------------------|----------------------------------------------------|

### an.ir.assets.ATTRIBUTION_REQUIRING_LICENSES *: [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= frozenset({'by', 'by-sa', 'cc-by', 'cc-by-4.0', 'cc-by-nd', 'cc-by-sa', 'cc-by-sa-4.0'})*

Licence codes that oblige the *user of the output* to credit someone.

Matched case-insensitively against the licence code. Deliberately a small,
explicit set rather than a pattern: “does this oblige me” is a question with
a legal answer, and a regex that guesses is worse than a list that admits what
it does not know. An unrecognised licence is reported as UNKNOWN, which is
not the same as “no obligation”.

### *class* an.ir.assets.AssetSource(\*, provider, id=None, url=None, license=None, license_url=None, attribution=None, source_page_url=None, author=None, author_url=None, cacheable=None, restrictions=(), sha256=None, cost_usd=None, extra=<factory>, \*\*extra_data)

Bases: `BaseModel`

Provenance and rights for one third-party asset.

```pycon
>>> s = AssetSource(provider="dicebear", id="lorelei/amy", license="cc0-1.0")
>>> requires_attribution(s)
False
>>> s = AssetSource(provider="dicebear", id="adventurer/amy", license="cc-by-4.0")
>>> requires_attribution(s)
True
```

#### cacheable *: [bool](https://docs.python.org/3/builtins/functions.html#bool) | [None](https://docs.python.org/3/builtins/constants.html#None)*

`False` —
they do not (the Freesound API keeps every sound by reference), and no
store takes them; `None` — not recorded, which is not a yes (an#332,
as `lacing.Rights`); `True` — they do.

* **Type:**
  Whether the terms let the bytes be KEPT (stored, cached)

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'allow'}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### restrictions *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Any](https://docs.python.org/3/library/typing.html#typing.Any), ...]*

Usage restrictions a licence code cannot carry (a revenue cap, excluded
territories): `lacing.Restriction` records, as `lacing.Rights.restrictions`
(an#743). The licence still classifies the asset; every restriction is
checked on top ([`restriction_breaches()`](#an.ir.assets.restriction_breaches)). Annotated `Any` on
purpose: lacing is imported only when one is present, so `import an`
does not load it, and a `TYPE_CHECKING`-only import would leave pydantic
a forward reference it cannot resolve when it builds the model. An empty
tuple is left out of a dump (`_omit_empty_restrictions()`), so a source
recorded before the field reads the same.

### an.ir.assets.LicenseClass

What a licence means for shipping the video it ends up in.

- `attribution` — shippable, with a credit that MUST be displayed;
- `free` — shippable, nothing owed (public domain, CC0, MIT-shaped);
- `noncommercial` — shippable in a personal or private video, with its
  credit displayed, but NOT for commercial use (a monetised, sponsored or
  client video): CC BY-NC and its variants, the ElevenLabs free plan (an#373);
- `private` — NOT shippable: all rights reserved, private study only;
- `unknown` — not classified, which is not the same as free.

alias of [`Literal`](https://docs.python.org/3/library/typing.html#typing.Literal)[‘attribution’, ‘free’, ‘noncommercial’, ‘private’, ‘unknown’]

### an.ir.assets.NAMED_LICENSES *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Literal](https://docs.python.org/3/library/typing.html#typing.Literal)['attribution', 'free', 'noncommercial', 'private', 'unknown']]* *= {'pixabay-content': 'free', 'procedural-free': 'free', 'research-only': 'private', 'sonniss-gdc-2-0': 'free'}*

Licence documents a code names, whatever the `provider` (an#756). foley
exports most of these codes (not `sonniss-gdc-2-0`: it writes the
unversioned `Sonniss-GDC`), and the provider beside them is where foley got the
sound (`sonniss`, or `user` for a user’s own ingest), which says nothing
about the licence. Keys are codes as `_code_key()` folds them (`+` read
as `plus`), matched WHOLE: `user-owned but downloaded` is not
`user-owned`, and a version is part of the code. Each row was read
first-hand on 2026-12-11:

- `sonniss-gdc-2-0`: the Sonniss GDC bundle licence, version 2.0, effective
  2026-08-27 (sonniss.com/gdc-bundle-license): use “for personal and
  commercial projects … without attribution to the original creator”;
  finished projects “may be shared, published and sold in the normal way”;
  the sounds may not be sold or supplied “as sound effects”, nor used to
  train AI. So `free`, with those restrictions named. Only that version:
  a bundle is governed by the version in force when it was downloaded, and
  the earlier ones were not read (plain `sonniss-gdc`, the code foley
  writes, stays unknown). The row is for a source recorded outside foley,
  or by a foley that exports the version (reeleehq/foley#346).
- `pixabay-content`: the Pixabay Content License (pixabay.com/service/terms,
  last updated 2026-10-20): use “for commercial or non-commercial purposes”,
  “You do not need to credit Pixabay or the contributor”; content may not be
  sold or distributed “on a Standalone basis” (unchanged), used as a trade
  mark, or used in an immoral or illegal way, above all one showing a
  recognisable person. So `free`, with those restrictions named. No
  version is recorded: earlier terms were not read; classed on the 2026-10-20 text.
- `procedural-free`: the statement, foley’s or the user’s (it is one of
  foley’s assertable codes), that a procedural generator (pyfxr,
  `foley/sources/pyfxr`) made the sound and attaches no licence: `free`
  on that word. Unlike legacy `user-owned`, it is never stamped by default on
  a download (foley#55).
- `research-only`: material for research only may not ship in a video:
  `private`.

### an.ir.assets.NAMED_LICENSE_RESTRICTIONS *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= {'pixabay-content': 'Pixabay Content License: not to be sold or distributed unchanged on its own, used as a trade mark, or used in an immoral, illegal or misleading way (above all with a recognisable person)', 'sonniss-gdc-2-0': 'Sonniss GDC licence 2.0: the sounds may not be sold, published or supplied as sound effects (only inside a finished work; whether a delivered effects stem counts is not settled), nor used to train AI'}*

the words a credits
report prints beside it.

* **Type:**
  What a named licence restricts beyond its class, by code

### an.ir.assets.NONCOMMERCIAL_LICENSES *: [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= frozenset({'by-nc', 'by-nc-nd', 'by-nc-sa', 'cc-by-nc', 'cc-by-nc-nd', 'cc-by-nc-sa'})*

Licence codes for NON-COMMERCIAL use only, each owing a credit too (an#373):
Creative Commons’ NC family. Matched like [`ATTRIBUTION_REQUIRING_LICENSES`](#an.ir.assets.ATTRIBUTION_REQUIRING_LICENSES)
(a trailing version counts as its family: `cc-by-nc-sa-4.0`).

### an.ir.assets.NONCOMMERCIAL_RESTRICTION *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'non-commercial use only (no monetised, sponsored or client video); credit owed'*

What a `noncommercial` licence restricts, printed wherever one is listed
(a provider’s own terms say it in their own words instead).

### an.ir.assets.PRIVATE_STUDY *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'all-rights-reserved-private-study'*

The recognised code for material its owner has not licensed at all — frames
or art carved out of a film, a show, a book — that a user may study
privately but must not publish (an#211). Any code that normalises to one
starting with `all-rights-reserved` or `private-study` is this class,
so `"All rights reserved - private study only"` is recognised too.

### an.ir.assets.PROVIDER_TERMS_RESTRICTIONS *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= {'elevenlabs-free-plan': 'ElevenLabs free plan: non-commercial use only, and the video must credit ElevenLabs (elevenlabs.io)', 'openai-output-owned': "OpenAI output: the video must say it is AI-generated and never present it as human-made; OpenAI assigns whatever rights it has (AI-made images may hold none), it may not be unique, and use must follow OpenAI's usage policies (no one's likeness without consent)", 'stability-community': "Stability AI Community License: the licence ends once you (with affiliates) make over USD 1,000,000 a year (then an Enterprise licence is needed), and use must follow Stability's acceptable use policy"}*

the words a
credits report prints beside it.

* **Type:**
  What a provider-terms code restricts beyond its class, by code

### an.ir.assets.PUBLIC_DOMAIN *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'public-domain'*

The recognised code for the public domain — no rights to clear, nothing
owed (an#211). `pd`, `pd-us`, `pdm-1.0`, `public-domain`,
`cc-pdm-1.0` and `cc0-*` are all this class.

### an.ir.assets.UNCLASSED_LICENSES *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= {'cc-sampling-plus-1-0': 'CC Sampling Plus 1.0 (retired 2011): a film may use part of a sound, or the whole only as an insubstantial portion or transformed into something substantially different (mere synchronisation with a moving image does not count), always highly transformative and never in advertising: that depends on the use, which a class cannot say', 'elevenlabs-sfx': 'ElevenLabs output is commercial only on a paid plan (elevenlabs.io/sound-effects and the terms of use, read 2026-12-11); record elevenlabs-paid-plan or elevenlabs-free-plan instead', 'fal-partner-unverified': 'fal-hosted partner models whose output terms nobody has verified', 'owned-pack': "a purchased pack's own licence (EULA) decides, and packs differ; record the pack's licence instead", 'remarc': 'the BBC RemArc licence page renders only with JavaScript, and its terms were not read first-hand', 'sonniss-gdc': 'a Sonniss bundle is governed by the licence version in force when it was downloaded, and only version 2.0 (2026-08-27) was read; foley does not yet record the version (reeleehq/foley#346): record the source outside foley as sonniss-gdc-2.0 for a bundle downloaded under it', 'tencent-hunyuan-community': "the Tencent Hunyuan Community License (read 2026-12-11, HunyuanVideo-Foley, released 2025-08-28) claims no rights in outputs but excludes the EU, the UK and South Korea, requires public output to be marked machine-generated, and needs Tencent's licence past 100 million monthly active users: more than a class can carry", 'user-owned': 'foley stamped user-owned on ANY unlicensed folder before foley#55, downloads included, and its export does not say whether the user asserted it (verified_at); record the licence you hold instead'}*

Codes foley exports that stay `unknown` on purpose, with the reason
(an#756), keyed as [`NAMED_LICENSES`](#an.ir.assets.NAMED_LICENSES) is. `unknown` fails closed: such
a sound does not ship until its source is recorded under a code that says
what applies. `an credits` prints the reason.

### an.ir.assets.license_class(source)

What this asset’s licence means for shipping the video (an#211).

```pycon
>>> license_class(AssetSource(provider="p", license="pd"))
'free'
>>> license_class(AssetSource(provider="p", license="all-rights-reserved"))
'private'
>>> license_class(AssetSource(provider="p", license="cc-by-4.0"))
'attribution'
>>> license_class(AssetSource(provider="freesound", license="cc-by-nc-4.0"))
'noncommercial'
>>> license_class(AssetSource(provider="p", license="bespoke"))
'unknown'
```

A provider’s terms count for what that provider made (`PROVIDER_TERMS`):

```pycon
>>> license_class(AssetSource(provider="elevenlabs", license="elevenlabs-paid-plan"))
'free'
>>> license_class(AssetSource(provider="openai", license="elevenlabs-paid-plan"))
'unknown'
>>> license_class(AssetSource(provider="openai", license="openai-output-owned"))
'attribution'
```

* **Return type:**
  [`Literal`](https://docs.python.org/3/library/typing.html#typing.Literal)[`'attribution'`, `'free'`, `'noncommercial'`, `'private'`, `'unknown'`]

### an.ir.assets.license_restriction(source)

What a licence restricts beyond its class’s credit, for a report line (an#373).

```pycon
>>> license_restriction(AssetSource(provider="freesound", license="cc-by-nc-4.0"))[:24]
'non-commercial use only '
>>> license_restriction(AssetSource(provider="p", license="cc-by-4.0")) is None
True
>>> license_restriction(AssetSource(provider="user", license="Sonniss-GDC-2.0"))[:24]
'Sonniss GDC licence 2.0:'
>>> license_restriction(AssetSource(provider="bbc", license="RemArc"))[:25]
'left unknown on purpose: '
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### an.ir.assets.normalise_license(code)

A licence code folded to lowercase words joined by `-`.

Free text is what people actually write in a licence field, so the
classifier reads through punctuation and spacing:

```pycon
>>> normalise_license("All rights reserved - private study only; never publish")
'all-rights-reserved-private-study-only-never-publish'
>>> normalise_license(" CC-BY-4.0 ")
'cc-by-4-0'
```

Full-width letters fold to ASCII (NFKC), and a run of letters in another script
stays a word, so a reservation written in Russian does not vanish and the code
fails closed (an#908):

```pycon
>>> normalise_license("ＣＣ０ только некоммерческое")
'cc0-только-некоммерческое'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### an.ir.assets.provider_terms_restriction(source)

The restriction a provider-terms licence carries beyond its class, if any.

```pycon
>>> provider_terms_restriction(AssetSource(provider="elevenlabs", license="elevenlabs-free-plan"))[:21]
'ElevenLabs free plan:'
>>> provider_terms_restriction(AssetSource(provider="openai", license="elevenlabs-free-plan")) is None
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### an.ir.assets.requires_attribution(source)

Whether shipping this asset obliges the user to credit someone.

Returns `None` for an unrecognised or absent licence: “we do not know” is a
distinct answer from “no”, and collapsing them is how an obligation gets
silently dropped. Private-study material (all rights reserved) also answers
`None` here — the question is not whom to credit but that it may not ship
at all; [`license_class()`](#an.ir.assets.license_class) says so (`"private"`).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### an.ir.assets.restriction_breaches(source, use=None)

Why `use` breaks each of `source`’s restrictions, in order; `[]` when it meets them (an#743).

`use` is a `lacing.Use` (its annual revenue and its territory, an ISO
3166-1 alpha-2 code or `"WORLD"` for online publishing); `None` is an
unstated `Use()`. Read by lacing (`lacing.restriction_breach`), so it
fails closed as lacing documents: an unstated revenue or territory against a
restriction that asks about it, and a restriction of a kind nobody knows,
are breaches.

```pycon
>>> from lacing import Use
>>> s = AssetSource(provider="foley", license="CC-BY-4.0", restrictions=[
...     {"kind": "revenue_cap", "usd": 1_000_000, "terms": "stability-community"}])
>>> restriction_breaches(s, Use(revenue_usd=50_000))
[]
>>> restriction_breaches(s)
['stability-community: allowed only below $1,000,000 of revenue (state the revenue)']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### an.ir.assets.restrictions_of(source)

Every restriction `source` carries beyond its class, as report lines, distinct and in order.

The provider-terms prose ([`provider_terms_restriction()`](#an.ir.assets.provider_terms_restriction)) and each structured
`restrictions` record (an#743), for a library roll-up and `an library show` (an#744).

```pycon
>>> restrictions_of(AssetSource(provider="elevenlabs", license="elevenlabs-free-plan"))[0][:21]
'ElevenLabs free plan:'
>>> restrictions_of(AssetSource(provider="foley", license="CC-BY-4.0", restrictions=[
...     {"kind": "revenue_cap", "usd": 1000000, "terms": "stability-community"}]))
['stability-community: revenue_cap (usd=1000000)']
>>> restrictions_of(AssetSource(provider="p", license="cc0-1.0"))
[]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
