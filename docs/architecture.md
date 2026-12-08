# 架构文档 — 个人知识库 (Personal Knowledge Base)

本文档定义系统边界、数据模型、API、以及关键数据流。它是实现与后续维护的依据。

## 1. 系统边界

本系统是**单用户个人知识库 MVP**，不是企业级平台。组件共六个（另有两个可选的本地模型服务，见表后）：

| 组件 | 技术 | 说明 |
|------|------|------|
| Backend | Python 3.8.10 + FastAPI | 唯一后端，提供 REST API；/health 健康检查 |
| Frontend | Vue 3 + TypeScript + Vite (PWA) | PC/手机浏览器使用；页面（以 `frontend/src/router/index.ts` 为准）：首页 `/`、知识列表 `/knowledge`、新建 `/knowledge/new`、详情 `/knowledge/:id`、项目 `/projects`、项目详情 `/projects/:id`、搜索 `/search`、图谱 `/graph`、待审 `/review`、访问日志 `/audit`；开发时由 vite dev 提供，生产用 `npm run build` 产物 |
| 数据库 | SQLite（单文件 data/knowledge.db，WAL 模式） | FTS5 全文索引（unicode61 + LIKE 回退，见 §6） |
| 附件目录 | data/uploads/ | 原图/音频等二进制，服务端生成安全文件名 |
| MCP Server | mcp/kb_mcp_server.py（零第三方依赖，Python stdio JSON-RPC） | 供 Claude Code / Codex 读写知识库 |
| LLM 接入 | Qwen（OpenAI-compatible API），Provider 抽象 | 未配置时系统完全可用，见 §7 |

可选的本地模型服务：教训检索用的 Embedding（`EMBED_*`，如 llama.cpp `--embeddings` 跑 bge-m3）和 Rerank（`RERANK_*`，如 llama.cpp `--reranking` 跑 bge-reranker-v2-m3），都是 OpenAI-compatible HTTP 服务，未配置时教训检索退回纯关键词。

明确**不引入**（除非代码现状依赖）：Kubernetes、Redis、Celery、Kafka、Elasticsearch、独立向量数据库、微服务、RBAC、消息队列、ORM（直接用 sqlite3）。

部署形态：单机 `backend` 监听 8000，`frontend` 开发时 5173 并代理 /api、/uploads、/health 到 backend。backend 本身不托管前端构建产物（`main.py` 只挂载 `/uploads`）。

公网访问**正在切换到 HTTPS**。旧入口：frp 把 Vite 开发服务器（5173）/ backend（8000）以明文 HTTP 暴露到公网（本机 `deploy/systemd/kb-frontend.service`、`kb-backend.service` 监听 `0.0.0.0`）。新方案（`deploy/https/`，文件已就绪、待上线）：

```
浏览器 ──HTTPS──▶ 中转机:8443 (frps，tcp 直通) ──frp──▶ 本地 Caddy:8443（终止 TLS）──▶ 127.0.0.1:8000 backend
                                                                         └──▶ frontend/dist 静态文件
```

- TLS 在本地服务器的 Caddy 终止，frp 用 `type = "tcp"` 原样转发加密字节，公网中转机看不到内容和 token。
- 证书由 `deploy/https/issue_cert.sh` 用 acme.sh 走 DNS-01 申请 Let's Encrypt，acme.sh 的每日 cron 自动续期并重载 Caddy。
- Caddy 把 `/api/*`、`/uploads/*`、`/health` 反代到 `127.0.0.1:8000`，其余路径托管 `npm run build` 产物（`try_files {path} /index.html` 支持 SPA 路由）；不再把 Vite 开发服务器暴露到公网。
- backend 由 `deploy/https/pkb-backend.service` 以 `--host 127.0.0.1` 启动，外部只能经 Caddy 访问。
- 具体步骤见 `deploy/https/README.md`。

## 2. 数据模型

```
projects            knowledge_items                attachments
  id PK               id PK                          id PK
  name UNIQUE         project_id FK -> projects.id    knowledge_id FK -> knowledge_items.id (CASCADE)
  description         type (text|voice|screenshot|   filename        原始文件名（元数据）
  status              project_note)                  stored_name     服务端安全文件名
  created_at          title                          mime_type
  updated_at          content                        file_path       相对 uploads 的路径
                      source                         size_bytes
                      tags (逗号分隔)                created_at
                      summary (LLM 生成，可空)
                      created_at
                      updated_at

knowledge_embeddings                         lesson_match_cache
  knowledge_id PK FK -> knowledge_items.id     cache_key PK   查询+环境+教训集指纹
               (CASCADE)                       result_ids     命中的条目 id
  model          生成向量的模型名               created_at
  dim            维度
  vector         向量
  updated_at

knowledge_fts (FTS5 external-content 表，映射 knowledge_items)
  通过 AFTER INSERT/UPDATE/DELETE 触发器与主表同步
```

