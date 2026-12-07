"""The older scenario tests start with a candle crossing up from below BEP (e.g. 148 -> 152 with BEP 150) to
test the entry / exit rules. The from_above rule (BEP tested from above, 6 Dec 2026) would ignore those
signals, so they run with the rule off; tests marked `from_above` get the real rule."""
import pytest

from bep_support import strategy


def pytest_configure(config):
    config.addinivalue_line("markers", "from_above: run with the real from_above rule")


@pytest.fixture(autouse=True)
def _old_signal_rule(request, monkeypatch):
    if request.node.get_closest_marker("from_above") is None:
        monkeypatch.setattr(strategy, "came_from_above", lambda *a, **k: True)
