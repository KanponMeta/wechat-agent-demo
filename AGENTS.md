# Agent 配置

本项目使用 AI Agent 辅助管理 Git 工作流。

## 可用技能

<available_skills>
<skill>
<name>gitee-workflow</name>
<description>Gitee 仓库工作流管理 - 处理 commit 格式检查、PR 合并、版本发布和部署</description>
<location>project</location>
</skill>
</available_skills>

## 技能目录结构

所有技能统一存放在 `.claude/skills/` 目录下：

```
.claude/skills/
└── gitee-workflow/          # Gitee 工作流管理
    ├── SKILL.md             # 技能定义
    ├── references/          # 参考模板
    │   ├── feishu-templates.md
    │   └── release-note-template.md
    └── scripts/
        └── deploy.sh
```

## 技能使用说明

### gitee-workflow

当用户提出以下类型的请求时，加载此技能：

- 检查 PR 的 commit 格式
- 合并 PR 到 feature 分支
- 发布 feature 分支到 master
- 执行版本部署

**加载命令：**

```bash
openskills read gitee-workflow
```

**常用指令：**

| 指令 | 说明 |
|------|------|
| `检查 PR #N 的 commit 格式` | 检查 PR 提交格式是否符合规范 |
| `合并 PR #N 到 feature/vX.X.X` | Squash 合并到 feature 分支 |
| `发布 feature/vX.X.X 到 master` | 合并到 master 并打 tag |
| `部署 vX.X.X` | 执行部署脚本 |

---

## MCP 工具配置

本项目依赖以下 MCP 服务：

### Gitee MCP

用于操作 Gitee 仓库，需要配置：

- Access Token（具有仓库读写权限）
- 仓库 Owner 和 Repo 名称

### 飞书 MCP

用于发送通知，需要配置：

- Webhook URL（飞书群机器人）

---

## 注意事项

1. 合并和部署操作会在执行前请求确认
2. Commit 格式必须以 `ATC-数字:v数字` 开头
3. 部署脚本位于 `.claude/skills/gitee-workflow/scripts/deploy.sh`

<skills_system priority="1">

## Available Skills

<!-- SKILLS_TABLE_START -->
<usage>
When users ask you to perform tasks, check if any of the available skills below can help complete the task more effectively. Skills provide specialized capabilities and domain knowledge.

How to use skills:
- Invoke: Bash("openskills read <skill-name>")
- The skill content will load with detailed instructions on how to complete the task
- Base directory provided in output for resolving bundled resources (references/, scripts/, assets/)

Usage notes:
- Only use skills listed in <available_skills> below
- Do not invoke a skill that is already loaded in your context
- Each skill invocation is stateless
</usage>

<available_skills>

<skill>
<name>gitee-workflow</name>
<description>Gitee 仓库工作流管理技能 - 处理 Feature 分支合并、每日工作总结和项目总结。当用户需要合并 Feature 分支到 master、生成工作日报或项目总结时使用。</description>
<location>project</location>
</skill>

<skill>
<name>mcp-builder</name>
<description>Guide for creating high-quality MCP (Model Context Protocol) servers that enable LLMs to interact with external services through well-designed tools. Use when building MCP servers to integrate external APIs or services, whether in Python (FastMCP) or Node/TypeScript (MCP SDK).</description>
<location>project</location>
</skill>

<skill>
<name>skill-creator</name>
<description>Guide for creating effective skills. This skill should be used when users want to create a new skill (or update an existing skill) that extends Claude's capabilities with specialized knowledge, workflows, or tool integrations.</description>
<location>project</location>
</skill>

</available_skills>
<!-- SKILLS_TABLE_END -->

</skills_system>
