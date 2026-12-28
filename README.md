# GKB

`yndnr/gkb` 是公开的新 Go 版仓库，当前处于初始化阶段。Issue #1 确认旧 TypeScript 仓库与旧 issue 池已归档备份；新仓库尚无业务骨架和构建命令。

## 当前状态

- 默认分支：`main`
- 维护模式：单人维护，PR + `governance` 检查 + Squash 合并
- 治理 Issue：[建立仓库治理基线](https://github.com/yndnr/gkb/issues/2)
- 业务代码、技术栈细节和运行命令：待实际项目落地后补充

## 仓库入口

- [项目事实与维护入口](PROJECT.md)
- [贡献流程](CONTRIBUTING.md)
- [安全策略](SECURITY.md)
- [仓库协作指令](AGENTS.md)

## 贡献摘要

从最新 `main` 创建短分支，在 PR 中说明变更、实际验证证据和待验项。PR 标题使用 Conventional Commits，正文恰好包含一条独立主引用：`Refs #N` 或 `Closes #N`。除该主引用外，正文可见文本中不得出现 `Closes`/`Fixes`/`Resolves` 等关闭关键词指向 `#N`。`governance` 检查通过 `pull_request_target` 在受信任的 base 代码上运行，只校验格式、不校验 Issue 是否存在。详细要求见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 治理检查的迁移阶段

治理检查正在做两阶段迁移，请注意当前与目标形态的区别：

- **当前（引导阶段）**：workflow 临时同时声明 `pull_request` 与 `pull_request_target`，并用条件检出让引导 PR 自身也能产生真实检查。此阶段的绿色检查来自临时 `pull_request` 通道，检出的是 PR head，**不证明仅保留 `pull_request_target` 的最终形态已验证**。
- **最终形态（合并引导 PR 后随即由清理 PR 达成）**：删除 `pull_request` 触发器与临时 head 检出，只保留 `pull_request_target`，始终只检出 base 提交。清理 PR 需在本地跑全部单测并贴证据（target CI 跑的是 base 的副本）。在此之前，不应宣称仓库已完全由 target 事件保护。

## 安全报告

不要公开提交漏洞细节或凭据。请优先通过仓库 Security 标签页的私密漏洞报告入口联系维护者，流程见 [SECURITY.md](SECURITY.md)。
