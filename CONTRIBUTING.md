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

PR 标题必须符合 Conventional Commits。PR 正文必须恰好包含一条独立主引用行：

- 不需要在合并后关闭 Issue 时使用 `Refs #N`。
- 合并后应关闭 Issue 时使用 `Closes #N`。
- `N` 必须为正整数；不要把主引用写在列表、句子或 HTML 注释中。

PR 正文还应包含：

- 变更说明；
- 实际验证证据；
- 待验项，没有时明确写“无”。

可使用 [PR 模板](.github/PULL_REQUEST_TEMPLATE.md)。`governance` 检查会忽略 HTML 注释中的示例，只统计正文里的真实独立主引用。

## 复核与合并

- 等待 `governance` 检查通过，并根据复核意见处理 PR 讨论线程。
- 必需批准数为 0，但创建者仍应等待维护者明确授权后合并。
- 仓库仅允许 Squash 合并，合并后删除分支。
