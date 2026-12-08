"""Provider-terms and structured restrictions reach the library rights roll-up (an#744).

The class says who may ship what; the restriction says the rest (a revenue cap, an AI
disclosure, a free-plan credit). ``Rights.restrictions`` carries the distinct lines of
everything rolled up, ``an library show`` and ``an library find`` print them, and a
version with none stores and reads exactly as before.
"""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from an.__main__ import build_app
from an.ir.assets import AssetSource, PROVIDER_TERMS_RESTRICTIONS
from an.library import open_library, publish
from an.library.api import find, read_version, show
from an.library.rights import Rights, roll_up

runner = CliRunner()
STABLE = {"provider": "stability", "license": "stability-community"}
OPENAI = {"provider": "openai", "license": "openai-output-owned"}
CAP = {"kind": "revenue_cap", "usd": 1_000_000, "terms": "stability-community"}


@pytest.fixture(autouse=True)
def _temp_roots(tmp_path, monkeypatch):
    monkeypatch.setenv("AN_HOME", str(tmp_path / "roots" / "an"))
    monkeypatch.setenv("CUTAN_HOME", str(tmp_path / "roots" / "cutan"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))


def test_the_roll_up_keeps_the_distinct_restrictions_of_everything_it_rolled_up():
    stable = AssetSource(**STABLE)
    capped = AssetSource(provider="foley", license="CC-BY-4.0", restrictions=[CAP])
    plain = AssetSource(provider="p", license="cc0-1.0")
    rights = roll_up([("a", stable), ("b", stable), ("c", capped), ("d", plain)])
    assert rights.restrictions[0] == PROVIDER_TERMS_RESTRICTIONS["stability-community"]
    assert rights.restrictions[1] == "stability-community: revenue_cap (usd=1000000)"
    assert len(rights.restrictions) == 2  # the same source twice is one line
    # a derivative inherits its parents' restrictions beside its own
    child = roll_up([("self", plain)], inherited=[("parent", rights)])
    assert child.restrictions == rights.restrictions


def test_a_version_with_no_restriction_stores_and_reads_as_before():
    rights = roll_up([("asset", AssetSource(provider="p", license="cc0-1.0"))])
    assert "restrictions" not in rights.to_dict()
    assert Rights.from_dict(rights.to_dict()) == rights
    assert Rights.from_dict({"license_class": "free"}).restrictions == []
    carried = roll_up([("asset", AssetSource(**STABLE))])
    assert Rights.from_dict(carried.to_dict()).restrictions == carried.restrictions


def test_show_and_find_name_the_restriction_of_a_stable_audio_and_an_openai_part():
    lib = open_library("an", records={}, versions={}, blobs={})
    publish(lib, "sound.rain", {"name": "rain"}, source=STABLE)
    publish(lib, "prop.plate", {"name": "plate"}, source=OPENAI)
    publish(lib, "prop.vase", {"name": "vase"}, source={"provider": "p", "license": "cc0-1.0"})
    rain = show(lib, "sound.rain")
    assert PROVIDER_TERMS_RESTRICTIONS["stability-community"] in rain["rights"]["restrictions"]
    plate = show(lib, "prop.plate")
    assert PROVIDER_TERMS_RESTRICTIONS["openai-output-owned"] in plate["rights"]["restrictions"]
    assert "restrictions" not in show(lib, "prop.vase")["rights"]
    version = read_version(lib, "sound.rain", "v001")
    assert version["rights"]["restrictions"] == rain["rights"]["restrictions"]
    hits = {h.asset_id: h for h in find(lib).hits}
    assert hits["sound.rain"].restrictions == rain["rights"]["restrictions"]
    assert hits["prop.vase"].restrictions == [] and "restrictions" not in hits["prop.vase"].to_dict()
    assert hits["prop.plate"].to_dict()["restrictions"] == plate["rights"]["restrictions"]


