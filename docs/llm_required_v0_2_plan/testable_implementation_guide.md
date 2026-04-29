# CommitSentinel v0.2 可测试实现指南

> 目标：把“LLM-required + evidence-driven + escalation/deep-dive”的设计落到可回归、可度量、可分阶段提交的实现上。

## 1. 什么叫“可测试实现”

这里的“可测试实现”不是只写几个单元测试，而是让每个 v0.2 能力都有明确的输入、稳定的中间产物和可断言的输出：

1. **输入可构造**：用小型 patch fixture、fake LLM、mock 工具输出构造场景，而不是依赖真实仓库状态或外部服务。
2. **中间产物可观察**：`EvidenceBundle`、`EscalationDecision`、`DeepDiveFindings` 都是 Pydantic 模型，可序列化、可比较、可放进 graph state。
3. **输出可断言**：最终 `VerdictReport` 暴露 provenance、stage2 metadata 和 deep-dive summary，测试可以直接断言 JSON/Markdown/Rich 输出。
4. **失败可定位**：每个阶段有窄测试文件，失败时能定位到 schema、collector、prompt、gate、deep-dive 或 report formatter。
5. **外部依赖可替换**：Ruff/Bandit/Semgrep/Pylint、LLM 调用在单元测试中通过 monkeypatch/fake client 替代。

## 2. v0.2 测试金字塔

### 2.1 Schema 层

覆盖对象：

- `Issue`
- `EvidenceBundle`
- `EscalationDecision`
- `DeepDiveFindings`
- `VerdictReport`

测试目标：

- 旧 payload 仍兼容。
- 新字段有稳定默认值。
- list 字段支持 `None` / `str` / `list[str]` 归一化。
- state serialize/deserialize 不丢字段。

推荐测试：

```bash
.venv/bin/python -m pytest tests/test_verdict.py tests/test_evidence.py -q
```

### 2.2 Tool Evidence 层

覆盖对象：

- `collect_pylint_evidence`
- `collect_ruff_evidence`
- `collect_semgrep_evidence`
- `collect_bandit_evidence`
- `collect_secret_evidence`
- `collect_api_compat_evidence`
- `collect_test_evidence`
- `build_evidence_bundle`

测试目标：

- 工具 findings 转换成 `ToolEvidence`，不直接生成 final `Issue`。
- 工具缺失、超时、非 JSON、非零返回码都降级为 warning 或仍解析 findings。
- collector failure 不阻断整体 review。
- changed files 范围可控，不默认扫描大型全仓库。

推荐测试：

```bash
.venv/bin/python -m pytest tests/test_tools.py tests/test_evidence.py -q
```

### 2.3 Prompt Contract 层

覆盖对象：

- 5 个 Stage 1 specialist prompt builder
- `build_deep_dive_prompt`

测试目标：

- prompt 包含完整 role/scope/evidence/severity/dedup/uncertainty contract。
- prompt 包含完整 `Issue` schema hint。
- deep-dive prompt 明确 bounded scope 和 “do not scan whole repo”。
- evidence 压缩和 text truncation 稳定。
- 默认 `max_tokens=4096`。

推荐测试：

```bash
.venv/bin/python -m pytest tests/test_prompts.py tests/test_config.py -q
```

### 2.4 Fixture Evidence Eval 层

覆盖目录：

```text
tests/fixtures/v0_2/
```

当前 fixture 类型：

1. SQL injection
2. invented API
3. signature break
4. validation weakened
5. exception swallowed
6. missing regression test
7. multi-file callsite impact

测试目标：

- 每个 fixture 至少产生一个稳定 evidence signal 或 baseline assertion。
- 目前尚未自动生成的 `behavior_changes` / `callsite_impacts` 用 baseline 测试记录空状态，避免后续实现时无意破坏预期。
- 不依赖真实 LLM 或真实第三方工具安装。

推荐测试：

