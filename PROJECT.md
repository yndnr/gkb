# 项目事实与维护入口

## 已确认事实

- 仓库：`yndnr/gkb`，Public，默认分支为 `main`。
- Issue #1 确认这是新的 Go 版仓库；旧 TypeScript 仓库与旧 issue 池已归档备份。
- `main` 的初始化提交为空，当前尚无业务骨架、`go.mod` 或可执行的业务构建、测试、运行命令。
- 当前采用单人维护模式，治理基线见 Issue #2。

## 治理基线

- 变更通过短分支和 PR 进入 `main`，仅允许 Squash 合并。
- PR 必须通过 `governance` 检查，标题符合 Conventional Commits，正文恰好包含一条独立主引用；除该主引用外，正文可见文本中不得出现指向 `#N` 的关闭关键词。
- `main` 要求线性历史、严格状态检查、解决 PR 讨论线程，禁止强推和删除。
- 必需批准数为 0，不启用 CODEOWNERS 审批，不设置 bypass actors。
- Actions 默认 `GITHUB_TOKEN` 权限为只读，且不允许批准 PR 审查。
- `governance` 检查使用 `pull_request_target`，只基于受信任的 base 代码运行，仅检出 `pull_request.base.sha`，绝不执行 PR head 或业务代码。

## 维护入口

| 项目 | 当前状态 |
| --- | --- |
| 构建 | 待实际业务骨架落地后补充命令 |
| 测试 | 待实际业务骨架落地后补充命令 |
| 运行 | 待实际业务骨架落地后补充命令 |
| 格式化 / 静态检查 | 待实际业务骨架落地后补充命令 |
| 治理检查 | `.github/workflows/governance.yml`，经 `pull_request_target` 在 PR 上自动运行（`governance` job） |

业务命令首次落地时，应同步更新本表，并记录实际验证命令与结果。
