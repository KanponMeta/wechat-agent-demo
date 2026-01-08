# 飞书通知消息模板

使用飞书 MCP (lark-mcp) 发送通知时，请按照以下模板格式化消息内容。

---

## 1. 版本发布通知

**使用场景**：当 feature 分支成功合并到 master、创建 tag 并完成部署后发送

**模板：**

```
🚀 版本发布成功

版本号：vX.X.X
发布时间：YYYY-MM-DD HH:mm
环境：生产环境

📋 更新内容：
[Changelog 内容，包含所有 ATC 任务（格式：ATC-项目名-数字:v数字）]

🎉 部署已完成，请验证功能正常。

🔗 详情：https://gitee.com/[owner]/[repo]/releases/tag/vX.X.X
```

**示例：**

```
🚀 版本发布成功

版本号：v1.12.1
发布时间：2025-01-04 14:30
环境：生产环境

📋 更新内容：
- ATC-OU-001:v1 实现用户登录功能
- ATC-OU-002:v1 添加表单验证逻辑
- ATC-OU-003:v2 优化首页加载速度
- ATC-OU-004:v1 修复移动端菜单关闭问题

🎉 部署已完成，请验证功能正常。

🔗 详情：https://gitee.com/capsio-official/capsio-official-website/releases/tag/v1.12.1
```

---

## 2. 部署失败通知

**使用场景**：当部署脚本执行失败时发送

**模板：**

```
❌ 部署失败

版本号：vX.X.X
失败时间：YYYY-MM-DD HH:mm
环境：生产环境

📛 错误信息：
[脚本输出的错误信息]

⚠️ 请及时处理！如需回滚，请联系运维团队。
```

**示例：**

```
❌ 部署失败

版本号：v1.12.1
失败时间：2025-01-04 14:35
环境：生产环境

📛 错误信息：
Error: Failed to pull from Gitee mirror
curl: (7) Failed to connect to 192.168.50.229 port 8929: Connection refused

⚠️ 请及时处理！如需回滚，请联系运维团队。
```

---

## 3. 今日工作总结

**使用场景**：总结 feature 分支今日工作时发送

**模板：**

```
📅 项目今日工作总结

日期：YYYY-MM-DD
分支：feature/vX.X.X

✅ 已完成：
- ATC-项目名-XXX:vX [任务描述]
- ATC-项目名-XXX:vX [任务描述]
[更多任务...]

📊 统计：
- 完成任务数：N
- 涉及模块：[模块列表]

🔄 飞书表格同步：已更新 N 条记录状态为"已完成"
```

**示例：**

```
📅 项目今日工作总结

日期：2025-01-04
分支：feature/v1.12.2

✅ 已完成：
- ATC-OU-005:v1 实现产品页面国际化
- ATC-OU-006:v1 添加联系表单后端对接
- ATC-OU-007:v2 优化首页动画效果
- ATC-OU-008:v1 修复产品图片加载问题

📊 统计：
- 完成任务数：4
- 涉及模块：产品模块、联系模块、首页模块

🔄 飞书表格同步：已更新 4 条记录状态为"已完成"
```

---

## 4. Commit 格式检查失败通知

**使用场景**：当检测到不符合规范的 commit 时（可选发送）

**模板：**

```
⚠️ Commit 格式检查失败

分支：feature/vX.X.X
检查时间：YYYY-MM-DD HH:mm

以下 commits 不符合格式规范：
• [commit hash 前7位] [commit message]
• [commit hash 前7位] [commit message]

正确格式：ATC-项目名-数字:v数字 描述
格式说明：
- ATC 是固定前缀
- 项目名为大写字母（如 OU）
- 数字为任务编号（如 001）
- v数字为任务版本（如 v1）
示例：ATC-OU-001:v1 实现用户登录功能

⚠️ 请修复后再合并到 master
```

**示例：**

```
⚠️ Commit 格式检查失败

分支：feature/v1.12.1
检查时间：2025-01-04 14:00

以下 commits 不符合格式规范：
• a1b2c3d 修复bug
• e4f5g6h feat: 添加新功能
• i7j8k9l 更新文档

正确格式：ATC-项目名-数字:v数字 描述
格式说明：
- ATC 是固定前缀
- 项目名为大写字母（如 OU）
- 数字为任务编号（如 001）
- v数字为任务版本（如 v1）
示例：ATC-OU-001:v1 实现用户登录功能

⚠️ 请修复后再合并到 master
```

---

## 发送方式

使用飞书 MCP (lark-mcp) 的 `im_v1_message_create` 工具发送消息：

```json
{
  "receive_id_type": "chat_id",
  "receive_id": "oc_xxxxx",
  "msg_type": "text",
  "content": "{\"text\":\"[上述模板内容]\"}"
}
```

**注意事项：**
1. `receive_id` 需要配置为目标群聊的 `chat_id`
2. 消息内容需要进行 JSON 转义
3. 时间格式统一使用 `YYYY-MM-DD HH:mm`
4. 版本号格式统一使用 `vX.X.X`
5. 如果消息过长，可以适当精简，但关键信息必须保留

---

## 飞书表格操作

### 查询任务记录

使用 `bitable_v1_appTableRecord_search` 工具查询：

```json
{
  "app_token": "bascxxx",
  "table_id": "tblxxx",
  "filter": {
    "conjunction": "and",
    "conditions": [
      {
        "field_name": "任务编号",
        "operator": "is",
        "value": ["ATC-OU-001"]
      },
      {
        "field_name": "版本号",
        "operator": "is",
        "value": ["v1"]
      }
    ]
  }
}
```

### 更新任务状态

使用 `bitable_v1_appTableRecord_update` 工具更新：

```json
{
  "app_token": "bascxxx",
  "table_id": "tblxxx",
  "record_id": "recxxx",
  "fields": {
    "状态": "已完成"
  }
}
```

**表格字段说明：**
- **任务编号**：ATC-项目名-XXX 格式（如 ATC-OU-001）
- **版本号**：vX 格式（如 v1）
- **状态**：进行中 / 已完成 / 已取消
- **完成时间**：自动填充当前时间（可选）

