"""Replay App masks offline after training; no observation of historical gradients."""

import argparse
import json
import os
import random
from collections import Counter
from pathlib import Path

from run_app_sft import CONFIG, ENV, MODEL, answer_pair, dataset

from recipe_distillation.pilot_training import PilotConfig, _file_sha, mask_assistant_answer
from recipe_distillation.split_pack import load_pinned_tokenizer


def check(row, tokenizer, context):
    messages = row["messages"]
    feature = mask_assistant_answer(tokenizer, messages, context)
    prefix = tokenizer.apply_chat_template(
        messages[:-1], tokenize=False, add_generation_prompt=True, enable_thinking=False
    )
    rendered = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=False, enable_thinking=False
    )

    def encode(text):
        return tokenizer.encode(text, add_special_tokens=False)

    full = encode(rendered)
    start = len(encode(prefix))
    target = encode(messages[-1]["content"]) + [tokenizer.eos_token_id]
    end = start + len(target)
    if (
        not start
        or not rendered.startswith(prefix + messages[-1]["content"])
        or full[start:end] != target
        or full != feature["input_ids"]
        or len(full) != row["tokens"]
        or row["answer_tokens"] != len(target)
        or feature["prefix_tokens"] != start
        or feature["answer_tokens_with_eos"] != len(target)
        or feature["masked_template_tail_tokens"] != len(full) - end
        or feature["labels"] != [-100] * start + target + [-100] * (len(full) - end)
    ):
        raise ValueError("Mask or template boundary mismatch")
    ids, labels = answer_pair(feature)
    if ids != full[: end - 1] or labels != target or len(ids) - len(labels) != start - 1:
        raise ValueError("Causal shift mismatch")
    return dict(
        tokens=len(full),
        ignored_prefix=start,
        answer=len(target) - 1,
        eos=1,
        ignored_tail=len(full) - end,
    )


def intervals(row):
    start = row["ignored_prefix"]
    eos = start + row["answer"]
    return (
        f"[0,{start}) 前缀忽略 | [{start},{eos}) 回答计损失 | [{eos},{eos + 1}) EOS 计损失"
        f" | [{eos + 1},{row['tokens']}) 尾部忽略 | 预测位置 [{start - 1},{eos})"
    )


def check_history(history, counts, accumulation):
    if len(history) * accumulation != len(counts):
        raise ValueError("Training history length mismatch")
    for i, step in enumerate(history):
        tokens = sum(counts[i * accumulation : (i + 1) * accumulation])
        if step["step"] != i + 1 or step["tokens"] != tokens:
            raise ValueError(f"Training token mismatch at step {i + 1}")


def replay(data, training, model):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    train, val = dataset(data)
    metrics = json.loads((training / "metrics.json").read_bytes())
    config = PilotConfig.model_validate_json(CONFIG.read_bytes())
    tokenizer, info = load_pinned_tokenizer(model, ENV)
    binding = dict(
        manifest=_file_sha(data / "manifest.json"),
        config=_file_sha(CONFIG),
        student=json.loads(ENV.read_bytes())["student"],
    )
    if (
        metrics["binding"] != binding
        or metrics["config"] != config.model_dump(mode="json")
        or metrics["tokenizer"] != info
        or json.loads((data / "manifest.json").read_bytes())["tokenizer"] != info
        or metrics["status"] != "completed"
        or metrics["step"] != 250
        or metrics["steps"] != 250
        or metrics["train_count"] != len(train)
        or metrics["validation_count"] != len(val)
        or len(val) != 16
        or config.gradient_accumulation_steps != 8
    ):
        raise ValueError("Run binding, configuration or completion mismatch")
    random.Random(config.seed).shuffle(train)
    result = dict(
        scope="post_training_replay_only",
        manifest=binding["manifest"],
        metrics_sha256=_file_sha(training / "metrics.json"),
        seed=config.seed,
    )
    for name, rows in (("train", train), ("validation", val)):
        counts = []
        totals = Counter()
        for row in rows:
            values = check(row, tokenizer, config.max_context_tokens)
            if not counts:
                result[name + "_first_intervals"] = intervals(values)
            totals.update(values)
            counts.append(values["tokens"])
        result[name] = dict(totals, count=len(rows), max_tokens=max(counts))
        if name == "train":
            check_history(metrics["history"], counts, config.gradient_accumulation_steps)
            result["matched_steps"] = len(metrics["history"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--training", type=Path, required=True)
    parser.add_argument("--model", type=Path, default=MODEL)
    args = parser.parse_args()
    print(json.dumps(replay(args.data, args.training, args.model), ensure_ascii=False, indent=2))
