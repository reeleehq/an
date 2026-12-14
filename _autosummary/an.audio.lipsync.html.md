# an.audio.lipsync

Lip-sync provider protocol + viseme dataclasses.

Viseme conventions are renderer-agnostic in the IR; concrete providers in
later phases (Rhubarb, Azure, MFA) emit their own letter/number encodings,
which the cutout adapter then maps to mouth-slot attachments.

Two protocols live here:

- [`LipSyncProvider`](#an.audio.lipsync.LipSyncProvider) — the head-to-toe pipeline (“audio + transcript
  → visemes”). Owns its own transcription if it needs one. Most cutout
  callers go through this.
- [`WordTimingProvider`](#an.audio.lipsync.WordTimingProvider) — the narrower “audio → word timings”
  contract. Lets external callers (e.g. `muvid`, with its own lyric
  alignment store) skip a redundant transcription pass and feed timings
  directly into `WordTimingsLipSync`.

### Module Attributes

| [`WordTiming`](#an.audio.lipsync.WordTiming)         | One word's slice in time.                                                                                                                                                                                                                                                                        |
|---------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`CACHE_VERSION_ATTR`](#an.audio.lipsync.CACHE_VERSION_ATTR) | The optional class attribute a [`LipSyncProvider`](#an.audio.lipsync.LipSyncProvider) sets to re-key the tracks it cached when how it aligns changes (an#727): its `name` is a persisted identifier and cannot change.                                                                 |
| [`REST_VISEME`](#an.audio.lipsync.REST_VISEME)        | The Rhubarb convention's constants, owned here for the word rule and the phone rule alike ([`an.audio.phones`](an.audio.phones.html.md#module-an.audio.phones), an#727): the rest (closed) shape, the shape of a letter no table knows, and the pause that closes the mouth. |

### Functions

| [`lipsync_cache_id`](#an.audio.lipsync.lipsync_cache_id)(provider)                     | What a provider puts in a viseme track's content key ([`an.audio.pipeline.viseme_key()`](an.audio.pipeline.html.md#an.audio.pipeline.viseme_key)): its `name`, and its [`CACHE_VERSION_ATTR`](#an.audio.lipsync.CACHE_VERSION_ATTR) when it states one.   |
|-------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`word_timings_to_visemes`](#an.audio.lipsync.word_timings_to_visemes)(words, \*, ...[, ...]) | Distribute viseme keyframes across word boundaries.                                                                                                                                                                                                                                |

### Classes

| [`LipSyncProvider`](#an.audio.lipsync.LipSyncProvider)(\*args, \*\*kwargs)               | Audio + transcript → aligned viseme track.                               |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------|
| [`NullLipSync`](#an.audio.lipsync.NullLipSync)()                                     | The lip-sync provider of a core without a genre: no mouth shapes at all. |
| [`Viseme`](#an.audio.lipsync.Viseme)(time, code[, intensity])                   | A single mouth-shape keyframe.                                           |
| [`VisemeTrack`](#an.audio.lipsync.VisemeTrack)([visemes, convention, duration, ...]) | Aligned viseme sequence produced by a LipSyncProvider.                   |
| [`WordTimingProvider`](#an.audio.lipsync.WordTimingProvider)(\*args, \*\*kwargs)            | Audio → `[(word, start_s, end_s), ...]`.                                 |

### an.audio.lipsync.CACHE_VERSION_ATTR *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'cache_version'*

The optional class attribute a [`LipSyncProvider`](#an.audio.lipsync.LipSyncProvider) sets to re-key the
tracks it cached when how it aligns changes (an#727): its `name` is a
persisted identifier and cannot change. Absent (or `None`), the key is the
name alone, as before.

### *class* an.audio.lipsync.LipSyncProvider(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Audio + transcript → aligned viseme track.

A provider that fills `VisemeTrack.words` also declares
`emits_word_timings = True` (a plain class attribute, absent means
False). The audio pipeline reads it to decide whether a line whose
`word_timings` are missing needs re-alignment — without the flag, a
provider that cannot supply words would re-align every line forever.

#### align(audio, transcript)

Produce a viseme track for `audio` given its `transcript`.

* **Return type:**
  [`VisemeTrack`](#an.audio.lipsync.VisemeTrack)

### *class* an.audio.lipsync.NullLipSync

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The lip-sync provider of a core without a genre: no mouth shapes at all.

A genre that animates mouths (`cutan`) registers real providers
(`offline`, `rhubarb`, `whisper`); without one, a line’s audio is still
synthesized and the track it gets is empty – nothing draws a mouth anyway.

```pycon
>>> NullLipSync().align(AudioClip(bytes_=b"", duration=0.5), "hi").duration
0.5
```

#### repeatable *: [bool](https://docs.python.org/3/builtins/functions.html#bool)* *= True*

a reader
of the cache keys may run it in memory (an#311).

* **Type:**
  The same request gives the same track, and nothing is billed

### an.audio.lipsync.REST_VISEME *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'X'*

The Rhubarb convention’s constants, owned here for the word rule and the
phone rule alike ([`an.audio.phones`](an.audio.phones.html.md#module-an.audio.phones), an#727): the rest (closed) shape,
the shape of a letter no table knows, and the pause that closes the mouth.

### *class* an.audio.lipsync.Viseme(time, code, intensity=1.0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A single mouth-shape keyframe.

### *class* an.audio.lipsync.VisemeTrack(visemes=list(), convention='rhubarb', duration=0.0, words=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Aligned viseme sequence produced by a LipSyncProvider.

`words` carries the word timings the provider aligned from, when it had
any (whisper, `WordTimingsLipSync`);
`None` for providers that never see words (offline, Rhubarb — whose JSON
is mouth cues only). Retained since an#96 rather than discarded after the
viseme conversion: captions (Wave 8) and any consumer that wants to know
*which word* a mouth shape belongs to read them from the IR.

### an.audio.lipsync.WordTiming

One word’s slice in time. Tuple form keeps providers cheap.

alias of [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`float`](https://docs.python.org/3/builtins/functions.html#float), [`float`](https://docs.python.org/3/builtins/functions.html#float)]

### *class* an.audio.lipsync.WordTimingProvider(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Audio → `[(word, start_s, end_s), ...]`.

Implementations may run a transcriber (Whisper / Scribe) or look up
pre-computed timings (`muvid`’s lacing store). Returned tuples are
expected to be in ascending start-time order; gaps between words are
fine and represent silence the lipsync provider should rest through.

#### words_for(audio, `*`, transcript='')

Return the word timings for `audio`.

* **Return type:**
  [`Sequence`](https://docs.python.org/3/library/typing.html#typing.Sequence)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`float`](https://docs.python.org/3/builtins/functions.html#float), [`float`](https://docs.python.org/3/builtins/functions.html#float)]]

### an.audio.lipsync.lipsync_cache_id(provider)

What a provider puts in a viseme track’s content key
([`an.audio.pipeline.viseme_key()`](an.audio.pipeline.html.md#an.audio.pipeline.viseme_key)): its `name`, and its
[`CACHE_VERSION_ATTR`](#an.audio.lipsync.CACHE_VERSION_ATTR) when it states one.

```pycon
>>> class Offline:
...     name = "offline"
>>> lipsync_cache_id(Offline())
'offline'
>>> Offline.cache_version = "phones-1"
>>> lipsync_cache_id(Offline())
'offline@phones-1'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### an.audio.lipsync.word_timings_to_visemes(words, `*`, total_duration, char_to_viseme, rest_viseme='X', min_gap_for_rest=0.2)

Distribute viseme keyframes across word boundaries.

Used by `WhisperLipSync` and `WordTimingsLipSync`. The
algorithm: per word, walk its characters in order, look up each
character’s viseme code, dedupe consecutive identical codes, and
space the resulting keyframes evenly across the word’s
`[start, end]` interval. In gaps wider than `min_gap_for_rest` —
between two words, or after the last one before `total_duration` —
insert a single rest keyframe just after the previous word ended.

Times are clamped to `[0, total_duration]` since some
transcribers occasionally round the last word’s end past the
audio’s actual length.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Viseme`](#an.audio.lipsync.Viseme)]
