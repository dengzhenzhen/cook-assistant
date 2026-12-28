"""Score the fixed App 2k engineering base-model pair, with LoRA reported separately."""

import argparse
import json
import os
import subprocess
from collections import Counter
from pathlib import Path

from evaluate_app_qwen35 import PROFILE, digest
from run_app_sft import CONFIG, ENV, ROOT, _file_sha, dataset
from score_app_smoke import CHECKS, assess, indexed

from recipe_distillation.t23_training import FILE_HASHES, LOADER, REPO, REVISION

# The historical Qwen3 evaluation predates per-row checksums. Pin the original files.
ARCHIVE = {
    "base": "80a5fde2f6943ea62ea99fe0abfa7f8268fd46d6b8f09375691df52c77e5b382",
    "adapter": "5c1dc18c8ab4101321c60e986dc67129cce6a46d98ebd05342b53df61b237b0d",
}
TOKENIZER_SHA = "5f9e4d4901a92b997e463c1f46055088b6cca5ca61a6522d1b9f64c4bb81cb42"


def bindings(manifest, strict, comparison):
    common = dict(context=4096, max_new_tokens=2048, batch_size=4)
    if any(b[k] != v for b in (strict, comparison) for k, v in common.items()):
        raise ValueError("Generation limits mismatch")
    if strict["training"] != dict(
        manifest=manifest, config=_file_sha(CONFIG), student=json.loads(ENV.read_bytes())["student"]
    ):
        raise ValueError("Qwen3 binding mismatch")
    pin = comparison["model"]
    tok = comparison["tokenizer"]
    if (
        comparison["manifest"] != manifest
        or comparison["scope"] != "engineering_only"
        or comparison["do_sample"] is not False
        or comparison["num_beams"] != 1
        or comparison["dtype"] != "float16"
        or comparison["transformers"] != "5.3.0"
        or pin["files"] != FILE_HASHES
        or pin["loader"] != LOADER
        or pin["profile_sha256"] != _file_sha(PROFILE)
        or any(entry["repo"] != REPO or entry["revision"] != REVISION for entry in (pin, tok))
        or tok["tokenizer_config_sha256"] != FILE_HASHES["tokenizer_config.json"]
        or tok["chat_template_sha256"] != FILE_HASHES["chat_template.jinja"]
        or tok["text_template_policy"] != "qwen3_5_default_no_qwen3_thinking_kwarg"
        or comparison["tokenizer_sha256"] != TOKENIZER_SHA
    ):
        raise ValueError("Qwen3.5 binding mismatch")


def check_prediction(record, binding):
    item = dict(record)
    checksum = item.pop("checksum")
    if checksum != digest(item) or item["binding_sha256"] != digest(binding):
        raise ValueError("Qwen3.5 prediction checksum mismatch")
    p, n = item["input_tokens"], item["output_tokens"]
    if (
        type(p) is not int
        or type(n) is not int
        or not 0 < p <= 2048
        or not 0 < n <= 2048
        or item["stop"] not in ("eos", "length")
        or (item["stop"] == "length" and n != 2048)
    ):
        raise ValueError("Invalid Qwen3.5 generation length or stop")


def compare(a, b):
    verdict = {}
    for k in CHECKS:
        if a[k] == b[k]:
            verdict[k] = "both_pass" if a[k] else "both_fail"
        else:
            verdict[k] = "qwen3_base" if a[k] else "qwen35_base"
    return verdict, sorted(set(a["reasons"]) & set(b["reasons"]))


MODEL = ROOT / "models/qwen3.5-0.8b"
COMPARISON_PYTHON = ROOT / "comparison/.venv/bin/python"


