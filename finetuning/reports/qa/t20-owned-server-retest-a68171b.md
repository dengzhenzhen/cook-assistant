# T20 owned server and startup cleanup independent QA

Fixed DEV versions `01884c0`, `8e1f69b`, and `a68171b`, integrated in the independent QA worktree as `8a5c660` and `9b45fda`. This QA uses in-memory HTTP, a fake child process, and isolated SQLite. It never starts llama-server, a model, or a cloud request.

The QA counterexamples verify that changed serving model bytes stop before process creation; the actual launch arguments bind the pinned server/model, numeric loopback port, measured context/threads/concurrency, CPU-only and non-thinking flags; the generated temporary credential is sent on the authorized probe; a child that exits before inference fails the request; an already open port with an unauthenticated `/tokenize` endpoint cannot satisfy startup; and close terminates and reaps the owned child. The committed DEV startup-failure test also confirms disposal of the SQLAlchemy engine if the local provider fails to start. Fixed runtime settings are compared with the T18 measured profile before launch.

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t20_backend_qa.py backend/tests/test_local_provider.py backend/tests/test_continuous_integration.py` → **19 passed, exit 0**. QA-owned Ruff 0.14.5 → **passed**. One Starlette TestClient deprecation warning remains. The approved test environment is used because default sandbox TestClient teardown stalls.

Process behavior was verified with a fake subprocess; real Q5 startup, credentials against real llama-server, target throughput, real approved release, Gold, and runtime KB are **NOT RUN / BLOCKED** in this QA. The MAIN engineering smoke is separate evidence and does not establish deployment eligibility.
