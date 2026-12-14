# an.credits

What a rendered video owes, and to whom.

`an` composes work it did not create into a video its user ships. Recording where
that work came from (`an.ir.assets.AssetSource`) is half the job; the other half
is being able to *produce* the credits, because \*\*a licence recorded and never
displayed is not compliance\*\* — it is a note to oneself.

So this module walks a project’s reachable assets and answers three questions a
user actually has:

- what third-party work is in this video?
- may I ship it at all? (an#211 — material that is all rights reserved, used
  for private study only, is recognised and said LOUDLY: the report opens with
  it, and a render that uses it ends with a warning that it is not
  publishable);
- what must I display, verbatim, to ship it?
- is anything in here unverified?

The last is the one that matters most and is easiest to lose. An asset with no
licence is reported as **UNKNOWN**, never as “nothing owed”: those are different
answers, and collapsing them is exactly how an obligation goes missing.

Public domain (`pd`, `public-domain`, `cc-pdm-1.0`, `cc0-*`) is recognised as
nothing owed, and an environment’s planes may each carry their own `source`,
so a composite stage — a carved plate plus a CC0 prop — credits both. A
character’s (or prop’s) attachments may too (an#220): a figure composed from
parts carved out of several clips credits each clip, part by part.

### Functions

| [`is_factory_stamp`](#an.credits.is_factory_stamp)(raw)                       | Whether a source is the character factory's own stamp (an#236, an#251).                                                                                                                                                                                                                                          |
|----------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`is_generated_source`](#an.credits.is_generated_source)(raw)                    | Whether a descriptor's source was written by a generator rather than a person.                                                                                                                                                                                                                                   |
| [`collect_credits`](#an.credits.collect_credits)(mall, \*[, only])           | Walk a project mall and gather every recorded `AssetSource`.                                                                                                                                                                                                                                                     |
| [`credits_for_project`](#an.credits.credits_for_project)(project_dir, \*[, ...]) | Credits for the project at `project_dir`: its assets, and the speech of its scene (`scene_file`: another scene of the project, `scene.studio.md`, an#554), with restrictions read against `use` (a `lacing.Use`; `None` is unstated: [`CreditsReport.restricted`](#an.credits.CreditsReport.restricted)). |
| [`credits_for_scene`](#an.credits.credits_for_scene)(mall, scene)              | Credits for exactly the assets `scene` draws or plays (an#211).                                                                                                                                                                                                                                                  |
| [`speech_credits`](#an.credits.speech_credits)(mall, scene)                 | One entry per voice whose lines a render synthesized with a named provider (an#271).                                                                                                                                                                                                                             |
| [`warn_if_private_study`](#an.credits.warn_if_private_study)(report, \*[, output]) | Warn, loudly, when `report` holds private-study material.                                                                                                                                                                                                                                                        |

### Classes

| [`CreditsReport`](#an.credits.CreditsReport)([entries, conflicts, use])   | Everything a project owes, split by whether we actually know.   |
|---------------------------------------------------------------------------------------------|-----------------------------------------------------------------|

### Exceptions

| [`PrivateStudyWarning`](#an.credits.PrivateStudyWarning)   | A render used material that is all rights reserved, private study only.   |
|------------------------------------------------------------------------|---------------------------------------------------------------------------|

### *class* an.credits.CreditsReport(entries=list(), conflicts=list(), use=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Everything a project owes, split by whether we actually know.

#### *property* ai_generated *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[CreditEntry, [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

`(entry, label)` for every entry that records an AI disclosure (a
foley export, an#729): what its disclosure says ([`an.sound_fetch.ai_label()`](an.sound_fetch.html.md#an.sound_fetch.ai_label)).

#### *property* commercial *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Whether a COMMERCIAL video may contain everything here (publishable,
nothing non-commercial, and every restriction met by the stated use).

#### conflicts *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Any](https://docs.python.org/3/library/typing.html#typing.Any)]]]*

rights conflicts a library check-out carried
(an#357) — a statement about some bytes freer than the one that binds
them. Informative: the binding statement is already among the entries.

* **Type:**
  `(asset, conflict)`

#### format()

Human-readable, and honest about what it does not know.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### *property* noncommercial *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[CreditEntry]*

fine in a personal or
private video, never in a monetised, sponsored or client one. Flagged,
never blocking.

* **Type:**
  Entries for NON-COMMERCIAL use only (an#373)

#### *property* owed *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[CreditEntry]*

Entries that definitely require an attribution (a non-commercial licence owes one too).

#### *property* private *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[CreditEntry]*

all rights reserved, private
study only (an#211). A video containing any of them is not shippable,
whatever else it credits.

* **Type:**
  Entries that may NOT be published

#### *property* publishable *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

`False` when any entry is private-study material.

#### *property* restricted *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[CreditEntry, [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

`(entry, why)` for every restriction beyond an entry’s licence that
the stated use breaks (an#743: a revenue cap, an excluded territory, a
kind nobody knows), read by [`restriction_breaches()`](an.ir.assets.html.md#an.ir.assets.restriction_breaches).
Flagged, never blocking, like [`noncommercial`](#an.credits.CreditsReport.noncommercial).

#### *property* unverified *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[CreditEntry]*

Entries whose licence we could not classify.

Deliberately its own list rather than folded into [`owed`](#an.credits.CreditsReport.owed). Folding
them in cries wolf; folding them into “nothing owed” hides a real
obligation. Neither is honest, so they are counted separately — the same
reason `priv`’s upkeep keeps `unavailable` apart from `findings`.

#### use *: [Any](https://docs.python.org/3/library/typing.html#typing.Any)* *= None*

a `lacing.Use`,
the video’s annual revenue in USD and where it is used (an ISO 3166-1
alpha-2 code, or `"WORLD"` for online publishing). `None` is an
unstated use, and a restriction that asks about it is not met. Typed
`Any` so `import an` does not load lacing.

* **Type:**
  The use the restrictions are read against (an#743)

### *exception* an.credits.PrivateStudyWarning

Bases: [`UserWarning`](https://docs.python.org/3/builtins/exceptions.html#UserWarning)

A render used material that is all rights reserved, private study only.

Raised as a warning at the END of a render (an#211), so the last thing the
author reads about the mp4 is that it must not be published.

### an.credits.collect_credits(mall, `*`, only=None)

Walk a project mall and gather every recorded `AssetSource`.

`only` restricts the walk to those `store/key` names (what a render
used, [`credits_for_scene()`](#an.credits.credits_for_scene)) — nothing else is read.

Five stores carry provenance: characters, **props** (an#108),
**environments** (an#110), **sounds** and **recordings** (a performer’s
takes, an#490: who recorded them and under what permission). Each was added by the PR that gave that store
real art, which is the rule rather than a coincidence — a walk that skips a
store holding third-party plates does not return less information, it
returns an affirmative false statement to exactly the people who need the
opposite. **Sounds** joined with the sound layer (an#163) — a sound is
third-party work more often than any other asset. Styles will join when a
StylePack has art (#112).

Legacy reconstruction runs on characters only: it recovers a DiceBear
record from `metadata.dicebear_*`, which no other store has ever written.

* **Return type:**
  [`CreditsReport`](#an.credits.CreditsReport)

### an.credits.credits_for_project(project_dir, `*`, scene_file='scene.md', use=None)

Credits for the project at `project_dir`: its assets, and the speech
of its scene (`scene_file`: another scene of the project,
`scene.studio.md`, an#554), with restrictions read against `use` (a
`lacing.Use`; `None` is unstated: [`CreditsReport.restricted`](#an.credits.CreditsReport.restricted)).

* **Return type:**
  [`CreditsReport`](#an.credits.CreditsReport)

### an.credits.credits_for_scene(mall, scene)

Credits for exactly the assets `scene` draws or plays (an#211).

[`collect_credits()`](#an.credits.collect_credits) walks the whole project; a render owes only what it
used, and a private-study plate sitting unused in the store must not make
an unrelated render “not publishable”. Kept: every entry under a
`store/ref` some shot’s entity names, and every sound a cue names.

It states no use, so restrictions (an#743) are read against an unstated
one and fail closed: the report’s `commercial` is false for any asset
carrying a restriction. [`credits_for_project()`](#an.credits.credits_for_project) takes the use.

* **Return type:**
  [`CreditsReport`](#an.credits.CreditsReport)

### an.credits.is_factory_stamp(raw)

Whether a source is the character factory’s own stamp (an#236, an#251).

The factory stamps every part it draws `cc0` with the part’s digest, and
the descriptor with its `source_svg`’s, so the asset library can tell its
shared parts from carved ones. It is `an`’s own work, not third-party: a
credits report lists what is OWED, and listing fifty generated parts per
character would bury the one carved head.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### an.credits.is_generated_source(raw)

Whether a descriptor’s source was written by a generator rather than a person.

```pycon
>>> is_generated_source({"provider": "dicebear", "license": "cc0-1.0"})
True
>>> is_generated_source({"provider": "a-film", "license": "all-rights-reserved"})
False
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### an.credits.speech_credits(mall, scene)

One entry per voice whose lines a render synthesized with a named provider (an#271).

Read from what the audio pipeline already keeps — no record of its own:
the scene’s lines that carry an `audio_ref` (stamped when synthesized),
each line’s voice as the pipeline resolves it
([`an.audio.voices.line_voice_id()`](an.audio.voices.html.md#an.audio.voices.line_voice_id)), and that voice’s document in
`mall["voices"]` (its `provider`, `voice_id` and `model_id`). A
voice document may declare its own `source` (the provider’s terms, the
licence the user holds); otherwise the speech is listed UNVERIFIED — the
provider’s terms decide what is owed, and nobody recorded them. The licence
that counts for synthesized speech is a provider-terms code
(`an.ir.assets.PROVIDER_TERMS`: `elevenlabs-paid-plan` is `free`;
`elevenlabs-free-plan` is `noncommercial`: it owes a credit and is
flagged for commercial use, an#373), or any licence `an`
recognises;
it is read as the voice’s provider’s, so another provider’s terms count for
nothing (an#307). A voice
whose document names no provider (the offline default) is not listed:
which provider spoke it is not recorded anywhere.

```pycon
>>> from types import SimpleNamespace as NS
>>> line = NS(voice_ref="bob", speaker="bob", audio_ref="k1")
>>> scene = NS(timeline=[NS(dialogue=[line], entities=[])])
>>> mall = {"voices": {"bob": {"provider": "elevenlabs", "voice_id": "TX3",
...                            "model_id": "eleven_v3"}}}
>>> [(e.asset, e.license_class, e.source.extra["model"]) for e in speech_credits(mall, scene)]
[('speech/bob', 'unknown', 'eleven_v3')]
>>> mall["voices"]["bob"]["source"] = {"provider": "elevenlabs", "license": "elevenlabs-paid-plan"}
>>> [e.license_class for e in speech_credits(mall, scene)]
['free']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[`CreditEntry`]

### an.credits.warn_if_private_study(report, `*`, output=None)

Warn, loudly, when `report` holds private-study material.

Returns whether it warned. Called at the end of a render, so the warning is
the last word about the file; `output` names it.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)
