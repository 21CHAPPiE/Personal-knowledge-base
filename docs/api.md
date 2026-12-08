# REST API 参考

后端基础地址默认 `http://127.0.0.1:8000`。除特别说明外，请求/响应均为 JSON（UTF-8）。
时间格式统一为 UTC `YYYY-MM-DDTHH:MM:SSZ`。

## 鉴权

设置了 `KB_API_TOKEN` 环境变量后，除 `/health`、`/api/skill/install.sh`、`/api/skill/install.ps1`
外所有请求（含 `/uploads/*` 静态文件）都必须带 `Authorization: Bearer <token>`，否则 401。
`OPTIONS` 预检请求不校验。未设置该变量时不校验（纯本地开发默认）。
这是公网暴露前的最低限度共享密钥保护，不是多用户账号系统。

可选请求头 `X-KB-Agent` / `X-KB-Machine`：调用方自报身份，只写进访问日志（见下文「访问日志」），
不参与鉴权、不做校验。MCP server 会带上（`KB_AGENT`，默认 `mcp`；`KB_MACHINE`，默认空）。

## 系统

- `GET /health` → `{"status":"ok","db":"ok","uploads":"ok","llm":"<provider>","stt":"<provider>"}`
  检查数据库可读、uploads 目录可写、当前 LLM/STT provider 名称（未配置时为 `noop`）。

## 项目 `/api/projects`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/projects?status=` | 项目列表（status 可选过滤：active/archived/done） |
| POST | `/api/projects` | 创建。body：`{"name": "…", "description": "…"}`；重名（忽略大小写）返回 409 |
| GET | `/api/projects/{id}` | 单个项目；404 若不存在 |
| PATCH | `/api/projects/{id}` | 更新。body 可含 `name` / `description` / `status` |
| DELETE | `/api/projects/{id}` | 删除项目；其下知识保留但 `project_id` 置空 |
| GET | `/api/projects/{id}/context` | 项目上下文：`{project, statistics, by_type, timeline(近30天), recent_items}` |
| POST | `/api/projects/{id}/context/append` | 追加进展（存为 `project_note`）。body：`{"content":"…","title":"…","source":"agent"}` → 201 返回新知识条目 |

## 知识 `/api/knowledge`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/knowledge?project_id=&type=&tag=&q=&limit=&offset=` | 列表；`q` 存在时走搜索（同 `/api/search` 语义） |
| GET | `/api/knowledge/recent?limit=` | 最近创建（默认 20，上限 100） |
| POST | `/api/knowledge` | **multipart/form-data** 创建。字段：`title`(1-200, 必填)、`content`(≤50000)、`type`(text/voice/screenshot/project_note, 默认 text)、`project_id`、`tags`(可重复)、`source`(默认 `manual`)、`file`(可选附件，与附件端点同样的扩展名白名单、魔数识别和 `KB_UPLOAD_MAX_BYTES` 上限，错误码同样是 400/413/415；先校验附件再写库，条目与附件同一事务提交，任何一步失败都不留下条目)。`project_id` 不存在返回 400。`type=voice` 带文件且正文为空、STT 已配置时自动转写。201 返回完整条目含 attachments |
| GET | `/api/knowledge/{id}` | 单条（含 attachments）；404 若不存在 |
| PATCH | `/api/knowledge/{id}` | JSON 更新：`title`/`content`/`type`/`project_id`/`tags`/`source`/`summary` 任意子集 |
| DELETE | `/api/knowledge/{id}` | 删除条目及其附件 |
| GET | `/api/knowledge/{id}/attachments` | 条目附件列表 |
| POST | `/api/knowledge/{id}/attachments` | multipart 追加附件（字段 `file`）；扩展名白名单 + 魔数 MIME 识别 + 大小上限（`KB_UPLOAD_MAX_BYTES`，默认 10MB，超限 413） |

## 附件

- `GET /api/attachments/{id}` → 附件元数据（含 `url`，形如 `/uploads/<stored_name>`）
- `DELETE /api/attachments/{id}`
- `GET /uploads/<stored_name>` → 原始字节（StaticFiles，路径穿越防护）

## 搜索 `/api/search`

- `GET /api/search?q=…&project_id=&type=&tag=&limit=&offset=`（`q` 必填，1-200 字符；`limit` 默认 20，上限 100）
- FTS5（bm25 排序，title 权重 5.0 / tags 2.0 / content 1.0）+ 中文短词 LIKE 回退合并去重；
  查询词经转义，`AND`/`OR`/`NEAR`/括号不会改变语义。

