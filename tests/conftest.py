import io
import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    """Never touch the real ~/.cache or pick up a user's OBF_OVERPASS_URL in tests."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("OBF_OVERPASS_URL", raising=False)


@pytest.fixture
def sample_elements():
    return json.loads((FIXTURES / "overpass_sample.json").read_text("utf-8"))["elements"]


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def fake_opener(responses):
    """responses: list of dict (JSON body) or Exception, consumed in order."""
    calls = []

    def _open(req, timeout=None):
        calls.append(req.full_url)
        r = responses[len(calls) - 1]
        if isinstance(r, Exception):
            raise r
        return FakeResponse(json.dumps(r).encode())

    _open.calls = calls
    return _open
