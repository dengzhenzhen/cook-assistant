"""Flag disconnected task graphs for review only. No edges are changed."""

import argparse
import json
from pathlib import Path

from pack_app_sft import unique
from run_app_sft import CONFIG, ENV, _file_sha, dataset
from score_app_smoke import indexed
from service.deepseek import AIError, parse_result


def components(raw):
    tasks = json.loads(raw, object_pairs_hook=unique)["tasks"]
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("missing_tasks")
    graph = {}
    for task in tasks:
        key = task["id"]
        if not isinstance(key, str) or not key or key in graph:
            raise ValueError("invalid_task_id")
        graph[key] = set()
    for task in tasks:
        deps = task.get("dependencies", [])
        if not isinstance(deps, list):
            raise ValueError("invalid_dependencies")
        for dep in deps:
            key = task["id"]
            graph[key].add(dep)
            graph[dep].add(key)
    seen = set()
    groups = []
    for key in graph:
        if key in seen:
            continue
        group = set()
        stack = [key]
        while stack:
            node = stack.pop()
            if node not in group:
                group.add(node)
                stack.extend(graph[node] - group)
        seen.update(group)
        groups.append(sorted(group))
    return groups


def inspect(rows):
    review = []
    errors = []
    count = 0
    for count, (receipt, raw) in enumerate(rows, 1):
        item = dict(line=count, receipt=receipt, app_parse=True)
        try:
            parse_result(raw, "text")
        except (
            AIError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            RecursionError,
            OverflowError,
            IndexError,
        ) as exc:
            item.update(app_parse=False, app_error=type(exc).__name__)
        try:
            groups = components(raw)
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError, IndexError) as exc:
            item["graph_error"] = type(exc).__name__
        else:
            if len(groups) > 1:
                review.append(dict(item, components=groups))
        if not item["app_parse"] or "graph_error" in item:
            errors.append(item)
    return dict(count=count, review_count=len(review), review=review, errors=errors)


def audit(data, evaluation):
    train, val = dataset(data)
    binding = json.loads((evaluation / "binding.json").read_bytes(), object_pairs_hook=unique)
    report = json.loads((evaluation / "report.json").read_bytes(), object_pairs_hook=unique)
    expected = dict(
        manifest=_file_sha(data / "manifest.json"),
        config=_file_sha(CONFIG),
        student=json.loads(ENV.read_bytes())["student"],
    )
    if binding["training"] != expected or report["binding"] != binding:
        raise ValueError("Evaluation binding mismatch")
    predictions = indexed(evaluation / "adapter.jsonl")
    receipts = [r["receipt"] for r in val]
    if (
        len(val) != 16
        or report["count"] != 16
        or list(predictions) != receipts
        or [r["receipt"] for r in report["rows"]] != receipts
    ):
        raise ValueError("Evaluation receipt mismatch")

    def teachers(rows):
        for row in rows:
            answer = row["messages"][-1]
            if answer["role"] != "assistant":
                raise ValueError("Missing assistant label")
            yield row["receipt"], answer["content"]

    return dict(
        scope="review_only",
        binding=binding,
        adapter_sha256=_file_sha(evaluation / "adapter.jsonl"),
        train=inspect(teachers(train)),
        validation=inspect(teachers(val)),
        adapter=inspect((key, row["prediction"]) for key, row in predictions.items()),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--evaluation", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.data, args.evaluation), ensure_ascii=False, indent=2))
