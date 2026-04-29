# CommitSentinel

[English README](./README.md)

CommitSentinel 是一个本地优先的 Python 代码变更审查 CLI。它基于 LangGraph 原生、LLM-required、evidence-driven 的多专家流水线，面向 AI 辅助开发场景，重点捕捉传统 lint 往往难以及时发现的问题，例如幻觉 API、逻辑回归、不安全实现、与现有代码不一致，以及测试覆盖缺失。

## 项目描述

CommitSentinel 处在 `git diff` 和合并动作之间。

它可以读取已暂存变更、指定 commit，或单独的 patch 文件，补全上下文后并行运行多类审查专家，最后输出结构化结论，支持 Rich、Markdown 和 JSON 三种报告格式。它不只是检查语法和风格，更关注行为、集成和安全层面的真实风险。

当前仓库的支持范围是明确收敛的：

- `langgraph` 是唯一受支持的执行引擎
- `crewai_impl/` 目录仅作为历史参考代码保留
- 正式审查必须使用在线 LLM；tool-only 模式仅用于显式调试 evidence collectors

## 为什么做这个项目

AI 生成的 Python 代码常见的问题不是“不能运行”，而是“看起来合理，但实际有风险”，例如：

- 调用了根本不存在的 API
- 引入边界条件遗漏或细微逻辑错误
- 弱化了输入校验或安全边界
- 偏离了仓库既有实现模式
- 修改了行为，却没有补测试

CommitSentinel 的目标就是把这一步审查变成本地可执行、可重复、可脚本化的流程，适合个人自审，也适合集成到团队工作流里。

## 核心能力

- 统一 CLI，支持 `--staged`、`--commit`、`--diff` 三种输入
- 内置 5 个 specialist reviewer：逻辑、幻觉、安全、一致性、测试覆盖
- 基于原生 LangGraph `StateGraph`，支持 fan-out / fan-in、可恢复执行、条件 Stage 2 升级，以及 bounded Deep-Dive 审查
- 在 LLM 审查前先收集确定性证据，并统一放入共享 `EvidenceBundle`
- 统一现有分析器证据，并接入可选 Ruff / Bandit 信号；工具只提供 evidence，不直接作为最终裁决
- findings 带有 provenance 字段：confidence、source、evidence type、suggested fixes/tests 和 uncertainty
- 正式审查默认要求在线 LLM，并提供明确的 `--tool-only-debug` 模式用于调试 evidence collectors
- 显式保留 deleted-file 语义，避免分析器把正常删除误判成工具失败
- 支持 Rich、Markdown、JSON 三种输出，并在触发升级时展示 Stage 2 / Deep-Dive 元数据
- 支持人机交互检查点和稳定 `run_id` 恢复

## 工作原理

1. CommitSentinel 先把 staged diff、commit 或 patch 解析为统一的 `DiffContext`。
2. 在可能的情况下补全完整文件上下文，让分析器看到真实的 post-change 文件，而不是只看新增行。
3. LangGraph 先收集确定性 evidence，再并行展开 5 个 specialist 节点。
4. 每个 specialist 读取共享 evidence bundle，并输出带 provenance 的结构化 LLM findings。
5. Escalation gate 会判断高风险、不确定、跨文件或多 reviewer 聚合的问题是否需要 bounded Stage 2 Deep-Dive。
6. 人工检查点可以中断流程，稍后再从磁盘持久化的 checkpoint 恢复。
7. 最终 verdict 节点负责评分、合并、排序并格式化输出。

## 安装

### 环境要求

- Python `3.11` 或 `3.12`
- 使用 `--staged` 和 `--commit` 时需要 Git
- 正式审查需要：可访问的 OpenAI 兼容模型端点
- 可选审查工具：`pylint`、`semgrep`、`ruff`、`bandit`，以及用于测试信号的 `pytest`

### 从源码安装

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

### 可选依赖集合

| 扩展依赖 | 作用 |
| --- | --- |
| `.[review-tools]` | 安装可选的 `pylint`、`semgrep`、`ruff` 与 `bandit` |
| `.[test]` | 安装 `pytest` 与测试辅助依赖 |
| `.[dev]` | 安装当前仓库开发所需的完整依赖集 |

## 快速开始

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .[dev]