def prefixes(validation, model, python):
    if _file_sha(model / "tokenizer.json") != TOKENIZER_SHA:
        raise ValueError("Tokenizer content mismatch")
    # Keep the scheduler environment separate from pinned Transformers 5.3.
    worker = """
import json,sys
from pathlib import Path
from recipe_distillation.t23_training import load_qwen35_text_tokenizer,mask_qwen35_answer
tokenizer,_=load_qwen35_text_tokenizer(Path(sys.argv[1]),Path(sys.argv[2]))
prompts=[]
for messages in json.load(sys.stdin):
    feature=mask_qwen35_answer(tokenizer,messages,4096)
    prompts.append(feature["input_ids"][:feature["prefix_tokens"]])
print(json.dumps(prompts))
"""
    result = subprocess.check_output(
        [str(python), "-c", worker, str(model), str(PROFILE)],
        input=json.dumps([row["messages"] for row in validation]).encode(),
        env=dict(os.environ, CUDA_VISIBLE_DEVICES="", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1"),
    )
    return json.loads(result)


def verify_prefixes(prompts, binding, predictions):
    if digest(prompts) != binding["prompts_sha256"]:
        raise ValueError("Qwen3.5 prompt digest mismatch")
    for prompt, row in zip(prompts, predictions, strict=True):
        if len(prompt) != row["input_tokens"]:
            raise ValueError("Qwen3.5 input token count mismatch")


def score(data, qwen3, qwen35, model=MODEL, comparison_python=COMPARISON_PYTHON):
    _, validation = dataset(data)
    manifest = _file_sha(data / "manifest.json")
    strict = json.loads((qwen3 / "binding.json").read_bytes())
    comparison = json.loads((qwen35 / "binding.json").read_bytes())
    bindings(manifest, strict, comparison)
    previous = json.loads((qwen3 / "report.json").read_bytes())
    receipts = [v["receipt"] for v in validation]
    if (
        len(receipts) != 16
        or previous["binding"] != strict
        or previous["count"] != 16
        or [r["receipt"] for r in previous["rows"]] != receipts
    ):
        raise ValueError("Historical report mismatch")
    files = {
        "qwen3_base": qwen3 / "base.jsonl",
        "qwen3_lora": qwen3 / "adapter.jsonl",
        "qwen35_base": qwen35 / "base.jsonl",
    }
    for side, sha in ARCHIVE.items():
        if _file_sha(qwen3 / f"{side}.jsonl") != sha:
            raise ValueError("Historical prediction checksum mismatch")
    predictions = {key: indexed(path) for key, path in files.items()}
    if any(list(p) != receipts for p in predictions.values()):
        raise ValueError("Unmatched validation receipts")
    verify_prefixes(
        prefixes(validation, model, comparison_python),
        comparison,
        predictions["qwen35_base"].values(),
    )
    rows = []
    for ref, old in zip(validation, previous["rows"], strict=True):
        key = ref["receipt"]
        new = predictions["qwen35_base"][key]
        check_prediction(new, comparison)
        results = {
            side: assess(p[key]["prediction"], ref["name"]) for side, p in predictions.items()
        }
        if old["base"] != results["qwen3_base"] or old["adapter"] != results["qwen3_lora"]:
            raise ValueError("Historical score mismatch")
        paired, shared = compare(results["qwen3_base"], results["qwen35_base"])
        rows.append(
            dict(
                receipt=key,
                **results,
                base_pair=paired,
                common_failure_reasons=shared,
                qwen35_stop=new["stop"],
            )
        )
    return dict(
        scope="engineering_only",
        manifest=manifest,
        count=len(rows),
        prediction_sha256={k: _file_sha(v) for k, v in files.items()},
        bindings=dict(qwen3=strict, qwen35=comparison),
        passed={side: {k: sum(r[side][k] for r in rows) for k in CHECKS} for side in files},
        base_pairs={k: dict(Counter(r["base_pair"][k] for r in rows)) for k in CHECKS},
        common_failure_reasons=dict(
            Counter(reason for r in rows for reason in r["common_failure_reasons"])
        ),
        qwen35_stops=dict(Counter(r["qwen35_stop"] for r in rows)),
        rows=rows,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("data", "qwen3", "qwen35", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--model", type=Path, default=MODEL)
    parser.add_argument("--comparison-python", type=Path, default=COMPARISON_PYTHON)
    args = parser.parse_args()
    result = score(args.data, args.qwen3, args.qwen35, args.model, args.comparison_python)
    with args.output.open("x", encoding="utf8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps(result["passed"]))
