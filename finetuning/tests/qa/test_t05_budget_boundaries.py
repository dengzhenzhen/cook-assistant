"""Independent T05 budget-boundary checks; HTTP stays in a local transport."""

import math
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from recipe_distillation.collection import (
    REQUEST_PRICE_USD,
    CallBudget,
    DeepSeekClient,
    DomainGate,
    RequestFailure,
)


class LocalTransport(httpx.BaseTransport):
    """Exercise the live budget path without making a network connection."""

    def __init__(self, requests):
        self.requests = requests

    def handle_request(self, request):
        self.requests.append(request.url.path)
        return httpx.Response(200, json={"results": []})


@pytest.mark.parametrize("field", ["max_calls", "max_cost_usd"])
@pytest.mark.parametrize("value", [math.nan, math.inf])
def test_nonfinite_live_budget_is_rejected_before_http(field, value):
    limits = {"max_calls": 2, "max_cost_usd": 2 * REQUEST_PRICE_USD}
    limits[field] = value
    with pytest.raises(ValueError):
        CallBudget(**limits, allow_paid=True)


@pytest.mark.parametrize("field", ["max_calls", "max_cost_usd"])
@pytest.mark.parametrize("value", [-1, -math.inf])
def test_negative_live_budget_is_rejected(field, value):
    limits = {"max_calls": 2, "max_cost_usd": 2 * REQUEST_PRICE_USD}
    limits[field] = value
    with pytest.raises(ValueError):
        CallBudget(**limits, allow_paid=True)


@pytest.mark.parametrize("field", ["max_calls", "max_cost_usd"])
def test_boolean_live_budget_is_rejected(field):
    limits = {"max_calls": 2, "max_cost_usd": 2 * REQUEST_PRICE_USD}
    limits[field] = True
    with pytest.raises(ValueError):
        CallBudget(**limits, allow_paid=True)


def test_finite_call_and_cost_limits_stop_local_http():
    requests = []
    client = DeepSeekClient(
        "fake", LocalTransport(requests), max_attempts=1,
        gate=DomainGate(interval_seconds=0),
    )
    budget = CallBudget(1, REQUEST_PRICE_USD, allow_paid=True)
    try:
        client.request("search", {"query": "菜"}, budget, time.monotonic() + 5)
        with pytest.raises(RequestFailure, match="budget_exhausted"):
            client.request("search", {"query": "菜"}, budget, time.monotonic() + 5)
        assert requests == ["/v1/tools/search"]
        assert budget.calls == 1
    finally:
        client.close()


def test_cost_below_one_request_price_blocks_local_http():
    requests = []
    client = DeepSeekClient(
        "fake", LocalTransport(requests), max_attempts=1,
        gate=DomainGate(interval_seconds=0),
    )
    budget = CallBudget(1, REQUEST_PRICE_USD - 5e-13, allow_paid=True)
    try:
        with pytest.raises(RequestFailure, match="budget_exhausted"):
            client.request("search", {"query": "菜"}, budget, time.monotonic() + 5)
        assert requests == []
    finally:
        client.close()


@pytest.mark.parametrize("value", ["nan", "inf"])
def test_cli_rejects_nonfinite_cost_before_key_lookup(tmp_path: Path, value):
    root = Path(__file__).resolve().parents[3]
    script = root / "finetuning/scripts/collect_sources.py"
    result = subprocess.run(
        [sys.executable, str(script), "--database", str(tmp_path / "unused.sqlite"),
         "deepseek", "--seed-id", "seed", "--dish-name", "菜",
         "--license-basis", "test license", "--allow-paid", "--max-calls", "1",
         "--max-cost-usd", value],
        env={"PYTHONPATH": f"{root / 'backend'}:{root / 'finetuning/src'}"},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert "budget" in result.stderr or "finite" in result.stderr
    assert "COOK_DEEPSEEK_API_KEY" not in result.stderr
    assert not (tmp_path / "unused.sqlite").exists()


def test_cli_rejects_negative_infinity_before_key_lookup(tmp_path: Path):
    root = Path(__file__).resolve().parents[3]
    script = root / "finetuning/scripts/collect_sources.py"
    result = subprocess.run(
        [sys.executable, str(script), "--database", str(tmp_path / "unused.sqlite"),
         "deepseek", "--seed-id", "seed", "--dish-name", "菜",
         "--license-basis", "test license", "--allow-paid", "--max-calls", "1",
         "--max-cost-usd=-inf"],
        env={"PYTHONPATH": f"{root / 'backend'}:{root / 'finetuning/src'}"},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert "invalid call budget" in result.stderr
    assert not (tmp_path / "unused.sqlite").exists()


@pytest.mark.parametrize("value", [1.0, 1.5, "1", None])
def test_noninteger_call_limit_is_rejected(value):
    with pytest.raises(ValueError, match="invalid call budget"):
        CallBudget(value, REQUEST_PRICE_USD, allow_paid=True)


@pytest.mark.parametrize("field,value", [
    ("max_calls", math.nan), ("max_calls", True),
    ("max_cost_usd", math.inf), ("max_cost_usd", True),
    ("price_per_call_usd", math.nan), ("price_per_call_usd", True),
    ("allow_paid", False), ("simulated", 1),
])
def test_mutated_budget_is_revalidated_before_reserve(field, value):
    budget = CallBudget(2, 2 * REQUEST_PRICE_USD, allow_paid=True)
    setattr(budget, field, value)
    with pytest.raises(ValueError):
        budget.reserve()
    assert budget.calls == 0


@pytest.mark.parametrize("kind,payload", [
    ("search", {"query": "菜"}), ("fetch", {"url": "https://example.org/a"}),
])
@pytest.mark.parametrize("price", [0, REQUEST_PRICE_USD - 1e-8])
def test_live_request_rejects_underpriced_reservation_before_http(kind, payload, price):
    requests = []
    client = DeepSeekClient("fake", LocalTransport(requests), gate=DomainGate(interval_seconds=0))
    budget = CallBudget(2, 2 * REQUEST_PRICE_USD, allow_paid=True,
                        price_per_call_usd=price)
    try:
        with pytest.raises(ValueError, match="Search/Fetch call price"):
            client.request(kind, payload, budget, time.monotonic() + 5)
        assert budget.calls == 0
        assert requests == []
    finally:
        client.close()
