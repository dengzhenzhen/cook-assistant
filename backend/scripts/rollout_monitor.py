"""T21 offline rollout receipts, aggregation and rollback; LIVE activation is disabled."""

import argparse
import json
from pathlib import Path

from service.rollout_monitor import RolloutStore


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    commands = parser.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init")
    init.add_argument("--release-sha", required=True)
    init.add_argument("--prior-release-sha")
    init.add_argument("--phase", choices=("shadow",), default="shadow")
    init.add_argument("--scope", default="SIMULATED")
    guard = commands.add_parser("configure-guard")
    guard.add_argument("--policy", type=Path, required=True)
    assign = commands.add_parser("assign")
    assign.add_argument("--request-id", required=True)
    assign.add_argument("--principal-hash", required=True)
    assign.add_argument("--source-hash", required=True)
    assign.add_argument("--mode", choices=("extract_text", "retrieve_by_name"), required=True)
    assign.add_argument("--source-class", choices=("full_text", "name_only", "image", "unknown"),
                        required=True)
    event = commands.add_parser("record")
    event.add_argument("--event", type=Path, required=True)
    promote = commands.add_parser("promote")
    promote.add_argument("--canary-percent", type=int, required=True)
    rollback = commands.add_parser("rollback")
    rollback.add_argument("--receipt-id", required=True)
    rollback.add_argument("--reason", required=True)
    report = commands.add_parser("report")
    report.add_argument("--output", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    store = RolloutStore(args.database)
    try:
        if args.action == "init":
            value = store.initialize(release_sha=args.release_sha,
                                     prior_release_sha=args.prior_release_sha,
                                     phase=args.phase, canary_percent=0,
                                     scope=args.scope)
        elif args.action == "configure-guard":
            value = store.configure_guard(json.loads(args.policy.read_text(encoding="utf-8")))
        elif args.action == "assign":
            value = store.assign(request_id=args.request_id, principal_hash=args.principal_hash,
                                 source_hash=args.source_hash, mode=args.mode,
                                 source_class=args.source_class)
        elif args.action == "record":
            value = store.record(json.loads(args.event.read_text(encoding="utf-8")))
        elif args.action == "promote":
            value = store.promote(canary_percent=args.canary_percent)
        elif args.action == "rollback":
            value = store.rollback(receipt_id=args.receipt_id, reason=args.reason)
        elif args.action == "verify":
            value = store.report()
            if value != json.loads(args.report.read_text(encoding="utf-8")):
                raise ValueError("T21 report no longer matches atomic assignment/event snapshot")
            value = {"version": value["version"], "status": "REPLAY_MATCH"}
        else:
            value = store.report()
            if args.output is not None:
                with args.output.open("x", encoding="utf-8") as handle:
                    json.dump(value, handle, ensure_ascii=False, sort_keys=True, allow_nan=False)
                    handle.write("\n")
        print(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False))
        return 0
    except (ValueError, OSError, json.JSONDecodeError) as error:
        parser.error(str(error))
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
