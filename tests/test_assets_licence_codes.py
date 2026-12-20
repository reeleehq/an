"""foley's licence codes, each classed from a first-hand reading or left unknown with a reason (an#756)."""

from __future__ import annotations

import pytest

from an.ir.assets import (
    NAMED_LICENSE_RESTRICTIONS,
    NAMED_LICENSES,
    UNCLASSED_LICENSES,
    AssetSource,
    license_class,
    license_restriction,
)

#: foley's codes as it writes them (and ``Sonniss-GDC-2.0``, recorded outside
#: foley), and the class an gives each.
FOLEY_CODES = {
    "Sonniss-GDC-2.0": "free",
    "Pixabay-Content": "free",
    "procedural-free": "free",
    "research-only": "private",
    "Sonniss-GDC": "unknown",
    "user-owned": "unknown",
    "CC-Sampling+-1.0": "unknown",
    "owned-pack": "unknown",
    "ElevenLabs-SFX": "unknown",
    "RemArc": "unknown",
    "fal-partner-unverified": "unknown",
    "Tencent-Hunyuan-Community": "unknown",
}


@pytest.mark.parametrize(
    "provider", ["user", "sonniss", "pixabay", "elevenlabs", "foley"]
)
@pytest.mark.parametrize("code, expected", FOLEY_CODES.items())
def test_each_foley_code_is_classed_whatever_the_provider(code, expected, provider):
    assert license_class(AssetSource(provider=provider, license=code)) == expected


@pytest.mark.parametrize(
    "code",
    [
        "user-owned but downloaded from youtube",
        "procedural-free-but-sampled",
        "sonniss-gdc-old",
        "Sonniss-GDC-1.0",
        "pixabay-content ai generated",
        "CC-Sampling-1.0",
    ],
)
def test_a_code_that_only_starts_like_a_named_one_is_not_it(code):
    """Codes match whole: a statement with more words, another version or the
    Sampling licence without its plus is not the code that was read."""
    assert license_class(AssetSource(provider="user", license=code)) == "unknown"


@pytest.mark.parametrize("code", [c for c, k in FOLEY_CODES.items() if k == "unknown"])
def test_a_code_left_unknown_says_why(code):
    reason = license_restriction(AssetSource(provider="foley", license=code))
    assert reason.startswith("left unknown on purpose: ")


def test_the_reason_reaches_the_credits_line():
    from an.credits import CreditEntry, _detail

    source = AssetSource(provider="bbc", license="RemArc")
    assert "left unknown on purpose" in _detail(
        CreditEntry(asset="sounds/door.wav", source=source)
    )


@pytest.mark.parametrize(
    "code, words",
    [("Sonniss-GDC-2.0", "train AI"), ("Pixabay-Content", "recognisable person")],
)
def test_a_restricted_named_licence_names_its_restriction(code, words):
    assert words in license_restriction(AssetSource(provider="user", license=code))


def test_the_tables_agree():
    assert set(NAMED_LICENSE_RESTRICTIONS) <= set(NAMED_LICENSES)
    assert not set(NAMED_LICENSES) & set(UNCLASSED_LICENSES)


def test_the_elevenlabs_plan_codes_still_win_for_their_provider():
    source = AssetSource(provider="elevenlabs", license="elevenlabs-paid-plan")
    assert license_class(source) == "free"


@pytest.mark.parametrize(
    "code, expected",
    [
        ("Apache License, Version 2.0", "attribution"),
        ("Apache Software License", "attribution"),
        ("The MIT License (MIT)", "attribution"),
        ("ISC License (ISC)", "attribution"),
        ("MIT-00", "unknown"),
        ("mit-0", "unknown"),
        # a reservation in another script, or in full-width letters, fails closed (an#908)
        ("MIT только некоммерческое использование", "unknown"),
        ("ＣＣ０ 商用利用禁止", "unknown"),
        ("CC0 非商用", "unknown"),
        ("ＣＣ０", "free"),
    ],
)
def test_common_notice_titles_and_foreign_reservations(code, expected):
    assert license_class(AssetSource(provider="p", license=code)) == expected


def test_provider_terms_and_mit0_and_fullwidth_codes_fail_closed():
    assert (
        license_class(
            AssetSource(provider="elevenlabs", license="elevenlabs-paid-plan 日本のみ")
        )
        == "unknown"
    )
    assert (
        license_class(AssetSource(provider="p", license="MIT-0 License (MIT-0)"))
        == "unknown"
    )
    assert (
        license_class(AssetSource(provider="p", license="ＣＣ-ＢＹ-４.０"))
        == "attribution"
    )
    assert (
        license_class(AssetSource(provider="p", license="Apache™ License 2.0"))
        == "attribution"
    )