commitsentinel init
# 或使用仓库中安全的示例配置：
# cp commitsentinel.example.yaml commitsentinel.yaml
commitsentinel review --diff tests/fixtures/sample_diffs/sql_injection.patch --no-interactive
```

如果你要直接审查当前 Git 工作区，而不是仓库里的示例 patch：

```bash
commitsentinel review --staged
commitsentinel review --commit HEAD
```

如果当前 staged diff 比较大，又不想手动修改 YAML，可以临时提高本次运行的 prompt diff 上限：

```bash
commitsentinel review --staged --max-diff-lines 2000 --no-interactive
```

## 使用方式

### 常用命令

| 任务 | 命令 |
| --- | --- |
| 生成初始配置 | `commitsentinel init` |
| 审查已暂存变更 | `commitsentinel review --staged` |
| 审查指定 commit | `commitsentinel review --commit <sha>` |
| 审查 patch 文件 | `commitsentinel review --diff /path/to/file.patch` |
| 对指定仓库上下文审查 patch | `commitsentinel review --diff /tmp/fix.patch --project-root /path/to/repo` |
| 保存稳定 run id | `commitsentinel review --staged --run-id my-run` |
| 恢复中断的审查 | `commitsentinel resume my-run --project-root /path/to/repo` |
| 在线 LLM 审查 | `commitsentinel review --staged --require-llm` |
| 无 LLM 调试 evidence collectors | `commitsentinel review --staged --tool-only-debug` |
| 输出 Markdown 报告 | `commitsentinel review --staged --output-format markdown --output-file report.md` |
| 使用 DeepSeek V4 Flash 做在线审查 | `commitsentinel deepseek-review --diff /tmp/fix.patch --no-interactive` |

### 输入模式

| 模式 | 适用场景 | 说明 |
| --- | --- | --- |
| `--staged` | 审查即将提交的改动 | 必须在 Git 仓库内执行 |
| `--commit <sha>` | 审计已有提交 | 必须在 Git 仓库内执行 |
| `--diff <file>` | 审查单独导出的 patch | 如需脱离目标仓库运行，可同时传 `--project-root` |

### 输出与退出码

- `0`：审查通过
- `1`：审查未通过，分数达到或超过阈值
- `2`：配置、diff 读取或运行时错误

可选输出格式：

- `rich`
- `markdown`
- `json`

## 配置

执行 `commitsentinel init` 会生成一个基础版 `commitsentinel.yaml`。

```yaml
llm:
  provider: "deepseek"
  base_url: "https://api.deepseek.com"
  api_key: "${DEEPSEEK_API_KEY}"
  model: "deepseek-v4-flash"
  structured_output_strategy: "auto"
  temperature: 0.1
  max_tokens: 4096

review:
  verdict_threshold: 4.0
  enable_human_in_loop: true
  require_live_llm: true
  allow_tool_only_debug: false
  output_format: "rich"
  output_file: null
  max_diff_lines: 600

tools:
  semgrep_ruleset: "p/default"
  pylint_enabled: true
  ruff_enabled: true
  bandit_enabled: true
  coverage_run_enabled: false
```

### 配置要点

- `COMMITSENTINEL_API_KEY` 会在运行时覆盖 YAML 中的 API key
- `review.max_diff_lines` 只限制传给 LLM 的 prompt diff，不影响本地分析器保留完整 diff
- 大型 staged 自审推荐优先使用 `--max-diff-lines` 做一次性覆盖
- `review.parallel_agents` 仍保留在配置模型里，只用于兼容旧配置，当前没有任何受支持引擎读取它
- `review.allow_tool_only_debug` 仅用于调试 evidence collectors，并会把报告标记为不完整
- `--engine crewai` 会被显式拒绝；当前只支持 LangGraph

## LLM 模式

CommitSentinel 的正式审查必须使用在线 LLM。

- `--require-llm` 保留给已有脚本使用，现在等价于默认的正式审查行为
- `--tool-only-debug` 会在没有在线 LLM 的情况下只运行本地 evidence collectors，并把报告标记为 `tool-only-debug`；这不是完整审查
- `deepseek-review` 会从环境变量中读取 DeepSeek 配置，并强制要求在线 LLM

### DeepSeek 快捷用法

```bash
export DEEPSEEK_API_KEY="..."
export DEEPSEEK_BASE_URL="https://api.deepseek.com"
export DEEPSEEK_MODEL="deepseek-v4-flash"

commitsentinel deepseek-review \
  --diff tests/fixtures/sample_diffs/sql_injection.patch \
  --no-interactive
```

### 安全与密钥管理

- `commitsentinel.yaml` 是本地配置文件，已被 git 忽略
- 使用 `commitsentinel.example.yaml` 作为可提交的安全配置模板
- 不要把真实 API key 提交进任何配置、文档、测试、shell history、故障单、issue 或共享转录里
- 优先使用 `COMMITSENTINEL_API_KEY`、`DEEPSEEK_API_KEY` 这类环境变量

## 开发与验证

### 干净安装 smoke 测试

```bash
bash scripts/verify_clean_install.sh minimal
bash scripts/verify_clean_install.sh review-tools
```

它们分别验证：

- `minimal`：在独立临时虚拟环境中安装仓库并跑一条基础审查流程
- `review-tools`：确认可选分析器不仅已安装，而且真的能被审查流程发现和调用

### 运行测试

```bash
pytest
```

## 仓库结构

```text
commitsentinel/              核心 CLI、diff 解析、graph 运行时、数据模型、报告与工具封装
tests/                       单元测试与示例 patch fixture
scripts/                     辅助脚本，例如干净安装验证
crewai_impl/                 仅保留作历史参考的旧实验代码
commitsentinel.example.yaml  安全配置模板；复制为被忽略的 commitsentinel.yaml 后本地使用
```

## 更多文档

- `docs/llm_required_v0_2_plan/`：v0.2 已完成的 LLM-required、evidence-driven 审查引擎升级实施记录。
- `docs/llm_required_v0_3_plan/`：下一轮产品化增强的规划文档；这是未来计划，不代表已完成实现。
- README、CLI 内置帮助、测试以及 `crewai_impl/README.md` 仍是当前公开维护文档入口。

## 项目状态

CommitSentinel v0.2 已完成：正式审查要求在线 LLM 判断，确定性 collectors 统一写入 evidence 层，findings 带 provenance，LangGraph 流水线可按需升级到 bounded Deep-Dive 分析。仓库里仍保留部分历史实验文件，主要用于记录设计演进，但真正受支持、面向实际使用的路径只有通过 `commitsentinel` CLI 暴露出来的原生 LangGraph 引擎。
