# molly 压缩记忆（详略记忆）交接文档

> 更新：2026-12-16  
> 代码入口：`memories.py`（核心）、`memory.py`（原文存储）、`context.py`（注入）、`main.py`（后台任务与当前对话详细历史）、`tools.py`（`search_history`）、`llm.py`（压缩调用）  
> 建议位置：`docs/HANDOVER-COMPRESSED-MEMORY.md`（或并入 `docs/HANDOVER.md` 的记忆章节）  
> 安全说明：本文档不包含真实聊天内容、QQ 号、API key 或服务器凭据；示例均为合成数据。

---

## 0. Summary / Intro（可直接用于 README/Release）

### 中文摘要

**压缩记忆（详略记忆）**：完整聊天原文永久保留在 `people/QQ<qq>.json`；对话按「轮」自动切分，每一轮单独用独立压缩 key 压成第一人称摘要，追加到 `people/QQ<qq>.略.json`，旧摘要永不改写。上下文里较早的轮次显示摘要，最近的轮次保留原文；详细不足时可按 token 预算裁剪。她还可以用 `search_history` 按人/关键词/时间点翻回某一轮，同时看到摘要和原始消息。

### English summary

**Compressed memory (detail + summary)**: Full QQ transcripts remain the source of truth in `people/QQ<qq>.json`. Conversations are split into sessions; each closed session is summarized separately in first person with a dedicated compression API key and appended to `people/QQ<qq>.略.json` without rewriting old summaries. Context shows summaries for older sessions and raw recent detail, trimmed to configured message/token budgets. The `search_history` tool can retrieve a session by person, keyword, or timestamp and returns both its summary and original messages.

### 关键设计决策

1. **原文永远不删**：摘要只是附加的第二层；`people/QQ<qq>.json` 仍是完整原文。
2. **按会话轮次压缩，而不是按天**：一轮会话由相邻消息间隔切分（私聊 30 分钟、群聊 10 分钟）；一轮结束才压缩。
3. **只追加、不改写**：摘要以该轮第一条消息的 `at`（毫秒）为唯一键；已有摘要不覆盖，压缩失败不写占位摘要。
4. **第一人称**：摘要用「我」的口吻，一两句话，覆盖「谁说了什么、我答应/决定了什么」。
5. **两套 key**：对话走主 key，记忆压缩走 `MOLLY_COMPRESS_API_KEY`，压缩调用也计入费用统计。
6. **上下文按需分配**：当前对话优先给详细；其他活跃联系人给「摘要 + 最近详细」；很久没聊的只给摘要；工具模式另有一套预算。

---

## 1. 为什么替换旧版日摘要

旧版 `digests.py`（2026-11-21）是：

- 按「人 × 自然日」压缩；
- 只处理 24 小时前的消息；
- 每条 80–120 字，摘要按天存 `digests.json`；
- 上下文里挂最近 7 天摘要。

新方案（`memories.py`，2026-12-14 起）按「会话轮次」而不是自然日切，能保留一轮对话内部的因果顺序，也让「继续上一轮话题」更自然；同时配上 **摘要 + 最近原文** 的双层结构。

### 旧机制当前状态（重要）

- `digests.py` 仍留在代码里，`main.py` 也还 `import digests`，但：
  - `digest_loop()` 只是定义了，**启动流程没有启动它**；
  - `digests.for_prompt()` 没有被 `context.py` 调用（当前上下文使用的是 `memories`）；
  - `digests.json` 可能仍存在，但**不再影响当前上下文**。
- `memory.append_global()` 还在文件里，但自 2026-12-15 起 **不再写入 `_global.json`**；旧的全局时间线只是历史遗留文件。
- 因此，不要按旧交接文档里的「日摘要 / global 时间线」来理解现在的记忆。新系统以 `people/QQ<qq>.json` + `people/QQ<qq>.略.json` 为准。

---

## 2. 数据模型

### 2.1 详细原文

路径：`people/QQ<qq>.json`

每条消息大致包含：

```json
{
  "role": "user / assistant",
  "text": "消息正文",
  "at": 1765800000000,
  "time": "2026-12-14 18:35:00",
  "images": ["cache:..."],
  "messageId": "可选"
}
```

