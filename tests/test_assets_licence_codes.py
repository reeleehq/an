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
    normalise_license,
)

#: foley's codes as it writes them, and the class an now gives each.
FOLEY_CODES = {
    "Sonniss-GDC": "free",
    "Pixabay-Content": "free",
    "user-owned": "free",
    "procedural-free": "free",
    "CC-Sampling+-1.0": "noncommercial",
    "research-only": "private",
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


@pytest.mark.parametrize("code", [c for c, k in FOLEY_CODES.items() if k == "unknown"])
def test_a_code_left_unknown_says_why(code):
    assert normalise_license(code) in UNCLASSED_LICENSES
    reason = license_restriction(AssetSource(provider="foley", license=code))
    assert reason.startswith("left unknown on purpose: ")


def test_a_restricted_named_licence_names_its_restriction():
    for code in NAMED_LICENSE_RESTRICTIONS:
        assert code in NAMED_LICENSES
    source = AssetSource(provider="user", license="Pixabay-Content")
    assert "Standalone" in license_restriction(
        source
    ) or "on its own" in license_restriction(source)


def test_sampling_is_not_sampling_plus():
    """CC Sampling 1.0 (no plus) is another, stricter licence: it stays unknown."""
    assert (
        license_class(AssetSource(provider="p", license="CC-Sampling-1.0")) == "unknown"
    )


def test_the_elevenlabs_plan_codes_still_win_for_their_provider():
    assert (
        license_class(
            AssetSource(provider="elevenlabs", license="elevenlabs-paid-plan")
        )
        == "free"
    )
