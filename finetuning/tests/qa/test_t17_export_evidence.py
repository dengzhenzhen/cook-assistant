"""Independent self-authored T17 evidence-chain probes; no model export occurs."""

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import transformers

from recipe_distillation import t17_export, t17_regression, t17_stage_run
from recipe_distillation.evaluation import BaselineConfig


def _fixture_from_test(filename: str, function: str):
    path = Path(__file__).resolve().parents[1] / filename
    spec = importlib.util.spec_from_file_location(f"qa_fixture_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load fixed T17 test fixture: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, function)


synthetic_paths = _fixture_from_test("test_t17_export.py", "synthetic_paths")
regression_fixture = _fixture_from_test("test_t17_regression.py", "fixture")


def test_export_preflight_rejects_one_arm_unrecomputed_t16_matrix(tmp_path, monkeypatch):
    paths = synthetic_paths(tmp_path, monkeypatch)
    matrix = json.loads(paths["final_matrix"].read_text())
    matrix["runs"] = {"finetuned": matrix["runs"]["finetuned"]}
    paths["final_matrix"].write_text(json.dumps(matrix))
    assessment = json.loads(paths["final_assessment"].read_text())
    assessment["final_report_sha256"] = t17_export._sha(t17_export._json(matrix))
    paths["final_assessment"].write_text(json.dumps(assessment))
    decision = json.loads(paths["selection"].read_text())
    decision["final_matrix_sha256"] = hashlib.sha256(paths["final_matrix"].read_bytes()).hexdigest()
    decision["final_assessment_sha256"] = hashlib.sha256(
        paths["final_assessment"].read_bytes()).hexdigest()
    paths["selection"].write_text(json.dumps(decision))
    assert set(matrix["runs"]) == {"finetuned"}
    with pytest.raises(ValueError, match="four-arm Gold snapshots"):
        t17_export.preflight(**paths)


def test_stage_approval_rejects_report_without_stage_manifests(tmp_path):
    report = {"status": "REVIEW_REQUIRED", "regression_version": "t17-regression-1.0",
              "stage_pair": "adapter_to_merged", "issues": [],
              "rules_provenance": t17_export.rules_provenance(),
              "gold_manifest_sha256": "gold-snapshot", "case_count": 300,
              "artifacts": {"adapter": "adapter-sha", "merged": "merged-sha"},
              "source_audits": {"adapter": {"complete": True},
                                "merged": {"complete": True}},
              "summaries": {"adapter": {"direct": {}, "layered": {}},
                            "merged": {"direct": {}, "layered": {}}}}
    report_path = tmp_path / "self-authored-report.json"
    report_path.write_text(json.dumps(report))
    approval = {"approval_version": "t17-stage-approval-1",
                "stage": "adapter_to_merged", "status": "approved_after_review",
                "report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
                "reviewer_id": "self-authored", "approved_at": "2026-11-29T00:00:00Z"}
    approval_path = tmp_path / "self-authored-approval.json"
    approval_path.write_text(json.dumps(approval))
    current = {"gold_manifest_sha256": "gold-snapshot",
               "adapter": {"files": {"adapter_model.safetensors": {
                   "sha256": "adapter-sha"}}}, "merged_weight_sha256": "merged-sha"}
    with pytest.raises(ValueError, match="stage quality approval|snapshot"):
        t17_export._approval(approval_path, report_path, "adapter_to_merged", current)


def test_f16_conversion_rejects_modified_merged_weights_before_command(tmp_path, monkeypatch):
    directory = tmp_path / "export"
    merged = directory / "merged_hf/model.safetensors"
    merged.parent.mkdir(parents=True)
    merged.write_bytes(b"approved merged weights")
    expected_sha = hashlib.sha256(merged.read_bytes()).hexdigest()
    converter_dir = tmp_path / "llama"
    converter_dir.mkdir()
    converter = converter_dir / "convert_hf_to_gguf.py"
    converter.write_text("# self-authored converter fixture")
    (directory / "manifest.json").write_text(json.dumps({
        "export_version": t17_export.EXPORT_VERSION,
        "status": "MERGED_PENDING_PREPOST_QUALITY",
        "merged_weight_sha256": expected_sha,
        "converter": {"script_sha256": hashlib.sha256(converter.read_bytes()).hexdigest()}}))
    merged.write_bytes(b"changed after quality approval")
    monkeypatch.setattr(t17_export, "_approval", lambda *_: {"self_authored": True})

    def must_not_convert(*_args, **_kwargs):
        pytest.fail("converter launched on a changed merged weight")

    with pytest.raises(ValueError, match="merged.*changed|hash"):
        t17_export.convert_f16(directory, python=Path("python"), llama_cpp=converter_dir,
                               quality_report=tmp_path / "report.json",
                               approval=tmp_path / "approval.json", command=must_not_convert)


def test_export_preflight_rejects_cross_route_adapter_selection(tmp_path, monkeypatch):
    paths = synthetic_paths(tmp_path, monkeypatch)
    decision = json.loads(paths["selection"].read_text())
    decision["route"] = "layered"  # the T15 pilot and adapter are registered as direct
    paths["selection"].write_text(json.dumps(decision))
    with pytest.raises(ValueError, match="T16 export selection|selected adapter"):
        t17_export.preflight(**paths)


def test_gguf_runner_rejects_server_prompt_different_from_rendered_input(tmp_path):
    config = BaselineConfig(model="Qwen/Qwen3-0.6B", model_revision="pinned",
                            endpoint="http://127.0.0.1:1/v1", seed=7)
    runner = t17_stage_run._GGUFStageRunner(config, tmp_path, tmp_path / "toy.gguf",
                                            tmp_path / "llama-server", tmp_path)
    runner.endpoint = "http://127.0.0.1:1"
    runner.tokenizer = SimpleNamespace(apply_chat_template=lambda _chat, *, tokenize,
                                      **_kwargs: [1, 2, 3] if tokenize else "intended prompt")

    class Response:
        def __init__(self, prompt):
            self.prompt = prompt

        def raise_for_status(self):
            pass

        def json(self):
            return {"content": '{"ok": true}', "prompt": self.prompt,
                    "tokens_evaluated": 3, "tokens_predicted": 4, "stop_type": "eos"}

    runner.client = SimpleNamespace(post=lambda *_args, **_kwargs: Response(
        "different source prompt"))
    chat = [{"role": "user", "content": "intended prompt"}]
    result = runner(chat, "direct", "toy")
    assert result.get("error") == "inference_failed"
    runner.client = SimpleNamespace(post=lambda *_args, **_kwargs: Response(
        "intended prompt"))
    matched = runner(chat, "direct", "toy")
    assert matched["content"] == '{"ok": true}'
    assert matched["execution"]["prompt_sha256"] == matched["execution"][
        "server_prompt_sha256"]


@pytest.mark.parametrize("change", ("simulated", "wrong_route"))
def test_stage_comparison_rejects_toy_or_cross_route_execution(tmp_path, monkeypatch, change):
    export_dir, directories = regression_fixture(tmp_path, monkeypatch)
    path = directories["merged"] / "manifest.json"
    manifest = json.loads(path.read_text())
    if change == "simulated":
        manifest["t17_execution"]["evidence_scope"] = "SIMULATED"
    else:
        manifest["t17_execution"]["route"] = "layered"
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="pinned runtime/Gold evidence"):
        t17_regression.compare_stages(
            stage_pair="adapter_to_merged", left_dir=directories["adapter"],
            right_dir=directories["merged"], left_reviews=None, right_reviews=None,
            gold_dir=tmp_path / "gold", export_dir=export_dir)


