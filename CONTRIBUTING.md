# 提交与合入

`main` 是唯一长期分支。每个 PR 聚焦一项可独立验证和回退的变更，合入后主线只增加一条提交。

## 开发

1. 检查工作区和当前分支，保留其他人的未提交改动。从最新 `origin/main` 建立短分支，如 `feat/field-index`、`fix/grade-export`。
2. 按逻辑分批提交。标题和正文优先使用中文。用 `git config --local user.email` 为本仓库设置本人同意公开的 GitHub 已验证邮箱或 noreply 地址。推送前检查 `git diff --cached` 以及 `git log origin/main..HEAD` 的作者、邮箱和内容。
3. 只推送当前工作分支，禁止 `push --all`、`--mirror` 或将匿名化前的历史合回主线。原始材料、派生敏感数据、凭据、本地数据库和未授权截图不得出现在任何提交或 PR 中。
4. 对照 [README](README.md) 运行相关检查。PR 写清背景、方案、验证结果、未验证项与回退办法。界面变更使用合成样例截图。涉及迁移时说明备份与数据兼容性。

## Squash and Merge

PR 标题即合入标题的主体，格式为 `type(scope): 摘要`，作用域可省略。类型取 `feat`、`fix`、`docs`、`refactor`、`test`、`perf`、`build`、`ci`、`chore`、`style` 或 `revert`。作用域用小写英文、数字和短横线。标题不超过 72 个字符，优先用中文描述具体变化，避免“更新”之类无法辨识的摘要。

例如：`feat(rules): 按业务上下文筛选同名术语`、`fix: 修正复核后导出的来源行号`。PR 标题不手写 PR 编号，合入时保留 GitHub 生成的 `(#编号)`。正文沿用经过整理的 PR 描述，删除模板提示、临时日志和重复提交列表。

合入前审阅最终差异，确认 `pr-title`、`material-audit` 和 `frontend` 通过、讨论已解决且分支与主线同步。单人开发不要求第二人批准。只用 **Squash and Merge**，不跳过检查。

GitHub 不会自动读取本地提交邮箱。合入自己的 PR 时，核对最新 PR 标题、正文和本仓库的邮箱配置，显式指定已验证的提交 SHA 和作者邮箱：

```sh
gh pr merge <编号> --squash --match-head-commit <已核验的SHA> --author-email "$(git config --local --get user.email)"
```

如果本仓库未配置邮箱或 GitHub 拒绝该地址，暂停合入并检查 [GitHub 邮箱设置](https://github.com/settings/emails)。未经本人确认，不替换地址或回退到默认邮箱。

合入后确认 PR 状态、合入提交的作者邮箱与主线 CI，本地 `main` 只做快进同步。下一项任务重新从主线开分支，不复用已 squash 的分支。出现回归时通过新 PR 回退该条合并提交，不改写公开历史。