- `at` 是毫秒时间戳，用来排序和切会话。
- `time` 是可读文本，方便直接展示给模型。
- `images` 是图片引用；压缩时**不读取图片内容**（见 §8）。
- `memory.py` 负责这些原文读写；`people/` 里还有 `_global.json` 等历史文件，但不再作为新系统的核心数据。

### 2.2 压缩摘要

路径：`people/QQ<qq>.略.json`

```json
{
  "qq": "123456789",
  "sessions": [
    {
      "start": 1765800000000,
      "end": 1765803600000,
      "summary": "我向对方解释……，并答应……"
    }
  ]
}
```

- 每个文件对应一个人或一个群。
- `start` / `end` 是该轮首尾消息的毫秒时间戳。
- `summary` 是该轮摘要。
- 文件按 `start` 排序；`_append_summary` 发现同一 `start` 已有摘要就直接跳过，保证 **只追加、不改写**。
- 写入用 `path + ".tmp"` 再 `os.replace` 原子替换。
- 文件名固定为 `QQ<qq>.略.json`。`memory.iter_people()` 的正则只认 `QQ\d+\.json`，会自动忽略 `.略.json`，因此摘要文件不会被当成新联系人。
- `.略.json` 包含私人聊天摘要，**不要提交 Git**；`people/` 本身就在旧 `.gitignore` 里。

### 2.3 一轮会话怎么切

`memories.split_sessions(msgs, gap_ms)`：

- 相邻两条消息的 `at` 间隔 **大于** 阈值就切开；
- 私聊：`PRIVATE_GAP_SEC = 30 * 60` 秒；
- 群聊：`GROUP_GAP_SEC = 10 * 60` 秒；
- 是否群聊由 `config.GROUP_IDS` 判断。

示例（合成）：

```text
[10:00][10:05]  → 第 1 轮
[10:36][10:40]  → 第 2 轮（私聊间隔超过 30 分钟）
```

### 2.4 什么时候算「已结束」

`compress_closed()` 只压已经结束的轮：

- 如果该轮后面还有下一轮 → 已结束；
- 如果它是最后一轮，但最后一条消息距现在超过会话间隔 → 已结束；
- 最后一轮如果还在间隔内（可能还在聊）→ 跳过，保留原文。

这也是新消息可以继续追加到最后一轮的原因。

---

## 3. 压缩流程

### 3.1 调用入口

- `main.main()` 启动线程 `memories_loop`；
- 线程启动后先等 20 秒，然后每 120 秒执行一次；
- 每轮调用 `memories.compress_all(batch=15)`；
- `compress_all` 遍历所有联系人/群，对每个人调用 `compress_closed()`，总量最多 15 轮。

`compress_closed` 内部：

- 进程内 `threading.Lock`；
- Linux 上额外使用 `fcntl.flock` 锁 `.memories.lock`，避免多进程同时写摘要；
- Windows 本地没有 `fcntl`，只用进程内锁；
- 按会话从旧到新遍历，遇到已有摘要跳过，压缩成功才追加。

### 3.2 单轮压缩的输入

`_compress_session(qq, sess)`：

- 只取 `text` 字段；空文本跳过；
- `assistant` → `我：`；其他人 → `对方：`；
- 每条消息正文截到 **300 字符**；
- 整轮拼起来后截到 **4000 字符**（`COMPRESS_MAX_INPUT`）；
- 图片/语音/文件二进制内容不会进入压缩输入。

> 注意「截到 4000 字符」目前是取字符串前 4000 字符；特别长的一轮会保留开头、丢掉末段，见 §8。

### 3.3 压缩提示词

`_compress_session` 内置的 system prompt 要点：

- 「你是小肥鱼」；
- 记录里「我：」是自己，「对方：」/「群友：」是别人；
- 对主人的称呼是「主人」（是称呼，不是对方在叫她主人）；
- 用第一人称「我」，一两句话、不超过 80 字，概括这一轮；
- 没有对方回复（只有我）时，只写自己说了什么，**不许编对方的话**；
- 只写真实出现的内容，不许编造，不用「可能」「似乎」。

实际存储时对模型输出再做 `re.sub(r"\s+", " ", ...)` 并截到 **160 字符**（提示词的上限是 80，代码留了余量）。

### 3.4 调用与失败