- `knowledge_embeddings`：知识条目的语义向量，目前只给教训（`kind:lesson`）算；换模型后 `POST /api/lessons/reindex` 按 `model` 列回填。
- `lesson_match_cache`：教训匹配结果缓存。key 含教训集指纹，增改任何教训都让旧缓存自然不可达，不需要逐行失效。
- **无迁移机制**：`schema.sql` 在每次启动时幂等执行，只能用 `CREATE TABLE IF NOT EXISTS` 新增表；ALTER 已有表（包括 `knowledge_items.type` 的 CHECK 约束）需要迁移机制，本项目没有。所以新概念都用 tag 表达：教训 `kind:lesson`、待审提案 `kind:proposal` / `kind:proposal-resolved`、审核标准 `kind:review-rubric`、人物/事件/关系/因果 `kind:person` / `kind:event` / `kind:relations` / `kind:causality` 等，都是普通知识条目。
- 访问日志不是表：`app/audit.py` 追加写 `data/access.jsonl`（超过 8MB 轮转为 `.1`），避免请求记录淹没知识本身。

设计取舍：

- **tags 用逗号分隔字段**而非关联表：个人规模下足够，避免过度范式化；检索时 LIKE + 前后逗号匹配。
- **updated_at** 由服务端统一维护，任何 UPDATE 都会刷新。
- 时间戳统一存 UTC ISO-8601（`YYYY-MM-DDTHH:MM:SSZ`）。"今日新增"按服务端本地日期计算（单用户场景服务端即本机）。
- 知识 `source` 记录来源（manual / web / agent / voice / screenshot…），用于审计与过滤。
- `project_note` 类型 + `project_append_context` 端点构成项目时间线：MCP/前端追加的进展都是普通知识条目，天然获得全文索引与历史。

## 3. REST API（前缀 /api，另 /health 与 /uploads/*）

### 3.1 总览

| 方法 | 路径 | 用途 |
|------|------|------|
| GET | /health | 健康检查（含 db 可读、uploads 可写） |
| GET | /api/stats | Dashboard 数据：今日新增、累计、最近知识、最近更新项目 |
| GET | /api/projects | 列表（可选 status 过滤） |
| POST | /api/projects | 创建 {name, description?, status?} |
| GET | /api/projects/{id} | 详情 |
| PATCH | /api/projects/{id} | 更新 name/description/status |
| DELETE | /api/projects/{id} | 删除（知识条目 project_id 置空） |
| GET | /api/projects/{id}/context | 项目上下文：简介+统计+时间线+最近条目 |
| POST | /api/projects/{id}/context/append | 追加项目进展（type=project_note, source=agent） |
| GET | /api/knowledge | 列表（project_id/type/tag/q 过滤 + limit/offset） |
| POST | /api/knowledge | 创建（仅 multipart，可带 file 字段直接附附件；JSON 会 422） |
| GET | /api/knowledge/recent | 最近知识（limit），先于 /{id} 注册 |
| GET | /api/knowledge/{id} | 详情（含附件） |
| PATCH | /api/knowledge/{id} | JSON 更新 title/content/tags/project_id/type/source/summary |
| DELETE | /api/knowledge/{id} | 删除（附件级联删文件+行） |
| GET | /api/knowledge/{id}/attachments | 附件列表 |
| POST | /api/knowledge/{id}/attachments | 上传附件（multipart file，≤10MB） |
| GET | /api/attachments/{id} | 附件元数据（含 `url`）；原始字节走 `GET /uploads/<stored_name>` |
| DELETE | /api/attachments/{id} | 删附件 |
| GET | /uploads/{stored_name} | 附件原始字节（StaticFiles） |
| GET | /api/search?q=&project_id=&type=&tag=&limit=&offset= | 全文搜索（§6） |
| GET | /api/lessons/match | 教训匹配（signature + os/machine/stack/project_id 环境） |
| GET | /api/lessons/status | Embedding 配置状态与已向量化教训数 |
| POST | /api/lessons/reindex | 为缺向量或换过模型的教训回填向量 |
| GET | /api/proposals | 待审提案列表 |
| GET | /api/proposals/rubric | 审核标准（判断标准 + 决策记录） |
| PUT | /api/proposals/rubric | 替换判断标准段 |
| POST | /api/proposals/rubric/synthesize | 用 LLM 从决策记录归纳判断标准（只返回不保存） |
| GET | /api/proposals/{id}/items | 提案涉及的条目 |
| POST | /api/proposals/{id}/decide | 批准/驳回提案并记录决策 |
| GET | /api/llm/status | LLM/STT Provider 配置状态 |
| POST | /api/llm/summarize | 对单条知识生成摘要（未配置时回退截断） |
| POST | /api/llm/suggest-tags | 推荐 tags（未配置时回退空列表） |
| POST | /api/llm/logic-groups | 按底层逻辑给条目分组（只读） |
| POST | /api/llm/abstract-patterns | 两步法第一步：条目 → 去标识的结构模式（只读） |
| POST | /api/llm/match-patterns | 两步法第二步：按模式标签找跨上下文的同构组（只读） |
| POST | /api/llm/discrimination | 用 Rerank 检查一句描述是否真能挑出它声称的条目（只读） |
| GET | /api/audit | 访问日志（data/access.jsonl） |
| GET | /api/skill/kb | kb Skill 原文 |
| GET | /api/skill/install.sh | Linux/macOS 安装脚本（免 token） |
| GET | /api/skill/install.ps1 | Windows 安装脚本（免 token） |