def test_the_cli_prints_the_restriction_in_show_and_find(tmp_path):
    root = tmp_path / "lib"
    lib = open_library("cutan", root)
    publish(lib, "sound.rain", {"name": "rain"}, source=STABLE)
    app = build_app()
    shown = runner.invoke(app, ["library", "show", "cutan:sound.rain", "--root", str(root)])
    assert shown.exit_code == 0, shown.output
    assert "restrictions: Stability AI Community License" in shown.output
    found = runner.invoke(app, ["library", "find", "--package", "cutan", "--root", str(root)])
    assert found.exit_code == 0, found.output
    assert "restrictions: Stability AI Community License" in found.output
    as_json = runner.invoke(app, ["library", "find", "--package", "cutan", "--root", str(root), "--json-out"])
    assert json.loads(as_json.output)["hits"][0]["restrictions"]


def test_a_parent_off_the_search_path_still_passes_its_recorded_restrictions_on():
    from an.library.api import _recorded_source

    parent = roll_up([("asset", AssetSource(**STABLE))])
    standin = _recorded_source(Rights.from_dict(parent.to_dict()), "an:sound.rain@v001")
    child = roll_up([("parent", standin)])
    assert child.restrictions == parent.restrictions


def test_the_recomputed_restrictions_win_even_when_the_stored_class_is_stricter():
    from an.library.api import _stricter

    stored = Rights("unknown", ["old"], [])  # a version stored before the field
    today = Rights("free", [], ["a restriction in today's wording"])
    out = _stricter(stored, today)
    assert out.license_class == "unknown" and out.restrictions == today.restrictions


def test_a_restriction_the_recomputation_cannot_see_is_kept_from_the_stored_rights():
    """The recomputation can miss a parent or source in another library: the stored
    revenue cap must not disappear on ``show`` or ``promote``."""
    from an.library.api import _stricter

    stored = Rights("attribution", [], ["revenue cap: stored"])
    today = Rights("free", [], [])
    out = _stricter(stored, today)
    assert out.license_class == "attribution" and out.restrictions == ["revenue cap: stored"]
    both = _stricter(Rights("free", [], ["old wording", "same"]), Rights("free", [], ["same", "new"]))
    assert both.restrictions == ["same", "new", "old wording"]


# --- a stand-in for the same bytes keeps their restrictions -------------------

_CAP = {"kind": "revenue_cap", "usd": 1_000_000, "terms": "stability-community"}
_CAP_LINE = "stability-community: revenue_cap (usd=1000000)"
_CC0 = {"provider": "an-tests", "license": "cc0-1.0"}
_HEAD = b"\x89PNG a head with a capped licence"


def _capped_parent(license="CC-BY-4.0"):
    from an.library import open_library, publish

    lib = open_library("cutan", records={}, versions={}, blobs={})
    capped = {"provider": "foley", "license": license, "restrictions": [_CAP]}
    publish(lib, "prop.stu", {"name": "stu"},
            {"parts/head.png": _HEAD, "parts/collar.svg": b"<svg>collar</svg>"},
            source=_CC0, file_sources={"parts/head.png": capped})  # fmt: skip
    return lib


def test_the_same_bytes_in_another_asset_keep_their_cap():
    from an.library import publish

    lib = _capped_parent()
    r = publish(lib, "prop.thief", {"name": "t"}, {"h.png": _HEAD}, source=_CC0)
    assert r.rights.license_class == "attribution"
    assert _CAP_LINE in r.rights.restrictions


def test_a_free_file_with_a_cap_keeps_it_in_another_asset():
    from an.library import publish

    lib = _capped_parent(license="cc0-1.0")
    r = publish(lib, "prop.thief", {"name": "t"}, {"h.png": _HEAD}, source=_CC0)
    assert _CAP_LINE in r.rights.restrictions


def test_a_file_a_relicence_does_not_cover_keeps_its_cap():
    import warnings

    from an.library import publish

    lib = _capped_parent()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        r = publish(lib, "prop.stu", {"name": "stu"},
                    {"heads/h.png": _HEAD, "parts/collar.svg": b"<svg>collar</svg>"},
                    source=_CC0, relicense={"by": "tests", "reason": "collar drawn"})  # fmt: skip
    assert _CAP_LINE in r.rights.restrictions