- 使用 `llm.compress(system, prompt)`；
- 内部使用 `COMPRESS_API_KEY`、`COMPRESS_MODEL`（默认 `deepseek-flash`）；
- `llm.compress` 会把 `usage` 记录到 `cost.py`，所以压缩费用计入当日/累计费用；
- 如果 HTTP 出错、返回空文本、或者写文件失败：
  - 这一轮不会写入摘要；
  - 下一轮后台任务会再次尝试；
  - 不会改动已有摘要，也不会删除原文。
- 失败时目前没有单独的告警面板；只有 `_append_summary` 的 `[memories] save fail` 打印。可以后续加日志/指标。

### 3.5 数据大小

- 摘要文件只增不删；本轮没有自动清理旧摘要的逻辑；
- 上下文展示有行数上限，但文件本身会随会话数增长（见 §8）；
- `MAX_SUMMARY_LINES = 40` 只是展示上限，不是文件清理阈值。

---

## 4. 上下文如何呈现

### 4.1 当前私聊

`handle_message_event` 里：

1. `system = build_full_system(...)`；
2. `system` 中的 `_mem_summaries` 会生成一个「你和「{display}」更早的对话（压缩过的）」段；
3. 最近 100 条消息（`PRIVATE_DETAIL`）通过 `msgs` 作为对话历史传给模型；
4. 较早轮次通过 `split_display()` 进入摘要段，最近轮次进入消息历史。

摘要段标题和提示（`tips.py`）：

- 私人：`你和「{display}」更早的对话（压缩过的）`
- 群聊：`这个群更早的对话（压缩过的）`
- 提示大意：这些是压缩过的较早对话，原文还在，想细看可以 `search_history`；最近详细对话在消息记录里。

### 4.2 当前群聊

- 详细消息最多 `GROUP_CHAT_DETAIL = 200` 条；
- 另有 `GROUP_CHAT_TOKEN_CAP = 5000` 的粗略 token 上限；
- 摘要段用同一组参数生成；
- 群聊时 `with_others=False`，不会把其他人的私聊塞进来。

### 4.3 其他联系人（私聊上下文里的「别人那边」）

`memories.others_context(exclude_qq)`：

- **排除当前对话者**；
- **排除群聊**（2026-12-14 主人要求：私聊时不带群聊，她需要可以自己 `search_history`）；
- 排除 `我的电脑` / `我的手机` / `我的Pad` 等设备联系人；
- 最后一条消息在 2 天内（`ACTIVE_SECONDS = 2*86400`）：
  - 摘要 + 最近 `OTHER_ACTIVE_DETAIL = 60` 条详细；
  - 摘要最多 30 行；
- 超过 2 天：
  - **只给摘要**（最多 15 行）；
  - 不给详细。
- `context.py` 的 `_others` 会加「别人那边最近在说什么（是别人，不是现在这个人）」标题和提示。

### 4.4 工具/空档模式

`main.tool_system()`：

- 在普通 system 后追加「各聊天最近的记忆（压缩 + 详细）」段，数据来自 `memories.tool_context()`；
- 活跃用户（2 天内）：摘要 + 最多 60 条详细，摘要最多 25 行；
- 不活跃用户：只给摘要（最多 10 行）；
- 群聊：摘要 + 最多 100 条详细，总群聊块约 2500 token（`TOOL_GROUP_TOKEN_CAP`），摘要最多 40 行；
- 工具模式没有当前对话的「详细历史消息」数组，全部通过这段 system 注入。

### 4.5 参数一览

| 常量 | 值 | 含义 |
|---|---|---|
| `PRIVATE_GAP_SEC` | 30 分钟 | 私聊断轮间隔 |
| `GROUP_GAP_SEC` | 10 分钟 | 群聊断轮间隔 |
| `PRIVATE_DETAIL` | 100 条 | 当前私聊保留的详细消息条数 |
| `GROUP_CHAT_DETAIL` | 200 条 | 当前群聊保留详细消息条数 |
| `GROUP_CHAT_TOKEN_CAP` | 5000 | 当前群聊摘要+详细的大致 token 上限 |
| `OTHER_ACTIVE_DETAIL` | 60 条 | 别人那边活跃联系人的详细条数 |
| `TOOL_ACTIVE_DETAIL` | 60 条 | 工具模式活跃用户详细条数 |
| `TOOL_GROUP_DETAIL` | 100 条 | 工具模式群聊详细条数 |
| `TOOL_GROUP_TOKEN_CAP` | 2500 | 工具模式群聊 token 上限 |
| `ACTIVE_SECONDS` | 2 天 | 判断「活跃用户」的窗口 |
| `MAX_SUMMARY_LINES` | 40 | 摘要默认最多展示行数 |
| `DETAIL_CHARS` | 80 字符 | 详细消息渲染时的单条上限 |
| `COMPRESS_MAX_INPUT` | 4000 字符 | 一轮压缩输入上限 |