### 3.2 统一约定

- 错误：HTTP 状态码 + `{"detail": "..."}`。400 参数错误、404 缺失记录、409 名称冲突、413 文件过大、415 类型不符。
- 写操作返回更新后的完整实体。
- 知识列表、最近、搜索支持 `limit`（默认 20，最大 100），列表与搜索另支持 `offset`；其余列表各有默认值（教训匹配 10/上限 50、提案 50、访问日志 200），项目列表不分页。完整参数见 `docs/api.md`。

## 4. 目录结构

```
Personal-knowledge-base/
├── backend/
│   ├── app/
│   │   ├── main.py            # create_app、鉴权中间件、路由注册、/health、/uploads 挂载
│   │   ├── config.py          # 环境变量读取（只读进程环境，每次调用重新读）
│   │   ├── audit.py           # 访问日志中间件（纯 ASGI，写 data/access.jsonl）
│   │   ├── utils.py           # tag 解析、UTC 时间等小工具
│   │   ├── api/               # FastAPI 路由（projects/knowledge/attachments/search/lessons/proposals/llm/stats/audit/skill）
│   │   ├── models/            # pydantic schema
│   │   ├── services/          # 业务逻辑（project/knowledge/attachment/search/context/stats/lesson/review）
│   │   ├── providers/         # LLM/STT（qwen.py）、Embedding/Rerank（embedding.py）抽象与实现、Noop、工厂
│   │   └── db/                # schema.sql、连接管理、初始化
│   ├── tests/                 # pytest（httpx ASGI 直连，无外部依赖）
│   └── requirements.txt
├── frontend/                  # Vue3+TS+Vite PWA（views: Dashboard/KnowledgeList/KnowledgeCreate/KnowledgeDetail/
│                              #   Projects/ProjectDetail/Search/KnowledgeGraph/Review/Audit）
├── mcp/kb_mcp_server.py       # 零依赖 MCP stdio server（8 个工具），调用 backend REST
├── skills/kb/SKILL.md         # kb Skill 源文件（经 GET /api/skill/kb 分发）
├── data/                      # knowledge.db + uploads/ + access.jsonl（.gitignore 管理，.gitkeep 保留目录）
├── scripts/
│   ├── dev.sh / dev.ps1               # 一键起前后端（开发模式，127.0.0.1:8000 + 5173；不加载 env 文件）
│   ├── e2e_verify.py                  # 对运行中的 backend 做真实 HTTP 端到端检查（会写入测试数据）
│   ├── install_kb_skill.sh / .ps1     # 新机器装 kb Skill 到 ~/.claude/skills/kb 并写 ~/.claude/kb-credentials
│   ├── kb_shell_hook.sh               # 经 BASH_ENV 挂载，命令失败时查教训库并打印到 stderr
│   ├── machine_id.py                  # 输出 <hostname>/<uuid6> 机器标识（教训的 machine: tag）
│   ├── kb_maintenance.py              # 夜间维护：补向量/摘要；合并、关联类改动写成 kind:proposal 待审
│   ├── kb_export.py                   # 全库导出 NDJSON + data/ 打包，--verify 回读校验
│   ├── kb_unpack.py                   # 把一条长知识拆成逐条论点
│   ├── kb_book_extract.py             # 小说 epub 按章抽取事件（含动机/利害）
│   ├── kb_book_extract_claims.py      # 非虚构 epub 按章抽取论点
│   ├── kb_causality.py                # 给已抽取的事件连因果边（kind:causality）
│   └── kb_relations.py                # 按共同事件给人物命名关系（kind:relations）
├── deploy/
│   ├── https/                         # HTTPS 方案（已就绪，待上线）
│   │   ├── Caddyfile                  # 本地 Caddy：终止 TLS，反代 /api /uploads /health，托管 frontend/dist
│   │   ├── issue_cert.sh              # acme.sh DNS-01 申请 Let's Encrypt 证书并装好自动续期
│   │   ├── frpc-kb-https.toml         # 追加到 frpc.toml 的 tcp 直通 proxy（8443）
│   │   ├── pkb-backend.service        # backend systemd 单元，只监听 127.0.0.1，EnvironmentFile=~/.kb_backend.env
│   │   └── README.md                  # 上线步骤
│   └── systemd/                       # 本机当前在用的旧单元（未纳入 git）
│       ├── kb-backend.service         # backend，监听 0.0.0.0:8000，EnvironmentFile=~/.kb_backend.env
│       ├── kb-frontend.service        # Vite 开发服务器，监听 0.0.0.0:5173
│       ├── kb-embed.service           # llama-server bge-m3 向量服务（127.0.0.1:18090）
│       ├── kb-rerank.service          # llama-server bge-reranker-v2-m3 精排服务（127.0.0.1:18092）
│       └── kb-maintenance.service/.timer  # 每晚 03:17 跑 scripts/kb_maintenance.py
├── docs/                      # architecture.md / api.md / claude-memory.md / lessons-system-plan.md 等
├── .env.example               # 环境变量清单（模板，不会被加载）
├── .gitignore
├── AGENTS.md
├── CLAUDE.md
└── README.md
```

