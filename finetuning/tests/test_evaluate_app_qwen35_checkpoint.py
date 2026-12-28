import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import evaluate_app_qwen35_checkpoint as audit  # noqa: E402


class TestPartial(unittest.TestCase):
    def test_binding_history_and_budget(self):
        config = audit.PilotConfig.model_validate_json(audit.CONFIG.read_bytes())
        binding = dict(manifest="a", config="b", student=dict(profile_sha256="c"))
        ledger = dict(
            binding=dict(manifest="a", config="b", profile="c"),
            elapsed=200,
            peak_bytes=100,
            exhausted=False,
        )
        history = [
            dict(
                step=i,
                gradient_checkpointing=True,
                tokens=12,
                loss=1,
                gradient_norm=1,
                seconds=1,
                tokens_per_second=12,
            )
            for i in range(1, 11)
        ]
        state = dict(
            step=10, binding=binding, history=history, before=1, elapsed=198, peak_bytes=100
        )
        metrics = dict(
            binding=binding,
            scope="app_engineering_sft",
            production_eligible=False,
            steps=250,
            step=10,
            history=copy.deepcopy(history),
            config=config.model_dump(mode="json"),
            gradient_checkpointing=True,
            status="paused_at_checkpoint",
            train_count=2000,
            validation_count=16,
            validation_loss_before=1,
            cumulative_seconds=199,
            cumulative_peak_bytes=100,
        )
        audit.verify(state, metrics, ledger, binding, config)
        for change in (
            dict(elapsed=197),
            dict(peak_bytes=99),
            dict(exhausted=True),
            dict(binding={}),
        ):
            with self.assertRaises(ValueError):
                audit.verify(state, metrics, dict(ledger, **change), binding, config)
        for change in (dict(step=9), dict(history=[]), dict(status="training"), dict(binding={})):
            with self.assertRaises(ValueError):
                audit.verify(state, dict(metrics, **change), ledger, binding, config)

        history.extend(dict(history[0], step=i) for i in range(11, 251))
        state.update(step=250)
        metrics.update(
            step=250,
            status="completed",
            generated=4,
            validation_loss_after=0.5,
            history=copy.deepcopy(history),
        )
        audit.verify(state, metrics, ledger, binding, config)
        for change in (
            dict(status="paused_at_checkpoint"),
            dict(generated=3),
            dict(validation_loss_after=float("nan")),
        ):
            with self.assertRaises(ValueError):
                audit.verify(state, dict(metrics, **change), ledger, binding, config)

    def test_final_export(self):
        import torch
        from safetensors.torch import save_file

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "adapter"
            directory.mkdir()
            config = dict(
                peft_type="LORA",
                task_type="CAUSAL_LM",
                r=16,
                lora_alpha=32,
                lora_dropout=0.05,
                target_modules=list(audit.LORA_TARGET_MODULES),
            )
            path = directory / "adapter_config.json"
            path.write_text(json.dumps(config))
            weights = {"layer": torch.ones(2)}
            save_file(weights, directory / "adapter_model.safetensors")
            audit.verify_export(Path(tmp), weights)
            with self.assertRaises(ValueError):
                audit.verify_export(Path(tmp), {"layer": torch.zeros(2)})
            path.write_text(json.dumps(dict(config, r=8)))
            with self.assertRaises(ValueError):
                audit.verify_export(Path(tmp), weights)

    def test_pairing(self):
        a = dict.fromkeys(audit.CHECKS, True)
        b = dict(a, parse_result=False)
        rows = [dict(receipt="a", checks=a), dict(receipt="b", checks=b)]
        result = audit.paired(rows, {"a": b, "b": a})
        self.assertEqual(result["pairs"]["parse_result"], {"qwen3_lora": 1, "qwen35_lora": 1})
        self.assertEqual(result["pairs"]["json"], {"both_pass": 2})
        with self.assertRaises(ValueError):
            audit.paired(rows, {"b": a, "a": b})

    def test_tensor_validation(self):
        import torch

        ref = {"a": torch.ones(2)}
        audit.check_tensors(ref, ref, loaded=True)
        for invalid in (
            {},
            {"b": torch.ones(2)},
            {"a": torch.ones(3)},
            {"a": torch.ones(2).half()},
            {"a": torch.tensor([float("nan"), 1])},
            {"a": torch.zeros(2)},
        ):
            with self.assertRaises(ValueError):
                audit.check_tensors(ref, invalid, loaded=True)

    def test_expanded_checkpoint_pins_steps_and_budget(self):
        config = audit.PilotConfig.model_validate_json(audit.CONFIG.read_bytes())
        binding = dict(manifest=audit.EXPANDED_PACK, config="b", student=dict(profile_sha256="c"),
                       expanded_pack=True, steps=392)
        policy = dict(mode="app_qwen35_steps", steps=392, original_seconds=config.max_runtime_seconds,
                      limit_seconds=None, changed_at_elapsed=0, changed_at_utc="2026-12-23T00:00:00+00:00")
        ledger = dict(binding=dict(manifest=audit.EXPANDED_PACK, config="b", profile="c"),
                      elapsed=7000, peak_bytes=100, exhausted=False, runtime_policy=policy)
        for count in (10, 392):
            history = [dict(step=i, gradient_checkpointing=True, tokens=1, loss=1, gradient_norm=1,
                            seconds=1, tokens_per_second=1) for i in range(1, count + 1)]
            state = dict(step=count, binding=binding, history=history, before=1, elapsed=6999,
                         peak_bytes=100, runtime_policy=policy)
            metrics = dict(binding=binding, scope="app_engineering_sft", production_eligible=False,
                           steps=392, step=count, history=history, config=config.model_dump(mode="json"),
                           gradient_checkpointing=True, train_count=3136, validation_count=16,
                           validation_loss_before=1, cumulative_seconds=6999, cumulative_peak_bytes=100,
                           runtime_policy=policy, status="paused_at_checkpoint")
            if count == 392:
                metrics.update(status="completed", generated=4, validation_loss_after=0.7)
            audit.verify(state, metrics, ledger, binding, config)
            for bad in (dict(metrics, steps=250), dict(metrics, train_count=2000),
                        dict(metrics, validation_count=15), dict(metrics, runtime_policy=None)):
                with self.assertRaises(ValueError):
                    audit.verify(state, bad, ledger, binding, config)
            with self.assertRaises(ValueError):
                audit.verify(state, metrics, dict(ledger, runtime_policy=dict(policy, steps=250)), binding, config)

    def test_expanded_pairing_uses_matching_archive(self):
        checks = dict.fromkeys(audit.CHECKS, True)
        rows = [dict(receipt=str(i), checks=checks) for i in range(16)]
        result = audit.paired(rows, {r["receipt"]: checks for r in rows}, True)
        self.assertEqual(result["qwen3_prediction_sha256"], audit.EXPANDED_ADAPTER)
        self.assertEqual(result["pairs"]["json"], {"both_pass": 16})
