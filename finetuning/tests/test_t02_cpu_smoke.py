"""CPU smoke readiness must distinguish model loading from terminal HTTP errors."""

import importlib.util
import time
from pathlib import Path
from urllib.error import HTTPError

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "smoke_cpu_server.py"
spec = importlib.util.spec_from_file_location("smoke_cpu_server", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class HealthyResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None


class RunningProcess:
    returncode = None

    def poll(self):
        return None


class HealthSequence:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)

    def open(self, request, timeout):
        outcome = next(self.outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def http_error(code):
    return HTTPError("http://127.0.0.1/health", code, "health", {}, None)


def test_model_loading_503_is_retried_until_health_is_ready(monkeypatch):
    monkeypatch.setattr(module.time, "sleep", lambda _seconds: None)
    opener = HealthSequence([http_error(503), http_error(503), HealthyResponse()])
    assert module.wait_for_health(opener, 18083, RunningProcess(), time.monotonic() + 3) == 2


def test_other_health_http_errors_are_not_retried():
    opener = HealthSequence([http_error(401), HealthyResponse()])
    with pytest.raises(HTTPError) as error:
        module.wait_for_health(opener, 18083, RunningProcess(), time.monotonic() + 3)
    assert error.value.code == 401