## 5. 手机录入数据流

1. **文本**：PWA 快速录入页（标题/正文/Project/Tag）→ `POST /api/knowledge` → 入库并同步 FTS。
2. **截图**：`<input type=file accept="image/*" capture>` 或相册选择 → multipart 上传（file 字段与标题/正文同一次请求）→ 服务端校验（≤10MB、扩展名白名单、mime 嗅探）→ 存 `data/uploads/<uuid4 前 12 位>.<ext>`，写 attachments 行，知识 type=screenshot。
3. **语音**：MediaRecorder 录制 → 得到 webm/ogg blob → multipart 上传 → type=voice，原音频保存；若 STT Provider 已配置则调用转写并写入 content，未配置则 content 留空/占位说明，**不虚构转写**。
4. 原图/原始音频永远保留；LLM/OCR/VLM 结果只写 summary/content 字段，可重新生成。

## 6. 搜索数据流与策略

- 主引擎：SQLite FTS5（external-content 表 + 触发器同步），unicode61 分词，bm25 排序，支持标题/正文/tags 字段加权，支持 project_id、type、tag 过滤。
- CJK 回退：unicode61 对中文按连续字符整词分词，2 字中文词（如"数据"）FTS 无法命中。对每个查询词追加 `title LIKE / content LIKE` 子串匹配（个人数据量下成本可接受），与 FTS 结果去重合并，FTS 命中优先排序。
- 查询词转义：FTS 查询中每个词加双引号包裹并转义内部引号，防止 `AND/OR/NEAR` 被用户输入劫持；空词、纯标点词降级为 LIKE-only。
- 这是"无向量数据库的语义近似"：全文搜索不做 embedding，避免为语义搜索强加独立向量库（产品边界要求）。唯一用到向量的是教训匹配（`/api/lessons/match`）：向量存在 SQLite 的 `knowledge_embeddings` 表里、在进程内算余弦，由可选的外部 Embedding/Rerank 服务生成，同样没有独立向量库。

## 7. Qwen Provider 数据流

```
env: QWEN_* / STT_* / EMBED_* / RERANK_* / KB_LLM_TIMEOUT   （进程环境变量，不读 .env 文件，见 §9；禁止入库）
providers/base.py:  LLMProvider / STTProvider / EmbeddingProvider / RerankProvider 抽象与 Noop 实现
providers/qwen.py:  OpenAI-compatible POST {base}/chat/completions 与 {base}/audio/transcriptions，httpx 调用
providers/embedding.py: POST {base}/embeddings 与 {base}/rerank
providers/factory.py: 按 env 构造；未配置 → Noop 实现（摘要=截断正文，tags=[]，STT=None，教训检索退回关键词）
```

