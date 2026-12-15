"""runtime_flags 신규 플래그(allow_short, guard_budget_usd, guard_max_splits) 검증."""
import json
import math

import pytest

import config
import runtime_flags


@pytest.fixture(autouse=True)
def isolated_flags(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime_flags, "FLAGS_PATH", str(tmp_path / "data" / "runtime_flags.json"))
    monkeypatch.setattr(config, "LIQ_GUARD_ALLOW_SHORT", False)
    monkeypatch.setattr(config, "LIQ_GUARD_BUDGET_USD", 100.0)
    monkeypatch.setattr(config, "LIQ_GUARD_MAX_SPLITS", 0)


def test_allow_short_flag(monkeypatch):
    assert runtime_flags.allow_short() is False
    monkeypatch.setattr(config, "LIQ_GUARD_ALLOW_SHORT", True)
    assert runtime_flags.allow_short() is True
    runtime_flags.set_allow_short(False)
    assert runtime_flags.allow_short() is False
    runtime_flags.set_allow_short(True)
    assert runtime_flags.allow_short() is True


def test_guard_budget_usd_validation_and_override():
    assert runtime_flags.guard_budget_usd() == 100.0
    runtime_flags.set_guard_budget_usd(1000)
    assert runtime_flags.guard_budget_usd() == 1000.0
    for bad in (0, 0.0, -10.0, math.nan, math.inf, -math.inf, True, "100"):
        with pytest.raises(ValueError):
            runtime_flags.set_guard_budget_usd(bad)
    assert runtime_flags.guard_budget_usd() == 1000.0
    with open(runtime_flags.FLAGS_PATH, "w", encoding="utf-8") as f:
        json.dump({"guard_budget_usd": -5}, f)
    assert runtime_flags.guard_budget_usd() == 100.0


def test_guard_max_splits_validation_and_override(monkeypatch):
    assert runtime_flags.guard_max_splits() == 0
    monkeypatch.setattr(config, "LIQ_GUARD_MAX_SPLITS", 3)
    assert runtime_flags.guard_max_splits() == 3
    runtime_flags.set_guard_max_splits(5)
    assert runtime_flags.guard_max_splits() == 5
    runtime_flags.set_guard_max_splits(0)
    assert runtime_flags.guard_max_splits() == 0
    for bad in (-1, 1.5, True, False, math.nan, "5"):
        with pytest.raises(ValueError):
            runtime_flags.set_guard_max_splits(bad)
    assert runtime_flags.guard_max_splits() == 0
    with open(runtime_flags.FLAGS_PATH, "w", encoding="utf-8") as f:
        json.dump({"guard_max_splits": 2.5}, f)
    assert runtime_flags.guard_max_splits() == 3