## 教训 `/api/lessons`

- `GET /api/lessons/match?signature=…&os=&machine=&stack=&project_id=&limit=`
  （`signature` 必填 1-500 字符；`stack` 逗号分隔可传多个；`limit` 默认 10，上限 50）

  只在带 `kind:lesson` tag 的条目里匹配，`signature` 走 FTS5 + 子串双路匹配。
  返回值是标准知识条目，额外带 `match_score`（整数）与 `match_reasons`（命中原因列表）。

  **排除规则**（命中即整条剔除，而不是降权——错误迁移的教训比没有教训更糟）：
  条目带 `not:os:<x>` 且请求 `os=<x>`；条目声明了 `os:` 且与请求的不符；
  条目是 `scope:machine` 且其 `machine:` tag 与请求的 `machine` 不同。

  **加权**：signature 命中 5 分（必要条件）、machine 命中 +3、stack 命中 +2、
  project_id 相同 +2、`scope:universal` +1。同分按 `updated_at` 倒序。

  匹配分两层：`【触发签名】` 逐行命中就**短路直接返回**（毫秒级，不调模型）；落空才走
  向量召回（bge-m3，宽松阈值只负责召回）→ 交叉编码器精排（bge-reranker-v2-m3），
  精排对每条教训的『标题+根因』和『标题+解法』两种表示分别打分取最高（不同问法需要
  不同的那一半），高于 `KB_RERANK_CUTOFF`（默认 -0.9）才返回。结果按
  『查询+环境+教训集指纹』缓存，加一条教训即让旧缓存自然失效。
  三层可独立降级：无重排序退回向量严阈值，无向量退回纯关键词，全无则仅关键词可用。

- `GET /api/lessons/status` → embedding 配置状态与已向量化条数
- `POST /api/lessons/reindex` → 为缺失或换过模型的教训回填向量

  教训的写入没有专用端点，就用 `POST /api/knowledge`（`type=project_note` + `kind:lesson` tag）。
  tag 规范与正文模板见 `docs/lessons-system-plan.md` 与 `skills/kb/SKILL.md`。

## 待审提案 `/api/proposals`

