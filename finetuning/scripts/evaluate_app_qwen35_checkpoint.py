"""Read-only Qwen3.5 partial or completed checkpoint validation. Never resumes a training job."""

import argparse
import json
import math
import os
from collections import Counter
from pathlib import Path

from evaluate_app_qwen35 import digest, evaluate, prediction
from run_app_sft import (
    CONFIG,
    EXPANDED_STEPS,
    comparison_manifest,
    EXPANDED_PACK as EXPANDED_PACK,
    Q35_MODEL,
    Q35_PROFILE,
    Q35_TOKENIZER,
    ROOT,
    PilotConfig,
    _file_sha,
    check_resume,
    dataset,
    padded_prompts,
    verify_runtime_policy,
)
from score_app_qwen35 import ARCHIVE
from score_app_smoke import CHECKS, assess, indexed

from recipe_distillation.t23_training import (
    LORA_TARGET_MODULES,
    load_qwen35_text_model,
    load_qwen35_text_tokenizer,
    mask_qwen35_answer,
    verify_qwen35_text_files,
)

EXPANDED_BINDING = "379cb1121ce27110ee98bf6d67ffac44a0db122639be294d5c21d86c26cec91a"
EXPANDED_ADAPTER = "1b8e2c64739dd915bb0773e9039383e58fdac74dc93ba41e6a6df123e0a33acf"
ORIGINAL_BINDING = "e7905ba0e0c610e99f8226d0ce96fb18cfc1a6f7a4ea9dbf559f1d4bb4a0d83a"


def verify(state, metrics, ledger, binding, config):
    expanded = binding["manifest"] in EXPANDED_STEPS
    steps = EXPANDED_STEPS.get(binding["manifest"], 250)
    if expanded != binding.get("expanded_pack", False):
        raise ValueError("Expanded pack binding mismatch")
    check_resume(state, binding, steps)
    step = state["step"]
    policy = ledger.get("runtime_policy")
    verify_runtime_policy(policy, config, ledger["elapsed"], steps)
    if state.get("runtime_policy") != policy or metrics.get("runtime_policy") != policy:
        raise ValueError("Checkpoint runtime policy mismatch")
    if (
        type(step) is not int
        or step > steps
        or metrics["step"] != step
        or metrics["steps"] != steps
        or metrics["scope"] != "app_engineering_sft"
        or metrics["production_eligible"] is not False
        or metrics["binding"] != binding
        or metrics["config"] != config.model_dump(mode="json")
        or (step < steps and metrics["status"] not in ("paused_budget", "paused_at_checkpoint"))
        or (
            step == steps
            and (
                metrics["status"] != "completed"
                or metrics.get("generated") != 4
                or not math.isfinite(metrics.get("validation_loss_after", math.nan))
            )
        )
        or metrics["train_count"] != steps * 8
        or metrics["validation_count"] != 16
        or metrics["gradient_checkpointing"] is not True
        or metrics["history"] != state["history"]
        or metrics["validation_loss_before"] != state["before"]
        or not math.isfinite(state["before"])
    ):
        raise ValueError("Incomplete or inconsistent checkpoint metrics")
    for i, row in enumerate(state["history"], 1):
        if (
            row["step"] != i
            or row["gradient_checkpointing"] is not True
            or row["tokens"] <= 0
            or not all(
                math.isfinite(row[k]) and row[k] >= 0
                for k in ("loss", "gradient_norm", "seconds", "tokens_per_second")
            )
        ):
            raise ValueError("Invalid training history")
    if (
        ledger["binding"]
        != dict(
            manifest=binding["manifest"],
            config=binding["config"],
            profile=binding["student"]["profile_sha256"],
        )
        or ledger["exhausted"] is not (metrics["status"] == "paused_budget")
        or not 0 < ledger["elapsed"] < math.inf
        or not 0 < ledger["peak_bytes"] <= config.max_gpu_memory_bytes
        or any(
            not 0 < elapsed <= ledger["elapsed"]
            for elapsed in (state["elapsed"], metrics["cumulative_seconds"])
        )
        or any(
            not 0 < peak <= ledger["peak_bytes"]
            for peak in (state["peak_bytes"], metrics["cumulative_peak_bytes"])
        )
    ):
        raise ValueError("Budget mismatch or limit exceeded")


def check_tensors(expected, saved, *, loaded=False):
    import torch

    if not saved or expected.keys() != saved.keys():
        raise ValueError("Adapter key mismatch")
    for key, ref in expected.items():
        tensor = saved[key]
        if (
            not isinstance(tensor, torch.Tensor)
            or tensor.shape != ref.shape
            or tensor.dtype != ref.dtype
            or not torch.isfinite(tensor).all()
            or (loaded and not torch.equal(ref, tensor))
        ):
            raise ValueError("Invalid or mismatched adapter tensor")