- API Key 只存在于 backend 进程环境，前端只调 `/api/llm/*`，不接触 Key。
- LLM 失败（网络/超时/非 200）→ 返回 502 或按端点语义回退 Noop 结果，**不阻塞**知识增删改查主流程。
- 图片理解/OCR：第一版只预留 `analyze_image` 接口位置，未配置时明确返回 "raw-only"，不伪装已实现 VLM。

## 8. MCP 数据流

```
Claude Code / Codex
   └─(stdio JSON-RPC)→ mcp/kb_mcp_server.py（零依赖 Python）
        └─(HTTP, KB_BASE_URL, 默认 http://127.0.0.1:8000)→ backend REST
```

工具（8 个，以 `mcp/kb_mcp_server.py` 的 `TOOLS` 为准）：`kb_search(query, project_id?, type?, limit?)`、`kb_get(id)`、`kb_add(title, content, type?, project_id?, tags?, source?)`、`kb_recent(limit?)`、`project_get_context(project)`（project 为名称或 id，返回渲染后的文本上下文）、`project_append_context(project, content, title?)`、`kb_lesson_match(signature, os?, machine?, stack?, project?, limit?)`、`kb_lesson_add(title, signature, root_cause, resolution, scope, machine?, os?, stack?, not_os?, not_applicable?, verified?, project?)`。

环境变量：`KB_BASE_URL`（默认 http://127.0.0.1:8000）、`KB_API_TOKEN`、`KB_AGENT` / `KB_MACHINE`（写进 `X-KB-Agent` / `X-KB-Machine` 头供访问日志使用）。

协议：stdio 换行分隔 JSON-RPC 2.0；实现 initialize / notifications/initialized / tools/list / tools/call / ping；日志只写 stderr；对未知方法返回 -32601。MCP server 不直连数据库——一切经 REST，保证单一事实来源。

## 9. 安全与工程约束

- 附件路径：`stored_name = uuid4().hex[:12] + '.' + ext`（扩展名白名单）；落盘前 `resolve()` 并校验仍在 uploads 根内，防路径遍历。
- 上传限制：默认 10MB/文件；原始文件名只做元数据展示（清洗控制字符），服务端文件名才是存储依据。
- SQLite：WAL（并发读）、`foreign_keys=ON`、每请求独立连接、`row_factory=Row`。
- 跨平台路径全部 `pathlib`/`os.path`，不硬编码分隔符；UTF-8 显式编码（含 Windows 控制台输出）。
- 密钥只存在于进程环境：`config.py` 只读环境变量，**不读 `.env` 文件**。前台启动和 `scripts/dev.sh` / `dev.ps1` 继承启动 shell 的环境（dev 脚本不加载任何文件，可先 `set -a; . ~/.kb_backend.env; set +a`）；systemd 单元（`deploy/https/pkb-backend.service`、本机 `deploy/systemd/kb-backend.service`）用 `EnvironmentFile=/home/time/.kb_backend.env`；`scripts/` 下直连模型的抽取脚本按「进程环境 → `~/.kb_backend.env` → `~/.claude/kb-credentials`」取值。`.env.example` 只是变量清单；`.env` 仍在 .gitignore 里，`~/.kb_backend.env` 在仓库外。

## 10. 测试策略

- Backend：pytest + FastAPI TestClient（httpx ASGI），覆盖 project CRUD、knowledge CRUD、search（FTS+LIKE 回退）、attachment（大小/扩展名/路径遍历）、project 关联、malformed request、missing record、LLM 未配置回退、MCP 工具与 REST 的映射。
- Frontend：`npm run build` 通过（vue-tsc 类型检查 + 产物生成）；核心交互在 STEP 8 手工/E2E 验证。
- MCP：`tests/test_mcp.py` 直接导入 `kb_mcp_server`，把它的 `http_request` 改接到 ASGI app 上测试 JSON-RPC 协议；tools/list 校验全部 8 个工具已注册，tools/call 覆盖原有 6 个工具（教训两个工具只校验注册，匹配行为由 `test_lessons.py` 走 REST 覆盖）。
- E2E：scripts/e2e_verify.py 串起 health→建项目→写知识→搜索→传附件→取上下文→MCP 调用，输出逐项 PASS/FAIL。
