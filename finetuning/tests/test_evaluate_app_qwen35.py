import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import evaluate_app_qwen35 as target  # noqa: E402


class TestAppGeneration(unittest.TestCase):
    def test_stop(self):
        tokenizer = SimpleNamespace(eos_token_id=9, decode=lambda ids, **kwargs: str(ids))
        self.assertEqual(
            target.prediction([1, 9, 0], tokenizer, 3),
            dict(prediction="[1, 9]", output_tokens=2, stop="eos"),
        )
        self.assertEqual(target.prediction([1, 2], tokenizer, 2)["stop"], "length")
        with self.assertRaises(ValueError):
            target.prediction([1], tokenizer, 2)

    def test_resume(self):
        samples = [dict(receipt=str(i), feature=dict(prefix_tokens=i + 1)) for i in range(16)]
        calls = []

        def generate(batch):
            calls.append(batch)
            if len(calls) == 2:
                raise RuntimeError("interrupted")
            return [dict(prediction="{}", output_tokens=2, stop="eos") for _ in batch]

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "output"
            with self.assertRaises(RuntimeError):
                target.evaluate(samples, {}, out, False, generate)
            with self.assertRaisesRegex(ValueError, "Binding"):
                target.evaluate(samples, dict(model="new"), out, True, generate)
            target.evaluate(samples, {}, out, True, generate)
            self.assertEqual(len(calls), 5)
            file = out / "base.jsonl"
            rows = list(map(json.loads, file.read_bytes().splitlines()))
            self.assertEqual([r["receipt"] for r in rows], [s["receipt"] for s in samples])
            rows[0]["prediction"] = "tampered"
            target.write_jsonl(file, rows)
            with self.assertRaisesRegex(ValueError, "Corrupted"):
                target.evaluate(samples, {}, out, True, generate)
            target.write_jsonl(file, rows[:3])
            with self.assertRaisesRegex(ValueError, "batch"):
                target.evaluate(samples, {}, out, True, generate)