def verify_export(train, saved):
    from safetensors.torch import load_file

    adapter = train / "adapter"
    config = json.loads((adapter / "adapter_config.json").read_bytes())
    if (
        config["peft_type"] != "LORA"
        or config["task_type"] != "CAUSAL_LM"
        or config["r"] != 16
        or config["lora_alpha"] != 32
        or config["lora_dropout"] != 0.05
        or config.get("use_rslora")
        or config.get("use_dora")
        or config.get("rank_pattern")
        or config.get("alpha_pattern")
        or set(config["target_modules"]) != set(LORA_TARGET_MODULES)
    ):
        raise ValueError("Exported LoRA configuration mismatch")
    check_tensors(
        saved, load_file(adapter / "adapter_model.safetensors", device="cpu"), loaded=True
    )


def archived_lora(directory, validation, expanded=False):
    path = directory / "adapter.jsonl"
    if (
        _file_sha(directory / "binding.json")
        != (EXPANDED_BINDING if expanded else ORIGINAL_BINDING)
        or _file_sha(path) != (EXPANDED_ADAPTER if expanded else ARCHIVE["adapter"])
    ):
        raise ValueError("Historical Qwen3 adapter evaluation mismatch")
    predictions = indexed(path)
    if list(predictions) != [r["receipt"] for r in validation]:
        raise ValueError("Different validation receipt order")
    return {
        r["receipt"]: assess(predictions[r["receipt"]]["prediction"], r["name"]) for r in validation
    }


def paired(rows, reference, expanded=False):
    if list(reference) != [r["receipt"] for r in rows]:
        raise ValueError("Different validation receipt order")
    for row in rows:
        old = reference[row["receipt"]]
        new = row["checks"]
        row["qwen3_lora"] = old
        row["paired"] = {
            k: ("both_pass" if old[k] else "both_fail")
            if old[k] == new[k]
            else ("qwen3_lora" if old[k] else "qwen35_lora")
            for k in CHECKS
        }
    return dict(
        qwen3_prediction_sha256=EXPANDED_ADAPTER if expanded else ARCHIVE["adapter"],
        qwen3_passed={k: sum(r[k] for r in reference.values()) for k in CHECKS},
        pairs={k: dict(Counter(r["paired"][k] for r in rows)) for k in CHECKS},
    )


def adapt(model, saved, count):
    from peft import (
        LoraConfig,
        get_peft_model,
        get_peft_model_state_dict,
        set_peft_model_state_dict,
    )

    lora = LoraConfig(
        task_type="CAUSAL_LM",
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        target_modules=list(LORA_TARGET_MODULES),
    )
    adapted = get_peft_model(model, lora).eval()
    if sum(p.numel() for p in adapted.parameters() if p.requires_grad) != count:
        raise ValueError("Trainable parameter mismatch")

    def weights():
        return get_peft_model_state_dict(adapted, save_embedding_layers=False)

    check_tensors(weights(), saved)
    set_peft_model_state_dict(adapted, saved)
    check_tensors(weights(), saved, loaded=True)
    return adapted


def merge(model, saved, count):
    return adapt(model, saved, count).merge_and_unload(safe_merge=True).eval()


def verified_checkpoint(args):
    import torch

    train = args.training.resolve(strict=True)
    if args.output is not None and (
        args.output.resolve().is_relative_to(train) or args.output.is_symlink()
    ):
        raise ValueError("Output must be outside the training directory")
    if args.output and args.output.exists() and any(p.is_symlink() for p in args.output.iterdir()):
        raise ValueError("Evaluation directory cannot contain symlinks")
    expanded = getattr(args, "expanded_pack", False)
    manifest = comparison_manifest(args.data, expanded)
    steps = EXPANDED_STEPS.get(manifest, 250)
    training_rows, validation = dataset(args.data, expanded)
    if (
        _file_sha(args.data / "manifest.json") != manifest
        or len(training_rows) != steps * 8
        or len(validation) != 16
        or _file_sha(args.model / "tokenizer.json") != Q35_TOKENIZER
        or _file_sha(CONFIG) != "363536135135827b5d9c113ee6d96dc5909c418ce663bab840b800a0ffd229fb"
    ):
        raise ValueError("Expected fixed App pack and tokenizer")
    files = ["checkpoint.pt", "metrics.json", "budget.json"]
    metrics = json.loads((train / "metrics.json").read_bytes())
    completed = metrics["status"] == "completed"
    if completed:
        files.extend(["adapter/adapter_config.json", "adapter/adapter_model.safetensors"])
    hashes = {name: _file_sha(train / name) for name in files}
    pin = verify_qwen35_text_files(args.model, Q35_PROFILE)
    tokenizer, info = load_qwen35_text_tokenizer(args.model, Q35_PROFILE)
    training_binding = dict(
        manifest=manifest,
        config=_file_sha(CONFIG),
        student=pin,
        tokenizer_sha256=Q35_TOKENIZER,
        dtype="float16",
        checkpointing=True,
    )
    if expanded:
        training_binding.update(expanded_pack=True, steps=steps)
    ledger = json.loads((train / "budget.json").read_bytes())
    state = torch.load(train / "checkpoint.pt", map_location="cpu", weights_only=True)
    verify(
        state,
        metrics,
        ledger,
        training_binding,
        PilotConfig.model_validate_json(CONFIG.read_bytes()),
    )
    if completed:
        verify_export(train, state["adapter"])
    if metrics["tokenizer"] != info or hashes != {name: _file_sha(train / name) for name in files}:
        raise ValueError("Tokenizer mismatch or files changed during verification")
    return state, metrics, training_binding, hashes, tokenizer, validation


