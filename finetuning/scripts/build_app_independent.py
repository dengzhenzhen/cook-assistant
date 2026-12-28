"""Build engineering-only cases from authored recipes, without any teacher responses."""

import argparse
import hashlib
import json
from pathlib import Path

from score_app_action_coverage import rules
from service.deepseek import SYSTEM


def build(lines, excluded):
    examples, references = [], []
    seen = set(excluded)
    for line in lines:
        name, body, *specs = line.split("|")
        text = name + "\n" + body
        identities = {"".join(field.split()).casefold() for field in [name, body, text]}
        if not name or not body or seen & identities:
            raise ValueError("Overlapping or empty case")
        seen.update(identities)
        receipt = hashlib.sha256(text.encode()).hexdigest()
        actions = []
        for spec in specs:
            quote, food, action = spec.split(":")
            if quote not in body:
                raise ValueError(f"Unanchored action in {name}: {quote}")
            actions.append(
                dict(
                    quote=quote,
                    food_regex=food.replace("~", "|"),
                    action_regex=action.replace("~", "|"),
                )
            )
        list(rules(text, actions))
        examples.append(
            dict(
                receipt=receipt,
                name=name,
                messages=[dict(role="system", content=SYSTEM), dict(role="user", content=text)],
            )
        )
        references.append(dict(receipt=receipt, actions=actions))
    return examples, references


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--pack", type=Path, required=True)
    cli.add_argument("--cases", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    forbidden = set()
    for split in ("train", "validation"):
        for row in map(json.loads, (args.pack / (split + ".jsonl")).read_bytes().splitlines()):
            if row["messages"][0]["content"] != SYSTEM:
                raise ValueError("Different system prompt")
            raw = row["messages"][1]["content"]
            for value in (raw, row["name"], raw.partition("\n")[2]):
                forbidden.add("".join(value.split()).casefold())
    data, refs = build(args.cases.read_text().splitlines(), forbidden)
    if len(data) != 32:
        raise ValueError("Expected 32 cases")
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "validation.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in data)
    )
    (args.output / "actions.json").write_text(json.dumps(refs, ensure_ascii=False, indent=2))
    existing = [
        dict(receipt=r["receipt"], name=r["name"], messages=r["messages"][:2])
        for r in map(json.loads, (args.pack / "validation.jsonl").read_bytes().splitlines())
    ]
    original = json.loads(
        (Path(__file__).resolve().parents[1] / "configs/app-action-coverage-v1.json").read_bytes()
    )
    if len(existing) != 16 or [r["receipt"] for r in existing] != [r["receipt"] for r in original]:
        raise ValueError("Expected the pinned validation order")
    (args.output / "all.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in existing + data)
    )
    (args.output / "all-actions.json").write_text(json.dumps(original + refs, ensure_ascii=False))
    print(len(data), sum(len(r["actions"]) for r in refs))
