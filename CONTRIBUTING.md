# 贡献流程

## 开始之前

1. 阅读 [AGENTS.md](AGENTS.md) 和 [PROJECT.md](PROJECT.md)。
2. 确认 Issue、范围和验收条件；治理工作参见 Issue #2。
3. 从最新 `main` 创建短分支，不直接提交 `main`。

## 实施与验证

- 保持最小改动，只修改本任务需要的文件。
- 使用现有真实 Git 身份，提交标题遵循 Conventional Commits，例如 `docs: 补充贡献流程`。
- 记录实际执行的命令、环境和结果；无法验证的内容放入“待验项”。
- 不提交 secrets、token、private key、本地环境文件或日志。
- 不加入 AI 作者、共同作者或署名。

## 创建 PR

PR 标题必须符合 Conventional Commits；scope 若存在须含至少一个非空白字符，冒号后须有非空白描述。

### 唯一主引用

PR 正文必须恰好包含一条真实主引用行，并满足以下契约：

- 不需要在合并后关闭 Issue 时使用 `Refs #N`。
- 合并后应关闭 Issue 时使用 `Closes #N`。
- `N` 必须是 ASCII 正整数（`1` 起，不接受前导零、负数或非 ASCII 数字）。
- 合法主引用只接受规范大小写 `Refs` / `Closes`；候选检测大小写不敏感，其他大小写或格式畸形都会导致检查失败。
- 唯一主引用必须顶格、未缩进、独立成行，不依赖列表、引用或其他 Markdown 容器的自动关联。
- 主引用位于 HTML 注释、单行成对反引号行内代码、fenced code block 和缩进代码块之外。

### 关闭关键词禁止范围

除那条主引用外，正文任何可见文本位置（普通段落、列表、引用块等）都不得出现 GitHub 关闭关键词指向 `#数字`：即 `close` / `closes` / `closed`、`fix` / `fixes` / `fixed`、`resolve` / `resolves` / `resolved` 后接 `#N`（大小写不敏感）。这些写法会在合并时自动关闭 Issue，与“唯一主引用”冲突，因此一律失败。出现在 HTML 注释和代码（行内代码、fenced、缩进代码块）中的示例会被忽略。

### 检查器边界

- 检查器只做格式校验：不校验 Issue 是否存在、是否属于本仓库，也不判断 PR 内容质量。
- 检查器仅基于原始行首做确定性识别，不实现完整 Markdown 容器解析，也不承诺完整 GFM 语义。例如引用块里的 `Refs #N` 不会被当作主引用。
- HTML 注释必须使用 `-->` 正确闭合；未闭合、使用 `--!>` 错误闭合，或代码围栏未闭合时都会失败。
- 反引号围栏的 info string 含反引号时按 GFM 不作为围栏。
- 正文总长和单行长度设有上限，超限时检查会给出明确错误。
- 检查使用固定语义、不依赖宿主 locale，对相同输入结果稳定。

PR 正文还应包含：

- 变更说明；
- 实际验证证据；
- 待验项，没有时明确写“无”。

可使用 [PR 模板](.github/PULL_REQUEST_TEMPLATE.md)。

## 治理检查的运行方式

`governance` 检查定义在 `.github/workflows/governance.yml`。目标形态只使用 `pull_request_target`：工作流与检查脚本始终取自 base 分支（默认分支）的受信任版本，PR 作者无法改写必需检查逻辑；运行时只检出 `github.event.pull_request.base.sha`，绝不检出或执行 PR head 与业务代码；权限仅 `contents: read`，不注入 secrets。

当前处于**两阶段迁移的引导阶段**：

1. **引导 PR（本次）** 临时同时声明 `pull_request` 与 `pull_request_target`，并使用条件检出：`pull_request_target` 走 `base.sha`，只有引导阶段的 `pull_request` 才走 `head.sha`。这样引导 PR 自身也能产生真实的 `governance` 检查，且不会伪造状态或绕过 Ruleset。`pull_request` 是迁移临时通道，**不构成永久安全**。
2. **清理 PR（合并引导 PR 后立即创建）** 删除 `pull_request` 触发器与临时 head 检出，只保留 `pull_request_target`。由于工作流此时已进入默认分支，后续 PR 会由 base 中的 target workflow 产生真实检查，完成最终验证。

引导窗口内本仓库只有这一个受控 PR；在删除 `pull_request` 之前，不要声称仓库已永久安全，也不要在此期间引入其它外部 PR。回归测试位于 `.github/scripts/tests/`，先于真实 PR 元数据检查在 CI 中运行，并包含静态断言：target 永远检出 base、`pull_request` 仅作为临时迁移通道存在、target 配置不含 head 检出。

## 复核与合并

- 等待 `governance` 检查通过，并根据复核意见处理 PR 讨论线程。
- 必需批准数为 0，但创建者仍应等待维护者明确授权后合并。
- 仓库仅允许 Squash 合并，合并后删除分支。
