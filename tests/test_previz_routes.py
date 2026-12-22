"""A file the previz page asks for and the filesystem cannot give is a 404, not an error."""

import warnings
from pathlib import Path
from types import SimpleNamespace

import pytest

from an.adapters.previz_adapter import _ORIGIN, _answer


def _ask(root, path, served):
    answered = []
    route = SimpleNamespace(
        request=SimpleNamespace(url=f"{_ORIGIN}/{path}"),
        fulfill=lambda **kwargs: answered.append(kwargs),
    )
    _answer(route, root, served)
    return answered


@pytest.mark.parametrize("path", ["x" * 300, "loop", "kept.js"])
def test_a_filesystem_error_answers_404(tmp_path, monkeypatch, path):
    root = tmp_path.resolve()
    (root / "kept.js").write_text("1", encoding="utf-8")
    try:
        (root / "loop").symlink_to(root / "loop")
    except OSError:
        pytest.skip("no symlinks here")

    def refuse(self):
        raise PermissionError(13, "denied", str(self))

    monkeypatch.setattr(Path, "read_bytes", refuse)
    served: dict = {}
    with warnings.catch_warnings(record=True) as warned:
        warnings.simplefilter("always")
        assert _ask(root, path, served) == [{"status": 404, "body": ""}]
    assert served == {}
    if path == "kept.js":  # Windows calls a name too long "not there", with no error
        assert any("answered 404" in str(w.message) for w in warned)
