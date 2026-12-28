# 0.8B App 工程评测

本地工程对照，仅验证第 392 步 LoRA 的文本输出。没有正式人审 Gold、发布候选或目标 CPU 容量签收。原 16 条已参与开发，新增 32 条为本轮生成前编写的中文合成样例。每行按竖线分隔菜名、正文及若干「原文片段:食材正则:动作正则」，波浪线代表正则或。仅使用受信任规则。第 25 条姜汁紫甘蓝炒饭与训练中紫甘蓝炒饭的操作相似，独立组排除这条，另保留完整 32 条结果。不得将样本或其模型答案回流训练。

从仓库根目录运行，需已有训练文件、本地固定权重及 llama.cpp 工具链。新建目录执行，避免覆盖原始预测。HF 过程使用比较环境，CPU 测量使用后端环境。生成每次最多 2048 token，按模板校验 token 序列。CPU 请求无模式约束，不自动修复输出，不重试。SSE 记录首个非空片段，进程启动至健康检查单独统计，VmHWM 为服务进程峰值，包括映射驻留页。

```bash
set -eu
export PYTHONPATH=backend:finetuning/src OMP_NUM_THREADS=2
P=finetuning/comparison/.venv/bin/python
D=finetuning/data/app-independent-v1
G=finetuning/artifacts/app-q35-gguf-v1
H=finetuning/artifacts/app-q35-hf48-v1
.venv/bin/python finetuning/scripts/build_app_independent.py --pack finetuning/data/app-expanded-v1/pack-v1 --cases finetuning/evaluation/app-independent-v1/cases.txt --output "$D"
$P finetuning/scripts/export_app_qwen35.py --output "$G"
$P finetuning/scripts/compare_app_qwen35_merge.py --export "$G" --validation "$D/all.jsonl" --output "$H"
for stage in adapter merged; do
  .venv/bin/python finetuning/scripts/score_app_action_coverage.py --reference "$D/all-actions.json" --validation "$D/all.jsonl" --predictions "$H/$stage.jsonl" --output "$H/$stage-coverage.json"
done
```

核对合并结果后，在同一终端执行下列转换。不导出视觉投影或 MTP。三种量化均直接来自同一个 F16，不使用校准数据。

```bash
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 CUDA_VISIBLE_DEVICES='' OMP_NUM_THREADS=6 PYTHONPATH=backend:finetuning/src COOK_DEEPSEEK_API_KEY=''
L=finetuning/cache/tools/llama-cpp-ad9d9e8f50e6ff9a6bfbbdd3aef6d74a8428cf4e
B=$L/build-t17/bin
G=finetuning/artifacts/app-q35-gguf-v1
H=finetuning/artifacts/app-q35-hf48-v1
test "$(git -C "$L" rev-parse HEAD)" = ad9d9e8f50e6ff9a6bfbbdd3aef6d74a8428cf4e
test ! -e "$G/f16.gguf"
finetuning/comparison/.venv/bin/python "$L/convert_hf_to_gguf.py" "$G/merged-hf" --no-mtp --outtype f16 --outfile "$G/f16.pending.gguf" >"$G/convert.log" 2>&1
mv "$G/f16.pending.gguf" "$G/f16.gguf"
for q in q8_0 q5_k_m q4_k_m; do
 test ! -e "$G/$q.gguf"
 "$B/llama-quantize" "$G/f16.gguf" "$G/$q.pending.gguf" "${q^^}" 6 >"$G/$q.log" 2>&1
 mv "$G/$q.pending.gguf" "$G/$q.gguf"
done
sha256sum "$G"/*.gguf "$B/llama-server" "$B/llama-quantize" "$L/convert_hf_to_gguf.py" >"$G/gguf-sha256.txt"
ls -lh "$G"/*.gguf
```

以下 CPU 过程可单独恢复。保留每个目录的 progress.json，断点时自动复核哈希和已完成预测。最终报告输出路径需未存在。

```bash
set -eu
export PYTHONPATH=backend:finetuning/src COOK_DEEPSEEK_API_KEY='' CUDA_VISIBLE_DEVICES=''
G=finetuning/artifacts/app-q35-gguf-v1
H=finetuning/artifacts/app-q35-hf48-v1
B=finetuning/cache/tools/llama-cpp-ad9d9e8f50e6ff9a6bfbbdd3aef6d74a8428cf4e/build-t17/bin
sha256sum --check "$G/gguf-sha256.txt"
for q in f16 q8_0 q5_k_m q4_k_m; do
 echo "$q" "$(date -Iseconds)"
 opt=()
 if [ -f "$G/$q/progress.json" ]; then opt=(--resume); fi
 .venv/bin/python -u finetuning/scripts/benchmark_app_gguf.py --server "$B/llama-server" --prompts "$H/prompts.jsonl" --model "$G/$q.gguf" --output "$G/$q" --threads 2 --parallel 1 "${opt[@]}"
 if [ ! -f "$G/$q/coverage.json" ];then
 .venv/bin/python finetuning/scripts/score_app_action_coverage.py --reference finetuning/data/app-independent-v1/all-actions.json --validation finetuning/data/app-independent-v1/all.jsonl --predictions "$G/$q/predictions.jsonl" --output "$G/$q/coverage.json"
 fi
done
.venv/bin/python finetuning/scripts/report_app_gguf.py --data finetuning/data/app-independent-v1 --hf "$H" --cpu "$G" --output /tmp/paired-q35-48.json
```

动作主指标将无效输出全部计为缺失。task_text 仅检查可解码的任务文本，可能因同义词或省略主语而低估，也可能因食材和动作只在同一任务中出现而高估。完整菜要求规则全命中，不保证动作先后关系、食材排除或用量正确。排程使用 T09 检查和默认厨房。CPU 延迟统计包括解析失败的输出，长度变化会影响端到端速度。

### Q4 并发探针与配对重采样

在前述 CPU 回放完成后，单独测新增 32 条的 64-token 生成。一次运行一档并发，不纳入质量分母。复现时确保目标目录未使用。

```bash
tail -32 "$H/prompts.jsonl" > "$G/concurrency-prompts.jsonl"
for p in 1 2 4; do
  .venv/bin/python finetuning/scripts/benchmark_app_gguf.py --model "$G/q4_k_m.gguf" --server "$B/llama-server" --prompts "$G/concurrency-prompts.jsonl" --output "$G/q4-parallel-$p" --threads 2 --parallel "$p" --limit-tokens 64
done
.venv/bin/python finetuning/scripts/summarize_app_cpu.py --report /tmp/paired-q35-48.json --cpu "$G" --server "$B/llama-server" --output /tmp/q35-sensitivity.json
```

每组用同一随机种子按菜谱有放回配对抽样 10000 次，计算动作覆盖差的 2.5% 和 97.5% 分位点。此区间仅反映现有样本的敏感性，不涵盖标注误差、部署差异或用户分布偏差。