提案、审核标准都是普通知识条目，靠 tag 区分：待审提案带 `kind:proposal`，已决带
`kind:proposal-resolved`，审核标准条目带 `kind:review-rubric`（全库一条，正文分
`【判断标准】` 和 `【决策记录】` 两段）。提案由 `scripts/kb_maintenance.py` 生成，自己的 `about:logic-<id>-<id>…`
tag 记录它涉及哪些条目。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/proposals?limit=` | 待审提案列表（`limit` 默认 50），最新在前，返回知识条目（含 `content_preview`） |
| GET | `/api/proposals/rubric` | `{item, criteria, decisions}`：审核标准条目、【判断标准】正文、【决策记录】逐行列表。只读：还没有任何决策或 PUT 时条目不存在，返回 `{"item": null, "criteria": "", "decisions": []}`；条目在第一次决定或 PUT 时随该次写入一起创建 |
| PUT | `/api/proposals/rubric` | body `{"criteria": "…"}`，只替换【判断标准】段，【决策记录】不动；返回更新后的条目 |
| POST | `/api/proposals/rubric/synthesize` | 用 LLM 从已有决策归纳一版判断标准，返回 `{criteria, provider, decisions}`，**不保存**；LLM 未配置或可用决策少于 4 条时 `criteria` 为空串；provider 报错 502 |
| GET | `/api/proposals/{id}/items` | 提案涉及的条目（按 `about:logic-…` tag 实时读取）；404 若不存在 |
| POST | `/api/proposals/{id}/decide` | body `{"verdict": "approve"\|"dismiss", "note": "…", "by": "human"}`；`approve` 时给涉及的条目加上同一个 `about:` tag；提案改为 `kind:proposal-resolved` 并加 `decision:<verdict>`、`decided-by:<by>`；决策追加到【决策记录】。返回 `{proposal, linked_items}`；verdict 非法 422；目标不存在或不是待审提案 404；已决定过的再次决定 409（不改任何东西、不重复记录） |

## LLM `/api/llm`

- `GET /api/llm/status` → LLM/STT 配置状态
- `POST /api/llm/summarize` → body `{"knowledge_id": 1, "fallback": true}`；
  成功返回 `{summary, provider, ...}`；provider 报错且 `fallback=true` 时用无 LLM 摘要降级（`provider: "fallback"`）；`fallback=false` 报错时 502
- `POST /api/llm/suggest-tags` → body `{"knowledge_id": 1, "apply": false, "fallback": true}`；
  `apply=true` 时把推荐 tags 合并写回条目
- `POST /api/llm/logic-groups` → body `{"items": [{"id":1,"title":"...","excerpt":"..."}, ...], "context": "可选，如项目名"}`；
  返回 `{groups: [{item_ids:[...], shared_logic:"..."}], provider}`。按"底层逻辑/因果是否相通"给条目分组，
  不是按主题/共同实体分组；未配置 LLM 或条目数 < 2 时返回空 `groups`（不是错误）。只读，不写任何东西——
  `scripts/kb_maintenance.py --logic-groups` 是唯一调用方，把返回的组转成 `kind:proposal` 供人审核，
  自己从不据此合并/重写知识
- `POST /api/llm/abstract-patterns` → body 同 `logic-groups`（`{"items": [...], "context": "…"}`）；
  两步法的第一步，把每条抽象成去掉具体人名地名的结构模式，返回 `{patterns, provider}`；
  未配置 LLM 或 `items` 为空时 `patterns` 为空，provider 报错时额外带 `error`（不是 502）。只读
- `POST /api/llm/match-patterns` → body `{"patterns": [{"id":1,"pattern":"...","where":"可选"}, ...]}`；
  第二步，只比较第一步的模式标签、不看原文，返回 `{groups, provider}`；会参考审核标准的【判断标准】。
  未配置 LLM 或少于 2 条时 `groups` 为空，provider 报错时额外带 `error`。只读
- `POST /api/llm/discrimination` → body `{"statement":"…","claimed":[1,2],"candidates":[{"id":1,"text":"…"}, ...]}`；
  用 Rerank provider 给全部候选打分，检查一句描述是否真的挑得出它声称描述的条目：返回
  `{available: true, total, spread(最高分与中位数之差), claimed_ranks:[{id, rank}]}`；
  Rerank 未配置、输入为空或打分失败时返回 `{available: false}`。只检查"是否空泛"，不判断真假

## 统计

- `GET /api/stats` → `{today_count, total_items, total_projects, recent_items(10), updated_projects(5)}`；
  `today_count` 以本机时区零点为界

## 访问日志 `/api/audit`

- `GET /api/audit?limit=&agent=&writes_only=` → `{entries, note}`；`limit` 默认 200，`agent` 子串匹配（忽略大小写），
  `writes_only=true` 时排除 GET/HEAD/OPTIONS。最新在前，只看日志尾部 5000 行。
- 日志由 `app/audit.py` 的中间件写入 `data/access.jsonl`（每请求一行：`at/method/path/query/status/ms/agent/machine/ip`；
  超过 8MB 轮转为 `access.jsonl.1`）；`/health` 与 `/api/audit` 本身不记录；被鉴权拒绝的请求也会记录。
  `agent`/`machine` 来自自报的 `X-KB-Agent`/`X-KB-Machine` 头，未经验证：日志证明请求发生过，不证明调用者身份。

## Skill 分发 `/api/skill`

- `GET /api/skill/kb` → `skills/kb/SKILL.md` 原文（text/plain），需要 token（配置了的话）
- `GET /api/skill/install.sh` / `GET /api/skill/install.ps1` → `scripts/install_kb_skill.*` 原文，**不需要 token**
  （新机器装好之前还没有 token 可带）
- 文件在后端机器上读不到时 404

## 错误约定

- 400：参数语义错误（如 `project_id` 不存在、空文件）
- 401：设置了 `KB_API_TOKEN` 但请求缺少/错误的 `Authorization: Bearer <token>`
- 404：项目/条目/附件/提案不存在（`detail` 为字符串）
- 409：项目重名；提案已决定过
- 413：附件超限（`KB_UPLOAD_MAX_BYTES`）
- 415：附件扩展名不在白名单
- 422：FastAPI 参数校验（`detail` 为校验错误数组）；`decide` 的 verdict 非法
- 502：LLM provider 失败且 `fallback=false`（summarize/suggest-tags）；`rubric/synthesize` 的 provider 失败