def run(args):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    if args.verify_only:
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
    import torch

    state, metrics, training_binding, hashes, tokenizer, validation = verified_checkpoint(args)
    completed = metrics["status"] == "completed"
    expanded = getattr(args, "expanded_pack", False)
    steps = metrics["steps"]
    info = metrics["tokenizer"]
    pin = training_binding["student"]
    if completed:
        reference = archived_lora(args.qwen3, validation, expanded)
    samples = [
        dict(receipt=r["receipt"], feature=mask_qwen35_answer(tokenizer, r["messages"], 4096))
        for r in validation
    ]
    binding = dict(
        scope="engineering_only",
        **({"completed_step": steps} if completed else {"partial_step": state["step"]}),
        selection_eligible=False,
        training=training_binding,
        artifacts=hashes,
        tokenizer=info,
        batch_size=4,
        context=4096,
        max_new_tokens=2048,
        do_sample=False,
        num_beams=1,
        dtype="float16",
        prompts_sha256=digest(
            [s["feature"]["input_ids"][: s["feature"]["prefix_tokens"]] for s in samples]
        ),
    )
    model = merge(
        load_qwen35_text_model(args.model, pin, torch),
        state["adapter"],
        metrics["trainable_parameters"],
    )
    print(
        json.dumps(
            dict(
                **({"completed_step": steps} if completed else {"partial_step": state["step"]}),
                verified_tensors=len(state["adapter"]),
                scope="engineering_only",
            )
        ),
        flush=True,
    )
    del state
    if args.verify_only:
        return
    model = model.cuda().eval()

    @torch.inference_mode()
    def generate(features):
        ids, masks, limit = padded_prompts(features, 4096, tokenizer.pad_token_id)
        output = model.generate(
            input_ids=torch.tensor(ids, device="cuda"),
            attention_mask=torch.tensor(masks, device="cuda"),
            do_sample=False,
            num_beams=1,
            max_new_tokens=limit,
            eos_token_id=tokenizer.eos_token_id,
            pad_token_id=tokenizer.pad_token_id,
            use_cache=True,
        )
        return [
            prediction(tokens, tokenizer, limit) for tokens in output[:, len(ids[0]) :].tolist()
        ]

    evaluate(samples, binding, args.output, args.resume, generate)
    file = args.output / "base.jsonl"
    predictions = indexed(file)
    rows = [
        dict(
            receipt=r["receipt"], checks=assess(predictions[r["receipt"]]["prediction"], r["name"])
        )
        for r in validation
    ]
    result = dict(
        binding=binding,
        count=len(rows),
        prediction_sha256=_file_sha(file),
        rows=rows,
        passed={k: sum(r["checks"][k] for r in rows) for k in CHECKS},
    )
    if completed:
        result["lora_comparison"] = paired(rows, reference, expanded)
    with (args.output / "report.json").open("x", encoding="utf8") as out:
        json.dump(result, out, indent=2)
    print(json.dumps(result["passed"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--training", type=Path, required=True)
    parser.add_argument("--model", type=Path, default=Q35_MODEL)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--qwen3", type=Path)
    parser.add_argument("--expanded-pack", action="store_true", help="Use pinned 3136 or 5496 rows with the archived 3136-row Qwen3 baseline")
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--resume", action="store_true", help="Resume evaluation only")
    args = parser.parse_args()
    if args.qwen3 is None:
        args.qwen3 = ROOT / "artifacts" / ("app-expanded-v1-eval" if args.expanded_pack else "app-2k-eval-v1")
    if not args.verify_only and not args.output:
        parser.error("Provide --output for evaluation")
    run(args)