```bash
.venv/bin/python -m pytest tests/test_v0_2_evidence.py -q
```

### 2.5 Escalation Gate 层

覆盖对象：

- `determine_escalation`
- `escalation_gate_node`
- graph conditional route
- report stage2 metadata

测试目标：

- style-only low/info finding 不触发。
- high/critical 且低置信度触发。
- 3+ 生产 Python 文件触发。
- public API / signature / exception / return / validation behavior change 触发。
- callsite impact 触发。
- `should_escalate=False` 不运行 deep-dive。
- `should_escalate=True` 运行 deep-dive。

推荐测试：

```bash
.venv/bin/python -m pytest tests/test_v0_2_escalation.py tests/test_engine.py -q
```

### 2.6 Deep-Dive 层

覆盖对象：

- `DeepDiveFindings`
- `run_deep_dive`
- `build_deep_dive_prompt`
- graph deep-dive node
- verdict merge/report formatter

测试目标：

- fake LLM 返回 structured `DeepDiveFindings`。
- 单元测试不调用真实外部 API。
- deep-dive 只使用 bounded inputs：`EvidenceBundle`、Stage 1 findings、`EscalationDecision`、review diff/focus。
- confirmed findings 合并进 verdict，但不覆盖 Stage 1 findings。
- downgraded findings 只进入 metadata/notes，不删除 Stage 1。
- `stage2_ran=True`、`stage2_reason`、summary/trace/uncertainties 进入 report。

推荐测试：

```bash
.venv/bin/python -m pytest tests/test_v0_2_deep_dive.py tests/test_verdict.py -q
```

## 3. 推荐日常验证命令

### 快速阶段验证

```bash
.venv/bin/python -m pytest \
  tests/test_v0_2_evidence.py \
  tests/test_v0_2_escalation.py \
  tests/test_v0_2_deep_dive.py \
  -q
```

### 完整 v0.2 验证

```bash
.venv/bin/python -m pytest \
  tests/test_v0_2_deep_dive.py \
  tests/test_v0_2_escalation.py \
  tests/test_v0_2_evidence.py \
  tests/test_tools.py \
  tests/test_evidence.py \
  tests/test_config.py \
  tests/test_prompts.py \
  tests/test_verdict.py \
  tests/test_engine.py \
  -q
```

### 全量回归

```bash
.venv/bin/python -m pytest -q
git diff --check
```

## 4. 自审核与分批提交策略

每批提交前建议执行：

```bash
git add <本批文件>
DEEPSEEK_API_KEY=$DEEPSEEK_API_KEY .venv/bin/python -m commitsentinel review --staged --no-interactive --config commitsentinel.yaml
.venv/bin/python -m pytest <本批相关测试> -q
git diff --cached --check
git commit -m "<message>"
```

建议批次：

1. **Finding provenance + prompt contract**
   - schema、prompt、formatter、相关测试。
2. **Third-party evidence collectors**
   - Ruff/Bandit 工具、collector、config、相关测试。
3. **v0.2 fixture eval baseline**
   - `tests/fixtures/v0_2/`、`tests/test_v0_2_evidence.py`、文档。
4. **Escalation gate**
   - escalation model/node、graph route、report metadata、相关测试。
5. **Bounded deep-dive**
   - deep-dive model/agent/prompt、graph route、verdict merge/report、相关测试。
6. **Docs/config sync**
   - README、中文 README、example config、可测试实现指南。

## 5. 后续增强方向

当前实现已经可测试，但不是终点。建议后续继续增强：

1. 自动生成 `behavior_changes`。
2. 自动生成 `callsite_impacts`。
3. 对 fixture eval 增加 expected finding category 和 expected severity。
4. 增加 live LLM smoke test，但默认跳过，需要环境变量显式启用。
5. 给 deep-dive 增加 token budget / evidence budget 测试，防止大型 diff 失控。
6. 将 self-review 结果保存为 CI artifact 或本地 review report。