def test_review_template_cli_refuses_simulated_stage_without_output(tmp_path):
    stage_dir = tmp_path / "stage"
    stage_dir.mkdir()
    (stage_dir / "manifest.json").write_text(json.dumps({
        "t17_execution": {"evidence_scope": "SIMULATED"}}))
    output = tmp_path / "review.jsonl"
    script = Path(__file__).resolve().parents[2] / "scripts/export_quantized.py"
    result = subprocess.run([sys.executable, str(script), "review-template",
                             "--stage-dir", str(stage_dir), "--output", str(output)],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 2
    assert "actual local stage run" in result.stderr
    assert not output.exists()


def test_gguf_audit_replays_rendered_prompt_after_row_rehash(tmp_path, monkeypatch):
    export_dir, directories = regression_fixture(tmp_path, monkeypatch)
    model_dir = tmp_path / "tokenizer"
    model_dir.mkdir()
    tokenizer_file = model_dir / "tokenizer_config.json"
    tokenizer_file.write_text("self-authored tokenizer")
    gguf = export_dir / "f16.gguf"
    gguf.write_bytes(b"self-authored GGUF")
    export_manifest_path = export_dir / "manifest.json"
    export_manifest = json.loads(export_manifest_path.read_text())
    export_manifest["f16"] = {"sha256": hashlib.sha256(gguf.read_bytes()).hexdigest()}
    export_manifest["model"] = {"files": {tokenizer_file.name: {
        "sha256": hashlib.sha256(tokenizer_file.read_bytes()).hexdigest()}}}
    export_manifest_path.write_text(json.dumps(export_manifest))

    class Tokenizer:
        def apply_chat_template(self, _chat, *, tokenize, **_kwargs):
            return [11, 22] if tokenize else "actual non-thinking prompt"

    monkeypatch.setattr(transformers.AutoTokenizer, "from_pretrained",
                        lambda *_args, **_kwargs: Tokenizer())
    f16_dir = tmp_path / "f16-stage"
    f16_dir.mkdir()
    row = json.loads((directories["merged"] / "direct.jsonl").read_text())
    correct_sha = hashlib.sha256(b"actual non-thinking prompt").hexdigest()
    row["execution"].update({"prompt_sha256": correct_sha,
                             "server_prompt_sha256": correct_sha,
                             "prompt_token_count_local": 2})
    row_path = f16_dir / "direct.jsonl"
    data = (json.dumps(row, ensure_ascii=False) + "\n").encode()
    row_path.write_bytes(data)
    manifest = json.loads((directories["merged"] / "manifest.json").read_text())
    manifest["t17_execution"].update({"stage": "f16", "backend": "llama_server_local",
        "artifact_sha256": hashlib.sha256(gguf.read_bytes()).hexdigest(),
        "model_dir": str(model_dir)})
    manifest["files"]["direct.jsonl"] = {"count": 1,
                                           "sha256": hashlib.sha256(data).hexdigest()}
    manifest_path = f16_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest))
    comparison = dict(stage_pair="merged_to_f16", left_dir=directories["merged"],
                      right_dir=f16_dir, left_reviews=None, right_reviews=None,
                      gold_dir=tmp_path / "gold", export_dir=export_dir)
    assert t17_regression.compare_stages(**comparison)["status"] == "BLOCKED"
    row["execution"]["prompt_sha256"] = "0" * 64
    changed = (json.dumps(row, ensure_ascii=False) + "\n").encode()
    row_path.write_bytes(changed)
    manifest["files"]["direct.jsonl"]["sha256"] = hashlib.sha256(changed).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="persisted GGUF prompt differs"):
        t17_regression.compare_stages(**comparison)