### 4.6 `split_display` / `_render` 的实际行为

- `split_display(qq, detail_n, token_cap=None)` 从最新一轮往前数，凑够 `detail_n` **条消息**（注意：参数按消息条数，不是轮数）；
- 早于这个窗口的轮次进入 `comp`（压缩区），窗口内进入 `det`（详细区）；
- 如果给了 `token_cap`：
  1. 从最旧的详细轮开始弹出；如果该轮已有摘要，放回压缩区；
  2. 仍超预算时，从最旧的压缩轮开始删掉；
  3. 仍超预算时，从最旧的详细轮开始逐条裁消息；
- 渲染格式：
  - 压缩区：`- <start> — <end>：<summary>`；
  - 摘要缺失的轮次显示「（这一轮还没压缩）」；
  - 详细区：`- [<time>] 我/对方/群友：<text[:80]>`；
  - 压缩区标题会注明总轮数和「这里只列最近 N 轮」。
- token 估算：`estimate_tokens` 用「字符数 × 0.6」；`_estimate_split` 还会给每条消息加固定开销（约 8 token）和 40 的基础开销。**这是估算，不是真实 tokenizer**。

> ⚠️ **代码注释与实现不一致**：`memories.py` 顶部注释写「详细不足限定条数时，把上一轮的『压缩』解开（改显示原文），直到够数」，但当前 `split_display` **没有**这段展开逻辑，详细不足时只会保留摘要，不会把旧摘要展开成原文。若要实现该行为，需要单独补代码并测试。

---

## 5. 与 `search_history` 的配合

`tools.py` 里的 `search_history` 不是单纯读原文，它复用同一个 `memories.sessions()`：

- `target="某人" + keyword="..."`：
  - 通过 `memories.resolve_target` 把称呼/备注/QQ/群号解析成 QQ；
  - 在会话轮里找包含 keyword 的轮；
  - 返回 `_render_search_block`：每轮先显示「概括：…」，再逐条显示原文；
- 只填 `time`（精确到分钟）：
  - 找到覆盖该时间点的会话；
  - 同样显示摘要 + 原文；
- 不填 `target` 时，`resolve_target` 会尝试匹配联系人名、QQ 备注、群名/群号；找不到则列可选目标。

`search_history` 的说明也已经写明「把那一轮的原文和压缩概括一起给你」。这意味着压缩摘要不是只为节省上下文，也可以作为检索时的导航标题。

---

## 6. 代码位置速查

| 文件 | 作用 |
|---|---|
| `memories.py` | 会话切分、摘要读写、压缩、渲染、`split_display`、`others_context`、`tool_context`、`resolve_target`、`stats` |
| `memory.py` | `people/QQ<qq>.json` 原文读写；`iter_people` 会忽略 `.略.json` 和 `_global.json`；`append_global` 目前不再被写入 |
| `context.py` | `_mem_summaries`（当前对话摘要）、`_others`（别人那边）、`_today_material` 也会排除群聊；`ContextBuilder` 控制整体顺序 |
| `main.py` | `handle_message_event` 用 `split_display` 取最近详细历史；`tool_system` 注入 `tool_context`；`memories_loop` 后台线程 |
| `tools.py` | `search_history` 使用 `memories.sessions` / `summaries_map` / `resolve_target` |
| `llm.py` | `compress()` 用独立 key 调用压缩模型；`check_action` 也复用压缩 key |
| `cost.py` | 压缩调用的 usage 会计入费用 |
| `tips.py` | 摘要标题、提示、`search_history` 说明 |
| `config.py` | `COMPRESS_API_KEY`、`COMPRESS_MODEL` 等 |

可用调试入口（服务器）：

```python
import memories
memories.stats()          # {"sessions": 总轮数, "compressed": 已有摘要轮数}
```

---

## 7. 与旧数据的迁移关系

