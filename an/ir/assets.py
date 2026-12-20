"""Where a third-party asset came from, and what its licence obliges.

`an` composes work it did not create — avatar art from a generator, stock images,
fonts, commissioned SVG — into a video its user ships. A licence defect is the
only failure in this package that reaches *backwards* through completed work: a
video shipped with an unattributed CC BY asset cannot be un-shipped, whereas
every rendering bug can be fixed forward.

Until now there was nowhere to record any of it. The character descriptor's
`metadata` dict carried a comment saying it *could* hold a licence; nothing ever
put one there.

## Why the field names look borrowed

They are. The rights fields are spelled exactly as `illustration.ImageResult`
spells them — `license`, `license_url`, `attribution`, `source_page_url`,
`author`, `author_url`, `cacheable`, `provider`, `id`, `url` — because
`illustration` is the federation's image-retrieval package and its results are
the most likely thing to become an `AssetSource`. Identical names mean the
adapter is a dict copy rather than a rename table, and a rename table is where a
field quietly stops being carried.

`tests/` pins this literally. That is the precedent `artful` already set for
shared vocabulary across packages that must not depend on each other.

Two fields are `an`'s own, because `ImageResult` has no equivalent:

- `sha256` — the digest of the bytes as they entered the project. A licence
  attached to a URL is a licence attached to whatever that URL serves *today*;
  attached to a digest, it stays attached to the thing that was actually used.
- `cost_usd` — what acquiring it cost, if anything. **`None` means unknown, never
  free.** That is the federation's rule for costs and it matters here for the
  same reason it matters in a plan: a `0.0` that means "we did not check" reads
  as "this was free" to every consumer downstream.

## The long-term home

This is a local definition of something three packages need — `illustration`
retrieves third-party images, `an` composes them, `reelee` ships the result — and
that is the signature of a missing federation primitive rather than three missing
local fields. It is proposed upstream as `lacing.Artifact.rights` (lacing#34).
`Artifact` is frozen and holds real deployed data, so that change needs a
registered migration and a coordinated release; until it lands, this mirror is
what keeps `an` from shipping unattributed work in the meantime.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Set
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
)

__all__ = [
    "AssetSource",
    "ATTRIBUTION_REQUIRING_LICENSES",
    "NONCOMMERCIAL_LICENSES",
    "NONCOMMERCIAL_RESTRICTION",
    "LicenseClass",
    "PRIVATE_STUDY",
    "PUBLIC_DOMAIN",
    "NAMED_LICENSES",
    "NAMED_LICENSE_RESTRICTIONS",
    "PROVIDER_TERMS",
    "PROVIDER_TERMS_RESTRICTIONS",
    "UNCLASSED_LICENSES",
    "provider_terms_restriction",
    "license_class",
    "license_restriction",
    "normalise_license",
    "restriction_breaches",
    "restrictions_of",
    "requires_attribution",
]

#: The recognised code for material its owner has not licensed at all — frames
#: or art carved out of a film, a show, a book — that a user may study
#: privately but must not publish (an#211). Any code that normalises to one
#: starting with ``all-rights-reserved`` or ``private-study`` is this class,
#: so ``"All rights reserved - private study only"`` is recognised too.
PRIVATE_STUDY: str = "all-rights-reserved-private-study"

#: The recognised code for the public domain — no rights to clear, nothing
#: owed (an#211). ``pd``, ``pd-us``, ``pdm-1.0``, ``public-domain``,
#: ``cc-pdm-1.0`` and ``cc0-*`` are all this class.
PUBLIC_DOMAIN: str = "public-domain"

#: What a licence means for shipping the video it ends up in.
#:
#: - ``attribution`` — shippable, with a credit that MUST be displayed;
#: - ``free`` — shippable, nothing owed (public domain, CC0, MIT-shaped);
#: - ``noncommercial`` — shippable in a personal or private video, with its
#:   credit displayed, but NOT for commercial use (a monetised, sponsored or
#:   client video): CC BY-NC and its variants, the ElevenLabs free plan (an#373);
#: - ``private`` — NOT shippable: all rights reserved, private study only;
#: - ``unknown`` — not classified, which is not the same as free.
LicenseClass = Literal["attribution", "free", "noncommercial", "private", "unknown"]

#: Licences of what a provider SYNTHESIZES for you, under the provider's own
#: terms (an#307): the ``source.license`` a voice document declares for the
#: speech that provider made, by provider. A code counts only on a source
#: whose ``provider`` is that provider — another provider's terms say nothing
#: about it — and is matched WHOLE, a version allowed (an#898): ``elevenlabs-paid-plan-2``
#: counts, ``elevenlabs-paid-plan-research-only`` does not. Which one applies is the user's account,
#: which ``an`` cannot see: declaring it is the user's statement.
#:
#: - ElevenLabs: on a paid plan the output may be used commercially with no
#:   credit (``free``). On the free plan it must credit ElevenLabs AND is for
#:   non-commercial use only: ``noncommercial`` (an#373, the maintainer's
#:   decision of 2026-10-09: one class for it and CC BY-NC), with its
#:   restriction named (:data:`PROVIDER_TERMS_RESTRICTIONS`) wherever it is
#:   listed. Check the current terms before shipping.
#: - Stability AI (Stable Audio Open and the other community models): under the
#:   Stability AI Community License (read 2026-10-06 at
#:   stability.ai/community-license-agreement, last updated 2024-07-05) "You
#:   own any outputs generated from the Models", no notice is owed for outputs,
#:   and the licence terminates once the user (with affiliates) makes more than
#:   USD 1,000,000 in annual revenue; outputs must follow Stability's acceptable
#:   use policy. So ``free``, with that cap named wherever it is listed (an#332).
#: - OpenAI (``gpt-image`` plates and parts through ``an art generate``, and any
#:   output recorded under ``openai``, an#728), read 2026-11-03 through archived
#:   copies (openai.com refuses automated reads): the Services Agreement (API
#:   use, effective 2026-01-01) §4.1, "to the extent permitted by applicable
#:   law", the customer "owns all Output" and OpenAI assigns its rights "if
#:   any" (AI-made images may hold no copyright at all), asking no credit;
#:   §4.4 "Output may not be unique". But the Terms of Use (effective
#:   2026-01-01) forbid presenting output as human-generated, and the Sharing
#:   & Publication Policy the agreement names (updated 2022-11-14) asks that
#:   shared content say it is AI-generated "in a way no user could reasonably
#:   miss": a credit the video owes. So ``attribution`` (the credit discloses
#:   AI generation), the stricter reading, pending the maintainer's call
#:   (an#742); and the Usage Policies (in force: effective 2025-10-29; the 2026-11-20 version keeps it) forbid using
#:   someone's likeness without consent. Named in ``an credits``.
_STABILITY_TERMS: dict[str, LicenseClass] = {"stability-community": "free"}
PROVIDER_TERMS: dict[str, dict[str, LicenseClass]] = {
    "elevenlabs": {
        "elevenlabs-paid-plan": "free",
        "elevenlabs-free-plan": "noncommercial",
    },
    # The names a Stable Audio output's source is recorded under.
    "stability": _STABILITY_TERMS,
    "stability-ai": _STABILITY_TERMS,
    "stable-audio": _STABILITY_TERMS,
    "openai": {"openai-output-owned": "attribution"},
}
#: What a provider-terms code restricts beyond its class, by code: the words a
#: credits report prints beside it.
PROVIDER_TERMS_RESTRICTIONS: dict[str, str] = {
    "elevenlabs-free-plan": "ElevenLabs free plan: non-commercial use only, and "
    "the video must credit ElevenLabs (elevenlabs.io)",
    "stability-community": "Stability AI Community License: the licence ends once "
    "you (with affiliates) make over USD 1,000,000 a year (then an Enterprise "
    "licence is needed), and use must follow Stability's acceptable use policy",
    "openai-output-owned": "OpenAI output: the video must say it is AI-generated "
    "and never present it as human-made; OpenAI assigns whatever rights it has "
    "(AI-made images may hold none), it may not be unique, and use must follow "
    "OpenAI's usage policies (no one's likeness without consent)",
}


def provider_terms_restriction(source: AssetSource) -> str | None:
    """The restriction a provider-terms licence carries beyond its class, if any.

    >>> provider_terms_restriction(AssetSource(provider="elevenlabs", license="elevenlabs-free-plan"))[:21]
    'ElevenLabs free plan:'
    >>> provider_terms_restriction(AssetSource(provider="openai", license="elevenlabs-free-plan")) is None
    True
    """
    code = normalise_license(source.license or "")
    terms = PROVIDER_TERMS.get((source.provider or "").strip().lower(), {})
    for term in terms:
        if _is_whole_code(code, term) and term in PROVIDER_TERMS_RESTRICTIONS:
            return PROVIDER_TERMS_RESTRICTIONS[term]
    return None


#: Licence documents a code names, whatever the ``provider`` (an#756). foley
#: exports most of these codes (not ``sonniss-gdc-2-0``: it writes the
#: unversioned ``Sonniss-GDC``), and the provider beside them is where foley got the
#: sound (``sonniss``, or ``user`` for a user's own ingest), which says nothing
#: about the licence. Keys are codes as :func:`_code_key` folds them (``+`` read
#: as ``plus``), matched WHOLE: ``user-owned but downloaded`` is not
#: ``user-owned``, and a version is part of the code. Each row was read
#: first-hand on 2026-12-11:
#:
#: - ``sonniss-gdc-2-0``: the Sonniss GDC bundle licence, version 2.0, effective
#:   2026-08-27 (sonniss.com/gdc-bundle-license): use "for personal and
#:   commercial projects ... without attribution to the original creator";
#:   finished projects "may be shared, published and sold in the normal way";
#:   the sounds may not be sold or supplied "as sound effects", nor used to
#:   train AI. So ``free``, with those restrictions named. Only that version:
#:   a bundle is governed by the version in force when it was downloaded, and
#:   the earlier ones were not read (plain ``sonniss-gdc``, the code foley
#:   writes, stays unknown). The row is for a source recorded outside foley,
#:   or by a foley that exports the version (reeleehq/foley#346).
#: - ``pixabay-content``: the Pixabay Content License (pixabay.com/service/terms,
#:   last updated 2026-10-20): use "for commercial or non-commercial purposes",
#:   "You do not need to credit Pixabay or the contributor"; content may not be
#:   sold or distributed "on a Standalone basis" (unchanged), used as a trade
#:   mark, or used in an immoral or illegal way, above all one showing a
#:   recognisable person. So ``free``, with those restrictions named. No
#:   version is recorded: earlier terms were not read; classed on the 2026-10-20 text.
#: - ``procedural-free``: the statement, foley's or the user's (it is one of
#:   foley's assertable codes), that a procedural generator (pyfxr,
#:   ``foley/sources/pyfxr``) made the sound and attaches no licence: ``free``
#:   on that word. Unlike legacy ``user-owned``, it is never stamped by default on
#:   a download (foley#55).
#: - ``research-only``: material for research only may not ship in a video:
#:   ``private``.
NAMED_LICENSES: dict[str, LicenseClass] = {
    "sonniss-gdc-2-0": "free",
    "pixabay-content": "free",
    "procedural-free": "free",
    "research-only": "private",
}
#: What a named licence restricts beyond its class, by code: the words a credits
#: report prints beside it.
NAMED_LICENSE_RESTRICTIONS: dict[str, str] = {
    "sonniss-gdc-2-0": "Sonniss GDC licence 2.0: the sounds may not be sold, "
    "published or supplied as sound effects (only inside a finished work; "
    "whether a delivered effects stem counts is not settled), nor used to train AI",
    "pixabay-content": "Pixabay Content License: not to be sold or distributed "
    "unchanged on its own, used as a trade mark, or used in an immoral, illegal "
    "or misleading way (above all with a recognisable person)",
}
#: Codes foley exports that stay ``unknown`` on purpose, with the reason
#: (an#756), keyed as :data:`NAMED_LICENSES` is. ``unknown`` fails closed: such
#: a sound does not ship until its source is recorded under a code that says
#: what applies. ``an credits`` prints the reason.
UNCLASSED_LICENSES: dict[str, str] = {
    "user-owned": "foley stamped user-owned on ANY unlicensed folder before "
    "foley#55, downloads included, and its export does not say whether the user "
    "asserted it (verified_at); record the licence you hold instead",
    "sonniss-gdc": "a Sonniss bundle is governed by the licence version in force "
    "when it was downloaded, and only version 2.0 (2026-08-27) was read; foley "
    "does not yet record the version (reeleehq/foley#346): record the source "
    "outside foley as sonniss-gdc-2.0 for a bundle downloaded under it",
    "cc-sampling-plus-1-0": "CC Sampling Plus 1.0 (retired 2011): a film may use "
    "part of a sound, or the whole only as an insubstantial portion or transformed "
    "into something substantially different (mere synchronisation with a moving "
    "image does not count), always highly transformative and never in advertising: "
    "that depends on the use, which a class cannot say",
    "owned-pack": "a purchased pack's own licence (EULA) decides, and packs differ; "
    "record the pack's licence instead",
    "elevenlabs-sfx": "ElevenLabs output is commercial only on a paid plan "
    "(elevenlabs.io/sound-effects and the terms of use, read 2026-12-11); "
    "record elevenlabs-paid-plan or elevenlabs-free-plan instead",
    "remarc": "the BBC RemArc licence page renders only with JavaScript, and its "
    "terms were not read first-hand",
    "fal-partner-unverified": "fal-hosted partner models whose output terms "
    "nobody has verified",
    "tencent-hunyuan-community": "the Tencent Hunyuan Community License (read "
    "2026-12-11, HunyuanVideo-Foley, released 2025-08-28) claims no rights in "
    "outputs but excludes the EU, the UK and South Korea, requires public output "
    "to be marked machine-generated, and needs Tencent's licence past 100 million "
    "monthly active users: more than a class can carry",
}


def _code_key(raw: str) -> str:
    """A licence code as :data:`NAMED_LICENSES` keys it: normalised, ``+`` read
    as ``plus`` (Sampling Plus is not Sampling).

    >>> _code_key("CC-Sampling+-1.0"), _code_key("CC-Sampling-1.0")
    ('cc-sampling-plus-1-0', 'cc-sampling-1-0')
    """
    return normalise_license(raw.replace("+", "-plus"))


#: What may follow a licence code and still be that code: a version, as
#: normalised (``-4-0`` for ``4.0``). Any other word is an added reservation.
_VERSION_TAIL_RE = re.compile(r"(?:-(?:0|[1-9]\d*))*")


def _is_whole_code(code: str, term: str) -> bool:
    """Whether a normalised ``code`` is ``term``, optionally followed by a version
    and nothing else (an#898): an extra word is a reservation the class cannot
    see, so it must not inherit the term's class.

    >>> _is_whole_code("cc0-1-0", "cc0"), _is_whole_code("cc0", "cc0")
    (True, True)
    >>> _is_whole_code("cc0-not-for-commercial-use", "cc0")
    False
    >>> _is_whole_code("elevenlabs-paid-plan-research-only", "elevenlabs-paid-plan")
    False
    """
    return code.startswith(term) and bool(_VERSION_TAIL_RE.fullmatch(code[len(term) :]))


#: Normalised phrases that mean "all rights reserved" ANYWHERE in the code —
#: "(c) Studio. All rights reserved" is the usual way it is written.
_PRIVATE_PHRASES: tuple[str, ...] = ("all-rights-reserved", "private-study")
#: …and whole normalised codes that mean it.
_PRIVATE_EXACT: frozenset[str] = frozenset({"arr"})

#: Normalised codes that mean "no rights to clear", matched WHOLE, a version
#: allowed (:func:`_is_whole_code`, an#898): ``cc0-1-0`` is ``cc0``, but
#: ``cc0-not-for-commercial-use`` is not, and ``mitigated`` is not MIT.
_FREE_WORDS: tuple[str, ...] = (
    "cc0",
    "pd",
    "pd-us",  # documented as free (an#211); matched whole like the rest
    "pdm",
    "publicdomain",
    "public-domain",
    "cc-pdm",
)
#: Permissive software licences whose notice must travel with every copy, so a
#: credit is owed: ``attribution``, not ``free`` (an#753, decided 2026-11-09).
#: MIT: "the above copyright notice and this permission notice shall be included
#: in all copies"; BSD, ISC and Apache-2.0 ask the same of their notices. A known
#: list matched whole (a version may follow, as :func:`_is_whole_code` allows), like
#: :data:`_FREE_WORDS`: a word added to a notice code is a reservation the class cannot
#: see (``mit-not-for-commercial-use`` is not MIT; an#906), and ``mitigated`` is not MIT.
_NOTICE_CODES: tuple[str, ...] = (
    "mit",
    "isc",
    "bsd",
    "bsd-2-clause",
    "bsd-3-clause",
    "bsd-4-clause",
    "bsd-2-clause-patent",
    "bsd-3-clause-clear",
    "bsd-3-clause-new-or-revised",
    "bsd-2-clause-simplified",
    "bsd-2-clause-freebsd",
    "apache",
    "apache-software",  # the PyPI classifier "Apache Software License"
    "mit-x11",
    "x11",
)
#: Codes that look like a notice code with a version but grant more: ``mit-0`` asks for
#: no notice at all, so it is not ``attribution``; it stays unclassed (``free`` would be
#: right, but nobody has read it first-hand here).
_NOTICE_EXCEPTIONS: frozenset[str] = frozenset({"mit-0"})
#: SPDX exception ids that only loosen a notice licence (matched whole, a version allowed):
#: any other word after WITH may be a reservation.
_LOOSENING_EXCEPTIONS: tuple[str, ...] = (
    "llvm-exception",
    "classpath-exception",
    "gcc-exception",
    "openssl-exception",
    "autoconf-exception",
    "swift-exception",
)
_NOTICE_FRAME_RE = re.compile(r"^the-|-licen[cs]e(?=-|$)|-version(?=-\d)")


def _owes_notice(code: str) -> bool:
    """Whether a normalised licence ``code`` is a notice licence, a ``with-<exception>``
    variant of one (which only loosens it), or an ``X-or-Y`` choice of them: how people
    write "MIT License", "Apache-2.0 WITH LLVM-exception" and "MIT OR Apache-2.0"
    (an#906).

    >>> _owes_notice("apache-2-0-with-llvm-exception"), _owes_notice("mit-or-apache-2-0")
    (True, True)
    >>> _owes_notice("mit-license"), _owes_notice("mit-not-for-commercial-use")
    (True, False)

    The licence's own title often repeats its code, and a version may be spelled out
    (an#908):

    >>> _owes_notice("the-mit-license-mit"), _owes_notice("apache-license-version-2-0")
    (True, True)
    """
    code = _NOTICE_FRAME_RE.sub("", code)
    if code in _NOTICE_EXCEPTIONS:
        return False
    if any(_is_whole_code(code, w) for w in _NOTICE_CODES):
        return True
    head, with_, tail = code.partition("-with-")
    if with_ and any(_is_whole_code(tail, e) for e in _LOOSENING_EXCEPTIONS):
        return _owes_notice(head)
    words = code.split("-")
    half, odd = divmod(len(words), 2)
    if not odd and half and words[:half] == words[half:]:
        return _owes_notice("-".join(words[:half]))
    parts = code.split("-or-")
    return len(parts) > 1 and all(_owes_notice(part) for part in parts)


#: Licence codes that oblige the *user of the output* to credit someone.
#:
#: Matched case-insensitively against the licence code. Deliberately a small,
#: explicit set rather than a pattern: "does this oblige me" is a question with
#: a legal answer, and a regex that guesses is worse than a list that admits what
#: it does not know. An unrecognised licence is reported as UNKNOWN, which is
#: not the same as "no obligation".
ATTRIBUTION_REQUIRING_LICENSES: frozenset[str] = frozenset(
    {
        "cc-by-4.0",
        "cc-by",
        "by",
        "cc-by-sa-4.0",
        "cc-by-sa",
        "by-sa",
        "cc-by-nd",
    }
)
#: Licence codes for NON-COMMERCIAL use only, each owing a credit too (an#373):
#: Creative Commons' NC family. Matched like :data:`ATTRIBUTION_REQUIRING_LICENSES`
#: (a trailing version counts as its family: ``cc-by-nc-sa-4.0``).
NONCOMMERCIAL_LICENSES: frozenset[str] = frozenset(
    {
        "cc-by-nc",
        "by-nc",
        "cc-by-nc-sa",
        "by-nc-sa",
        "cc-by-nc-nd",
        "by-nc-nd",
    }
)
#: What a ``noncommercial`` licence restricts, printed wherever one is listed
#: (a provider's own terms say it in their own words instead).
NONCOMMERCIAL_RESTRICTION: str = (
    "non-commercial use only (no monetised, sponsored or client video); credit owed"
)
#: A licence version at the end of a code (``cc-by-nc-4.0``, ``cc-by-3.0``): a
#: code is attribution-requiring when the code without it is listed (an#332).
_LICENSE_VERSION_RE = re.compile(r"-\d+(?:\.\d+)*$")


class AssetSource(BaseModel):
    """Provenance and rights for one third-party asset.

    >>> s = AssetSource(provider="dicebear", id="lorelei/amy", license="cc0-1.0")
    >>> requires_attribution(s)
    False
    >>> s = AssetSource(provider="dicebear", id="adventurer/amy", license="cc-by-4.0")
    >>> requires_attribution(s)
    True
    """

    model_config = ConfigDict(extra="allow")

    # --- identity. Names match illustration.ImageResult exactly.
    provider: str = Field(description="Where it came from, e.g. 'dicebear'.")
    id: str | None = Field(default=None, description="Provider-native identifier.")
    url: str | None = Field(default=None, description="Where it was fetched from.")

    # --- rights. Names match illustration.ImageResult exactly.
    license: str | None = Field(
        default=None,
        description="Licence code, e.g. 'cc0-1.0'. None means UNKNOWN, not unencumbered.",
    )
    license_url: str | None = None
    attribution: str | None = Field(
        default=None, description="Ready-to-render attribution sentence."
    )
    source_page_url: str | None = None
    author: str | None = None
    author_url: str | None = None
    #: Whether the terms let the bytes be KEPT (stored, cached): ``False`` —
    #: they do not (the Freesound API keeps every sound by reference), and no
    #: store takes them; ``None`` — not recorded, which is not a yes (an#332,
    #: as ``lacing.Rights``); ``True`` — they do.
    cacheable: bool | None = None
    #: Usage restrictions a licence code cannot carry (a revenue cap, excluded
    #: territories): ``lacing.Restriction`` records, as ``lacing.Rights.restrictions``
    #: (an#743). The licence still classifies the asset; every restriction is
    #: checked on top (:func:`restriction_breaches`). Annotated ``Any`` on
    #: purpose: lacing is imported only when one is present, so ``import an``
    #: does not load it, and a ``TYPE_CHECKING``-only import would leave pydantic
    #: a forward reference it cannot resolve when it builds the model. An empty
    #: tuple is left out of a dump (:meth:`_omit_empty_restrictions`), so a source
    #: recorded before the field reads the same.
    restrictions: tuple[Any, ...] = ()

    # --- an's own.
    sha256: str | None = Field(
        default=None,
        description="Digest of the bytes as they entered the project.",
    )
    cost_usd: float | None = Field(
        default=None,
        description="Acquisition cost. None means UNKNOWN — never free.",
    )
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("restrictions", mode="before")
    @classmethod
    def _as_lacing_restrictions(cls, value: Any) -> tuple[Any, ...]:
        """A sequence (list, tuple, generator) of ``lacing.Restriction`` records
        or their dicts; an unordered collection or a mapping is refused, since
        the order of the restrictions is the order of their reasons."""
        if value is None:
            return ()
        if isinstance(value, (str, bytes, Set, Mapping)) or not hasattr(
            value, "__iter__"
        ):
            raise ValueError(
                "restrictions must be a list of lacing.Restriction records "
                f"(an ordered sequence), got {type(value).__name__}"
            )
        value = tuple(value)
        if not value:
            return ()
        from lacing import Restriction

        return tuple(Restriction.model_validate(r) for r in value)

    @model_serializer(mode="wrap")
    def _omit_empty_restrictions(self, handler):
        """Leave ``restrictions`` out of the dump when there are none, so a
        source recorded before the field dumps (and hashes) as it did, as
        ``lacing.Rights`` does. Extras and the dump options pass through."""
        data = handler(self)
        if isinstance(data, dict) and not data.get("restrictions", ...):
            data.pop("restrictions", None)
        return data


def normalise_license(code: str) -> str:
    """A licence code folded to lowercase words joined by ``-``.

    Free text is what people actually write in a licence field, so the
    classifier reads through punctuation and spacing:

    >>> normalise_license("All rights reserved - private study only; never publish")
    'all-rights-reserved-private-study-only-never-publish'
    >>> normalise_license(" CC-BY-4.0 ")
    'cc-by-4-0'

    Full-width letters fold to ASCII (NFKC), and a run of letters in another script
    stays a word, so a reservation written in Russian does not vanish and the code
    fails closed (an#908):

    >>> normalise_license("ＣＣ０ только некоммерческое")
    'cc0-только-некоммерческое'
    """
    return "-".join(
        re.findall(
            r"[^\W_]+", unicodedata.normalize("NFKC", re.sub("[™℠]", "", code)).lower()
        )
    )


def license_class(source: AssetSource) -> LicenseClass:
    """What this asset's licence means for shipping the video (an#211).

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

    A provider's terms count for what that provider made (:data:`PROVIDER_TERMS`):

    >>> license_class(AssetSource(provider="elevenlabs", license="elevenlabs-paid-plan"))
    'free'
    >>> license_class(AssetSource(provider="openai", license="elevenlabs-paid-plan"))
    'unknown'
    >>> license_class(AssetSource(provider="openai", license="openai-output-owned"))
    'attribution'
    """
    if not source.license:
        return "unknown"
    raw = (
        unicodedata.normalize("NFKC", re.sub("[™℠]", "", source.license))
        .strip()
        .lower()
    )
    if (
        raw in NONCOMMERCIAL_LICENSES
        or _LICENSE_VERSION_RE.sub("", raw) in NONCOMMERCIAL_LICENSES
    ):
        return "noncommercial"
    if (
        raw in ATTRIBUTION_REQUIRING_LICENSES
        or _LICENSE_VERSION_RE.sub("", raw) in ATTRIBUTION_REQUIRING_LICENSES
    ):
        return "attribution"
    code = normalise_license(raw)
    if code in _PRIVATE_EXACT or any(p in code for p in _PRIVATE_PHRASES):
        return "private"
    terms = PROVIDER_TERMS.get((source.provider or "").strip().lower(), {})
    for term, cls in terms.items():
        if _is_whole_code(code, term):
            return cls
    named = NAMED_LICENSES.get(_code_key(raw))
    if named is not None:
        return named
    if _owes_notice(code):
        return "attribution"
    if any(_is_whole_code(code, w) for w in _FREE_WORDS):
        return "free"
    return "unknown"


def requires_attribution(source: AssetSource) -> bool | None:
    """Whether shipping this asset obliges the user to credit someone.

    Returns ``None`` for an unrecognised or absent licence: "we do not know" is a
    distinct answer from "no", and collapsing them is how an obligation gets
    silently dropped. Private-study material (all rights reserved) also answers
    ``None`` here — the question is not whom to credit but that it may not ship
    at all; :func:`license_class` says so (``"private"``).
    """
    return {"attribution": True, "noncommercial": True, "free": False}.get(
        license_class(source)
    )


def license_restriction(source: AssetSource) -> str | None:
    """What a licence restricts beyond its class's credit, for a report line (an#373).

    >>> license_restriction(AssetSource(provider="freesound", license="cc-by-nc-4.0"))[:24]
    'non-commercial use only '
    >>> license_restriction(AssetSource(provider="p", license="cc-by-4.0")) is None
    True
    >>> license_restriction(AssetSource(provider="user", license="Sonniss-GDC-2.0"))[:24]
    'Sonniss GDC licence 2.0:'
    >>> license_restriction(AssetSource(provider="bbc", license="RemArc"))[:25]
    'left unknown on purpose: '
    """
    terms = provider_terms_restriction(source)
    if terms is not None:
        return terms
    cls = license_class(source)
    key = _code_key(source.license or "")
    if key in NAMED_LICENSE_RESTRICTIONS and cls == NAMED_LICENSES[key]:
        return NAMED_LICENSE_RESTRICTIONS[key]
    unclassed = UNCLASSED_LICENSES.get(key)
    if cls == "unknown" and unclassed is not None:
        return f"left unknown on purpose: {unclassed}"
    return NONCOMMERCIAL_RESTRICTION if cls == "noncommercial" else None


def _restriction_text(x: Any) -> str:
    """One structured restriction (a ``lacing.Restriction``) as a line: its terms (or kind) and parameters."""
    data = x.model_dump(mode="json")
    kind = data.pop("kind", "restriction")
    terms = data.pop("terms", None)
    params = ", ".join(
        f"{k}={', '.join(map(str, v)) if isinstance(v, list) else v}"
        for k, v in sorted(data.items())
        if v is not None
    )
    head = f"{terms}: {kind}" if terms else str(kind)
    return f"{head} ({params})" if params else head


def restrictions_of(source: AssetSource) -> list[str]:
    """Every restriction ``source`` carries beyond its class, as report lines, distinct and in order.

    The provider-terms prose (:func:`provider_terms_restriction`) and each structured
    ``restrictions`` record (an#743), for a library roll-up and ``an library show`` (an#744).

    >>> restrictions_of(AssetSource(provider="elevenlabs", license="elevenlabs-free-plan"))[0][:21]
    'ElevenLabs free plan:'
    >>> restrictions_of(AssetSource(provider="foley", license="CC-BY-4.0", restrictions=[
    ...     {"kind": "revenue_cap", "usd": 1000000, "terms": "stability-community"}]))
    ['stability-community: revenue_cap (usd=1000000)']
    >>> restrictions_of(AssetSource(provider="p", license="cc0-1.0"))
    []
    """
    found = [t for t in (provider_terms_restriction(source),) if t]
    found += [_restriction_text(x) for x in source.restrictions]
    # a stand-in for a version off the search path speaks with the rights it recorded
    recorded = (source.extra or {}).get("recorded_rights")
    if isinstance(recorded, Mapping):
        found += [str(r) for r in recorded.get("restrictions") or []]
    return list(dict.fromkeys(found))


def restriction_breaches(source: AssetSource, use: Any = None) -> list[str]:
    """Why ``use`` breaks each of ``source``'s restrictions, in order; ``[]`` when it meets them (an#743).

    ``use`` is a ``lacing.Use`` (its annual revenue and its territory, an ISO
    3166-1 alpha-2 code or ``"WORLD"`` for online publishing); ``None`` is an
    unstated ``Use()``. Read by lacing (``lacing.restriction_breach``), so it
    fails closed as lacing documents: an unstated revenue or territory against a
    restriction that asks about it, and a restriction of a kind nobody knows,
    are breaches.

    >>> from lacing import Use
    >>> s = AssetSource(provider="foley", license="CC-BY-4.0", restrictions=[
    ...     {"kind": "revenue_cap", "usd": 1_000_000, "terms": "stability-community"}])
    >>> restriction_breaches(s, Use(revenue_usd=50_000))
    []
    >>> restriction_breaches(s)
    ['stability-community: allowed only below $1,000,000 of revenue (state the revenue)']
    """
    if not source.restrictions:
        return []
    from lacing import Use, restriction_breach

    if use is None:
        use = Use()
    elif not isinstance(use, Use):
        raise TypeError(f"use must be a lacing.Use, got {type(use).__name__}")
    return [r for x in source.restrictions if (r := restriction_breach(x, use))]
