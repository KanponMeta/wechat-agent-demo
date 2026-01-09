# Qwen3 Computer Use 实现方案

> 本文档描述了基于 Qwen3-VL grounding 能力和 tools API 的 Computer Use 新实现。

## 1. 背景

原有的 `computer_use_planner.py` 使用 JSON Prompt 方式让模型输出动作，存在以下问题：

- **坐标精度有限**：模型需要估算 UI 元素的坐标，容易出现偏差
- **解析不稳定**：依赖正则解析 JSON，模型输出格式变化时容易失败
- **缺乏结构化**：没有使用 Qwen3-VL 的原生能力

## 2. 解决方案

### 2.1 核心改进

新实现 `qwen3_computer_use_planner.py` 利用 Qwen3-VL 的两个关键能力：

1. **Visual Grounding**：模型直接在图像中识别和定位 UI 元素，返回精确边界框
2. **Tools API**：使用结构化的工具调用（function calling）规划动作

### 2.2 架构对比

```
传统实现:
  截图 → JSON Prompt → 模型估算坐标 → 解析 JSON → 执行

新实现:
  截图 → Tools API → 工具调用 → Grounding 定位 → 精确坐标 → 执行
```

```mermaid
graph TB
    subgraph old[传统实现 computer_use_planner.py]
        oldPrompt[JSON Prompt] --> oldModel[qwen-vl-plus]
        oldModel --> oldParse[手动解析 JSON]
        oldParse --> oldCoord[模型估算坐标]
    end
    
    subgraph new[新实现 qwen3_computer_use_planner.py]
        newTools[Tools Definition] --> newModel[qwen-vl-plus + tools]
        newModel --> newGrounding[Grounding 定位]
        newGrounding --> newCoord[精确边界框]
    end
    
    config[config.yaml] --> selector{use_qwen3_planner}
    selector -->|true| new
    selector -->|false| old
```

## 3. 实现细节

### 3.1 工具定义

新实现定义了以下工具（在 `COMPUTER_USE_TOOLS` 中）：

| 工具名 | 说明 | 参数 |
|--------|------|------|
| `click_element` | 点击指定 UI 元素 | `element`: 元素描述, `button`: 鼠标按键 |
| `type_text` | 输入文本 | `text`: 文本内容, `clear_first`: 是否先清空 |
| `press_key` | 按键 | `key`: 按键名称 |
| `scroll_area` | 滚动区域 | `area`: 区域描述, `direction`: 方向, `amount`: 量 |
| `wait` | 等待 | `seconds`: 秒数 |
| `task_complete` | 完成任务 | `reason`: 完成原因 |

### 3.2 Grounding 定位

当模型调用 `click_element` 或 `scroll_area` 时，会触发 Grounding 定位：

```python
async def _locate_element_with_grounding(
    self,
    screenshot_base64: str,
    element_description: str,
) -> Optional[List[int]]:
    """使用 Qwen3-VL grounding 能力定位元素"""
    prompt = f"在这张微信截图中，找到【{element_description}】的位置。请使用 <box> 标记。"
    
    # 调用模型
    response = MultiModalConversation.call(model=self.model, messages=[...])
    
    # 解析 <box>(x1,y1),(x2,y2)</box>
    match = re.search(r'<box>\((\d+),(\d+)\),\((\d+),(\d+)\)</box>', content)
    if match:
        return [int(match.group(i)) for i in range(1, 5)]
```

### 3.3 工作流程

```mermaid
sequenceDiagram
    participant Task as ComputerUseTask
    participant Planner as Qwen3Planner
    participant Model as qwen-vl-plus
    participant Gateway as AgentGateway
    
    Task->>Gateway: observe() 获取截图
    Task->>Planner: plan_next_action(screenshot, goal, history)
    Planner->>Model: 调用 tools API
    Model-->>Planner: tool_calls: click_element("搜索框")
    Planner->>Model: grounding 定位 "搜索框"
    Model-->>Planner: <box>(85,52),(245,78)</box>
    Planner-->>Task: action={click, x=165, y=65}
    Task->>Gateway: act(action)
```

## 4. 配置说明

### 4.1 配置项

在 `config.yaml` 中添加以下配置：

```yaml
computer_use:
  # 选择使用哪个实现
  use_qwen3_planner: false  # true=新实现, false=传统实现
  
  # 新实现专用配置
  use_grounding: true       # 是否使用 grounding 定位元素
  use_tools_api: true       # 是否使用 tools API
```

### 4.2 渐进式切换

建议按以下步骤切换到新实现：

1. **初期**：`use_qwen3_planner: false`（使用传统实现）
2. **测试阶段**：手动切换为 `true` 进行测试
3. **验证通过后**：默认改为 `true`

## 5. 使用方式

### 5.1 工厂函数

服务层使用工厂函数自动选择实现：

```python
from server.services import create_computer_use_planner, create_computer_use_task

# 根据配置自动选择
planner = create_computer_use_planner()
task = create_computer_use_task(gateway, planner)

# 执行任务
success, message = await task.execute(agent_id, goal)
```

### 5.2 直接使用新实现

如果需要明确使用新实现：

```python
from server.services import Qwen3ComputerUsePlanner, Qwen3ComputerUseTask

planner = Qwen3ComputerUsePlanner()
task = Qwen3ComputerUseTask(gateway, planner)
```

## 6. 文件清单

### 新建文件

| 文件 | 说明 |
|------|------|
| `server/services/qwen3_computer_use_planner.py` | Qwen3 新实现 |

### 修改文件

| 文件 | 修改内容 |
|------|----------|
| `server/config.py` | 添加 `use_qwen3_planner`, `use_grounding`, `use_tools_api` 配置 |
| `config.yaml` | 添加配置项 |
| `server/services/__init__.py` | 添加工厂函数 `create_computer_use_planner`, `create_computer_use_task` |
| `server/services/chat_poller.py` | 使用工厂函数创建 planner |
| `server/services/notifier.py` | 使用工厂函数创建 planner |
| `server/services/computer_use_planner.py` | 更新便捷函数使用工厂 + 修复坐标 bug |
| `docs/ARCHITECTURE.md` | 添加两种实现的对比说明 |

## 7. 坐标转换修复

在更新过程中，同时修复了传统实现中的坐标转换 bug：

**原代码（有 bug）：**
```python
center_x = int(round(center_x_norm * screen_width / COORDINATE_NORMALIZE_MAX/2))
```

**修复后：**
```python
center_x = int(round(center_x_norm * screen_width / COORDINATE_NORMALIZE_MAX))
```

多余的 `/2` 会导致坐标值减半，影响点击精度。

## 8. 预期效果

1. **零风险**：旧实现保留，可随时回退
2. **高精度**：grounding 提供更准确的元素定位
3. **可测试**：新旧实现可并行对比
4. **易维护**：代码结构清晰，职责分离

## 9. 参考资料

- [Qwen3-VL computer_use.ipynb](https://github.com/QwenLM/Qwen3-VL/blob/main/cookbooks/computer_use.ipynb)
- [DashScope MultiModalConversation API](https://help.aliyun.com/document_detail/2712195.html)
- [Function Calling 文档](https://help.aliyun.com/document_detail/2712576.html)