- **不需要迁移**旧 `digests.json`：新系统不读它，摘要文件会随时间自动生成。
- 旧摘要 `digests.json` 可以保留为历史存档；如果确定不再使用，也可以从部署目录移走（注意先备份）。
- 旧的 `_global.json` 不再被写入；旧文件可保留，但新代码不依赖它。
- `.略.json` 文件是新建的；如果文件不存在，`_load_summary_file` 返回 `{}`，旧原文仍可显示为详细历史；后台压缩会慢慢补齐。
- 如果部署时漏传 `memories.py`，启动会在导入阶段失败；新增模块必须加入上传清单。
- 如果只更新代码、不更新 `people/` 数据，摘要会在服务器上自动生成；**不要用本地旧 `people/` 覆盖服务器数据**。

---

## 8. 已知问题 / 后续建议

1. **「详细不足时展开摘要」的注释未实现**（见 §4.6）。这是最容易造成预期差异的点。
2. **摘要文件只增不删**：没有按天数/条数清理；显示上限 40 行，但磁盘会持续增长。可考虑保留最近 N 轮摘要或按访问频率清理。
3. **长会话输入会被截断**：`body = "\n".join(lines)[:COMPRESS_MAX_INPUT]` 取前 4000 字符；超长轮次后面部分不参与摘要。若需要覆盖整轮，应分段压缩或改为保留尾段。
4. **压缩输入不含图片/语音**：只使用 `text`；如果图片/语音的文字描述没有被写进 `text`，摘要看不到它们。
5. **失败无告警**：压缩失败只影响该轮摘要，下一轮重试；目前没有健康面板指标，排查时看 `[memories] save fail` 和服务日志。
6. **其他联系人没有 token 上限**：`others_context` 和 `tool_context` 的用户部分没有像群聊那样的 token 裁剪，活跃联系人很多时上下文会变长（`context.py` 主人上下文已观察约 5.5 万字符）。后续应给用户侧也加总预算。
7. **旧 `digests.py` / `digest_loop` 成为死代码**：还在仓库里但不是当前路径；建议在 README 里标明 legacy，避免接手者误用。
8. **摘要不会改写**：模型一次压缩结果如果质量不好，旧摘要会一直保留（这是「旧概括绝不改」的直接后果）。需要修正时只能手工编辑 `.略.json` 或设计审核流程。
9. **多进程/并发的边界**：压缩有 `threading.Lock` + Linux `fcntl`；`memory.append` 本身没有跨进程文件锁，若将来有多个进程同时写同一 `people/QQ<qq>.json`，需要统一加锁。
10. **群聊/私聊判断依赖 `config.GROUP_IDS`**：如果新增群聊而没有加入配置，会被按私聊 30 分钟间隔切轮；新增群时要同步配置。

---

## 9. 验证记录

- 本次交接时做了本地只读验证：
  - 合成了 3 轮消息，`split_sessions` 正确按 30 分钟间隔切分；
  - `split_display(qq, detail_n=2)` 返回 2 轮压缩 + 最后 1 轮详细；
  - `detail_n=0` 时全部进入压缩区、无详细；
  - `split_display` 的 `token_cap` 裁剪分支本次只做了代码阅读，未单独构造测试。
- 生产环境中已确认上下文中出现「你和『…』更早的对话（压缩过的）」段（即 `_mem_summaries` 生效），`memories_loop` 在启动线程中运行。
- 本次没有修改压缩记忆的代码/数据；如需补自动化测试，建议覆盖：
  1. 30 分钟/10 分钟断轮边界；
  2. 最后一轮在间隔内不可压缩、间隔后压缩；
  3. 同名 `start` 不重复追加（幂等）；
  4. `token_cap` 裁剪时各分支；
  5. 缺失摘要时渲染「（这一轮还没压缩）」；
  6. 当前私聊、群聊、别人那边、工具模式四条注入路径；
  7. `search_history` 的 target/keyword/time 三种查询。

---

## 10. 建议

- 把这个文件放到 `docs/` 或并入旧版 `docs/HANDOVER.md` 的「记忆」章节；
- 把 `docs/HANDOVER.md` 里旧的「日摘要 / digests.py」描述改为 legacy；
- 在 README 的 memory highlights 里补一句：
  - **Detail + summary memory**: per-session first-person summaries, full transcripts retained, token-aware context selection, searchable history.

---

*文档生成于 2026-12-16，只覆盖压缩记忆（详略记忆）功能。*