def test_new_bytes_in_a_capped_lineage_keep_the_cap_when_copied():
    """A file nothing itemises is bound by the version's own label, lineage included:
    its cap must travel with its bytes as its class does."""
    from an.library import open_library, publish

    lib = open_library("cutan", records={}, versions={}, blobs={})
    capped = {"provider": "foley", "license": "CC-BY-4.0", "restrictions": [_CAP]}
    publish(lib, "prop.par", {"name": "p"}, {"a.png": b"parent bytes"}, source=capped)
    kid = publish(lib, "prop.kid", {"name": "k"}, {"b.png": b"kid bytes"},
                  source=_CC0, derived_from=["cutan:prop.par@v001"])  # fmt: skip
    assert _CAP_LINE in kid.rights.restrictions
    thief = publish(lib, "prop.thief", {"name": "t"}, {"b.png": b"kid bytes"}, source=_CC0)
    assert _CAP_LINE in thief.rights.restrictions
    publish(lib, "prop.par", {"name": "p"}, {"a.png": b"parent bytes", "c.png": b"v2 bytes"},
            source=_CC0)  # fmt: skip
    copy = publish(lib, "prop.copy", {"name": "c"}, {"c.png": b"v2 bytes"}, source=_CC0)
    assert _CAP_LINE in lib.versions["prop.par@v002"]["rights"]["restrictions"]
    assert _CAP_LINE in copy.rights.restrictions  # new bytes of a capped chain


def test_reindex_changes_lists_a_restriction_only_change():
    from an.library import open_library, publish
    from an.library.api import reindex_changes

    lib = _capped_parent()
    publish(lib, "prop.thief", {"name": "t"}, {"h.png": _HEAD}, source=_CC0)
    store = lib.blob_rights
    for digest in list(store):  # an index written before statements carried restrictions
        store[digest] = {
            k: {kk: vv for kk, vv in st.items() if kk != "restrictions"}
            for k, st in store[digest].items()
        }
    changes = reindex_changes(lib)
    assert changes and all(c.before == c.after for c in changes)
    assert any(_CAP_LINE in str(c) for c in changes)


def test_itemised_new_bytes_under_a_capped_parent_keep_the_cap_when_copied():
    from an.library import open_library, publish

    lib = open_library("cutan", records={}, versions={}, blobs={})
    capped = {"provider": "foley", "license": "CC-BY-4.0", "restrictions": [_CAP]}
    publish(lib, "prop.par", {"name": "p"}, {"a.png": b"parent bytes"}, source=capped)
    publish(lib, "prop.kid", {"name": "k"}, {"n.png": b"new kid bytes"}, source=_CC0,
            derived_from=["cutan:prop.par@v001"], file_sources={"n.png": _CC0})  # fmt: skip
    thief = publish(lib, "prop.thief", {"name": "t"}, {"n.png": b"new kid bytes"}, source=_CC0)
    assert _CAP_LINE in thief.rights.restrictions


def test_a_relicence_with_a_cap_binds_itemised_bytes_too():
    import warnings

    from an.library import open_library, publish

    lib = open_library("cutan", records={}, versions={}, blobs={})
    capped = {"provider": "foley", "license": "CC-BY-4.0", "restrictions": [_CAP]}
    publish(lib, "prop.a", {"name": "a"}, {"n.png": b"n bytes"}, source=_CC0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        publish(lib, "prop.a", {"name": "a"}, {"n.png": b"n bytes"}, source=capped,
                relicense={"by": "t", "reason": "r"}, file_sources={"n.png": _CC0})  # fmt: skip
    thief = publish(lib, "prop.thief", {"name": "t"}, {"x.png": b"n bytes"}, source=_CC0)
    assert _CAP_LINE in thief.rights.restrictions
