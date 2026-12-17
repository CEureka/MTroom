# AI 智能助手预约功能变更说明

**日期**：2026-12-04
**涉及模块**：后端 LangChain Agent、前端 AI 聊天页
**变更性质**：缺陷修复 + 流程重构（写库责任从模型转移到前端确定性代码）

---

## 一、问题现象

用户在 AI 智能助手中预约实验室，AI 回复"预约成功"，但：

- MySQL 的 `reservations` 表没有新增记录
- "我的预约"页面看不到预约
- 而实验室列表页点击预约一切正常

## 二、根因分析

通过隔离验证（内存/文件 SQLite + 项目真实 LangGraph）定位到三个叠加问题：

### 1. 写库工具从未被真正调用

逐步观察 graph 执行发现：

- 第 1 轮：AI 查到 `lab_id=3`，询问用户具体时段
- 第 2 轮用户回复"确认"：AI **重新查询一遍**，又自己编出时段，再次要求用户确认
- `reservations` 始终 0 行

**原因**：前端每轮只把纯文本历史发给后端，`run_agent` 只重建 `HumanMessage`/`AIMessage`，上一轮的 `tool_calls` 和 `ToolMessage` 全部丢失。模型每轮都像第一次对话，陷入"查询 → 复述 → 要确认"的死循环，永远走不到 `create_lab_reservation`。

所谓"预约成功"是模型的文本幻觉，不代表任何真实操作。

### 2. 日期幻觉

模型虽然调用了 `get_today`，却把"明天"算成了 `2026-09-21`（真实日期为 `2026-12-04`）。即使走到落库也会被"预约日期不能小于当前日期"拒绝。

### 3. 异常被三层吞掉

工具内部 `except`、`run_agent` 的 `except`、前端非 200 静默，导致任何失败对用户和开发者都不可见。

## 三、改动清单

### 文件 1：`backend/app/services/agent_service.py`

| 位置 | 改动 |
|---|---|
| `SYSTEM_PROMPT` | 重写。明确告知 AI "没有提交预约权限，禁止声称预约成功"；要求输出 `[[RESERVATION]]{...}[[/RESERVATION]]` 预约单标记；规定 JSON 字段格式；要求用户回复"确认"时只提示点按钮，不再重复查询 |
| `build_agent()` | 从工具列表中过滤掉 `create_lab_reservation`，Agent 物理上只剩 `search_lab_docs` / `list_open_labs` / `list_lab_equipments` / `get_today` 四个查询工具 |
| `run_agent()` | 把服务器真实的"今天/明天/后天"日期注入 `SystemMessage`，禁止模型自行推算；`recursion_limit` 从 10 调到 20 |
| 异常处理 | `except` 增加异常类型打印和 `traceback.print_exc()` |
| 返回处理 | 修正 `content.strip()` 早于 `isinstance(content, list)` 判断的顺序错误；整轮无文本回复时返回兜底文案，不再隐式返回 `None` 触发 500 |

### 文件 2：`frontend/src/views/AIChat.vue`

| 位置 | 改动 |
|---|---|
| 新增 `parseReservation()` | 从 AI 回复中提取 `[[RESERVATION]]` 标记并解析 JSON，同时把标记从展示文本中移除，避免用户看到原始标记 |
| 新增确认卡片 | 显示"待确认预约单"：实验室、设备、日期、时段，以及"确认预约"/"放弃"按钮 |
| 新增 `confirmReservation()` | 提交前校验日期不早于今天、开始时间早于结束时间；然后调用 `createReservationApi`（与列表页完全相同的接口）落库；成功后追加提示消息并清空卡片 |
| `handleSend()` | 收到 AI 回复后先解析预约单，有则设置 `pendingReservation` |
| 欢迎语 | 改为"我会生成预约单，由你点按钮确认提交" |

### 文件 3：`backend/app/services/agent_tools.py`

| 位置 | 改动 |
|---|---|
| 新增 `_to_date()` | 把"今天/明天/后天/2026年12月5日"等归一为 `YYYY-MM-DD` |
| 新增 `_to_clock()` | 把"下午2点/14点30分/14:00"等归一为 `HH:mm` |
| 新增 `_to_int_or_none()` | 把"无"/空串/`None` 归一为 `None`，其余尝试转整数 |
| `create_lab_reservation()` | 参数类型放宽为 `str \| int`，docstring 补充格式说明；内部先归一化再构造 `ReservationCreateRequest`；DTO 从 ORM 模型改为 schema；增加 `[AI-TOOL]` 入参/落库/失败日志 |

> 说明：该函数已从 Agent 的工具列表中移除，当前不再被 Agent 调用；保留代码以便将来需要时复用。

## 四、新旧流程对比

**旧流程（不可靠）**

```
用户描述预约 → AI 查询 → AI 复述 → 用户回"确认" → AI 再次查询 → AI 再说"请确认" → 死循环
```

**新流程（确定性）**

```
用户描述预约 → AI 查询 → AI 输出预约单标记 → 前端解析并显示确认卡片
→ 用户点"确认预约" → 前端直接调 /api/reservation → 落库 → "我的预约"可见
```

关键设计原则：**写库操作必须由确定性代码路径完成，不能交给 LLM 自行决定。**

## 五、验证结果

| 验证项 | 结果 |
|---|---|
| 真实模型输出预约单 | AI 输出 `date=2026-12-05`（正确）的合法 JSON 标记 |
| 前端解析标记 | 解析成功，字段完整 |
| 模拟点击确认后落库 | `reservations` 新增 1 行 |
| 中文参数归一化 | `明天 + 下午2点` → `2026-12-05 14:00`，落库成功 |
| 非法 lab_id | 返回明确错误，不再抛 `ValidationError` 挂掉 graph |
| 返回处理四种场景 | 只有工具调用 / list content / 正常文本 / 抛异常，均符合预期 |
| 前端 `vite build` | 通过 |
| 后端 `py_compile` | 通过 |

## 六、上线步骤

1. 重启 uvicorn（后端改动生效）
2. 重启前端 dev server（前端改动生效）
3. 在 AI 助手中试一次预约，确认出现蓝色"待确认预约单"卡片
4. 点击"确认预约"，检查 `reservations` 表和"我的预约"页面

## 七、已知限制与后续建议

- **跨轮上下文仍未保留**：前端每轮只传纯文本，工具结果仍会丢失。当前通过"预约单标记 + 前端确认"绕过了这个问题，但 AI 的记忆仍不完整。若后续需要多轮复杂对话，可考虑让前端保存完整消息历史（含 `ToolMessage`）并在确认时回传。
- **`remark` 字段**：预约单标记中未包含备注，前端提交时传 `null`。如需备注，需在 prompt 和解析逻辑中补充。
- **`get_today` 工具仍在**：虽然日期已由后端注入，模型仍可能调用该工具，属冗余但无害。
- **前端提交校验**：目前只校验日期不过期和时段先后，开放时间、时段冲突等规则由后端 `create_reservation` 统一校验，失败时前端拦截器会弹出错误提示。
