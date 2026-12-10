# CLAUDE.md — 个人知识库（Personal Knowledge Base）

给后续 agent 会话的项目指引。先读本文件，再按需读 `docs/architecture.md`（架构与数据流）、`docs/api.md`（完整 API 参考）和 `docs/claude-memory.md`（Claude 自身跨会话记忆系统的工作原理，`skills/kb/SKILL.md` 里"何时该写一条进展记录"的标准直接照搬自这套系统）。

## 项目目标

面向个人项目与日常知识持续积累的个人知识库 MVP，三类消费者：

1. **手机浏览器 / PWA**：随时录入文本、上传截图、录制并上传语音
2. **PC 浏览器**：浏览、全文搜索、管理项目与知识、查看项目上下文
3. **Coding Agent（Claude Code / Codex）**：通过 MCP 搜索知识、写入知识、获取/追加项目上下文

核心原则：**每条知识属于「日常知识」或某个具体 Project**；Qwen LLM 是可选增强（摘要 + tag 建议），不配置时系统完全可用；STT 是 adapter，未配置时语音正文留空不虚构；OCR/VLM 只留接口不假装。

## 架构

- **Backend**：Python 3.8.10 + FastAPI + SQLite（WAL，FTS5 全文搜索）。单进程单库，无 ORM、无 Redis、无 Celery。
- **Frontend**：Vue 3 + TypeScript + Vite，PWA（静态 manifest + 手写 service worker）。开发模式由 Vite 代理 `/api`、`/uploads`、`/health` 到 127.0.0.1:8000。
- **MCP**：`mcp/kb_mcp_server.py`，零第三方依赖的 stdio JSON-RPC 2.0（newline-delimited）server。只调 REST，不直连数据库（单一事实源）。
- **LLM/STT/Embedding/Rerank**：Provider 抽象（`backend/app/providers/`），env 驱动工厂，未配置时 Noop 降级（诚实的截断摘要 / 空 tags / None transcript / 教训检索退回纯关键词），绝不伪装。
- 详细数据流（手机录入、MCP、provider 选择）见 `docs/architecture.md`。

## 目录说明

```
backend/            FastAPI 应用
  app/api/          路由（projects/knowledge/attachments/search/lessons/proposals/llm/stats/audit/skill）
  app/audit.py      访问日志中间件（写 data/access.jsonl，纯 ASGI）
  app/db/           schema.sql + 连接/初始化（FTS5 external-content + 同步触发器）
  app/models/       pydantic schemas
  app/providers/    LLM/STT/Embedding/Rerank 抽象 + Qwen/OpenAI-compatible 实现 + Noop 降级 + 工厂
  app/services/     业务逻辑（project/knowledge/attachment/search/context/stats/lesson/review）
  tests/            pytest（每测试独立临时库；basetemp 固定在 backend/.testtmp/）
frontend/           Vue 3 + TS + Vite PWA（路由以 src/router/index.ts 为准：/ 首页、/knowledge 列表、
                    /knowledge/new 新建、/knowledge/:id 详情、/projects、/projects/:id、/search、
                    /graph 图谱、/review 待审、/audit 访问日志）
mcp/                kb_mcp_server.py（零依赖 MCP stdio server，8 个工具）
skills/kb/          SKILL.md（kb Skill 源文件；.claude/ 被 git 忽略，需复制到 .claude/skills/kb/ 或 ~/.claude/skills/kb/）
scripts/            dev.sh / dev.ps1           一键起前后端（开发模式，127.0.0.1:8000 + 5173；不加载任何 env 文件）
                    e2e_verify.py              真实 HTTP 端到端检查（需 backend 已启动；会写入测试数据）
                    install_kb_skill.sh / .ps1 新机器一条命令装 kb Skill 到 ~/.claude/skills/kb 并写 ~/.claude/kb-credentials
                    kb_shell_hook.sh           经 BASH_ENV 挂载，命令失败时查教训库并打印到 stderr
                    machine_id.py              输出 <hostname>/<uuid6> 机器标识（教训的 machine: tag）
                    kb_maintenance.py          夜间维护：补向量/摘要，合并/关联类改动写成 kind:proposal 待审；每次调用大模型不超过 --llm-budget（默认 30）
                    kb_export.py               全库导出 NDJSON + data/ 打包，--verify 回读校验
                    kb_unpack.py               把一条长知识拆成逐条论点
                    kb_book_extract.py         小说 epub 按章抽取事件（含动机/利害）
                    kb_book_extract_claims.py  非虚构 epub 按章抽取论点
                    kb_causality.py            给已抽取事件连因果边（kind:causality）
                    kb_relations.py            按共同事件给人物命名关系（kind:relations）
deploy/https/       Caddyfile                  本地 Caddy：终止 TLS，/api /uploads /health 反代 127.0.0.1:8000，其余托管 frontend/dist
                    issue_cert.sh              acme.sh DNS-01 申请 Let's Encrypt 证书并装好自动续期
                    frpc-kb-https.toml         追加到 frpc.toml 的 tcp 直通 proxy（8443）
                    README.md                  HTTPS 上线步骤
deploy/systemd/     唯一的服务定义；<服务账户>、<服务账户家目录> 为占位符，安装前替换
                    kb-backend.service         后端，只监听 127.0.0.1:8000，KB_DATA_DIR=/srv/pkb/data，EnvironmentFile=<服务账户家目录>/.kb_backend.env
                    kb-frontend.service        Vite 开发服务器，只监听 127.0.0.1:5173，仅供本机开发，不装到生产
                    kb-embed.service           llama-server bge-m3 向量服务（127.0.0.1:18090）
                    kb-rerank.service          llama-server bge-reranker-v2-m3 精排服务（127.0.0.1:18092）
                    kb-maintenance.service/.timer  每晚 03:17 跑 scripts/kb_maintenance.py
docs/               architecture.md、api.md、claude-memory.md、lessons-system-plan.md 等
data/               knowledge.db + uploads/ + access.jsonl（.gitignore，整体拷贝即迁移；未设 KB_DATA_DIR 时的默认位置，systemd 部署用 /srv/pkb/data）
```

## 核心数据模型

- **Project**：id, name(UNIQUE, 忽略大小写), description, status(active/archived/done), created_at, updated_at
- **KnowledgeItem**：id, project_id(可空=日常知识), type(text/voice/screenshot/project_note), title, content, source, tags(逗号串), summary, created_at, updated_at
- **Attachment**：id, knowledge_id, filename(原始名), mime_type(魔数识别), size_bytes, stored_name(uuid4().hex[:12]+'.'+扩展名), file_path(相对 uploads 的路径，当前等于 stored_name), created_at
- **knowledge_embeddings**：knowledge_id(PK, FK CASCADE), model, dim, vector, updated_at——教训的语义向量（目前只给 `kind:lesson` 条目算）
- **lesson_match_cache**：cache_key(PK), result_ids, created_at——教训匹配结果缓存；key 含教训集指纹，增改任何教训即让旧缓存自然失效
- **无迁移机制**：schema.sql 每次启动幂等执行，只能 `CREATE TABLE IF NOT EXISTS` 新增表，不能 ALTER 已有表。提案（`kind:proposal`）、审核标准（`kind:review-rubric`）、教训（`kind:lesson`）等都是带特定 tag 的普通知识条目；访问日志是 `data/access.jsonl` 文件，不是表
- FTS5 外部内容表 `knowledge_fts`（title/content/tags），AFTER INSERT/UPDATE/DELETE 触发器保持同步；查询按 bm25(title 5.0, content 1.0, tags 2.0) 排序，中文短词（2 字）走 LIKE 回退合并——unicode61 与 trigram 对 2 字中文都不可靠，这是实测结论。
- 时间：UTC `YYYY-MM-DDTHH:MM:SSZ` 字符串。

## 开发命令

```bash
# 后端（Python 3.8.10，backend/.venv）
cd backend && python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
# 前端
cd frontend && npm install && npm run dev   # http://127.0.0.1:5173
# 一键（任选其一）
scripts/dev.ps1   # Windows
scripts/dev.sh    # Linux/macOS
```

## 测试命令

```bash
cd backend && python -m pytest tests -q        # 后端全量（当前 136 项）
python scripts/e2e_verify.py                   # 真实 HTTP 端到端（backend 必须先启动）
cd frontend && npm run typecheck && npm run build
```

注意：Windows 下 pytest 默认 basetemp（%TEMP%\pytest-of-*）易被锁，conftest 已把 basetemp 固定到 `backend/.testtmp/`，直接跑 `python -m pytest tests -q` 即可。

## 环境变量

完整清单见 `.env.example`。backend 只读进程环境变量，**不读 .env 文件**：前台启动/`scripts/dev.*` 继承启动 shell 的环境（dev 脚本不加载任何文件）；systemd 单元用 `EnvironmentFile=~/.kb_backend.env`；`scripts/` 下直连模型的抽取脚本按「进程环境 → `~/.kb_backend.env` → `~/.claude/kb-credentials`」取值。

backend（`backend/app/config.py`、`app/services/lesson_service.py`）：

- `KB_DATA_DIR`：数据目录，默认 `<repo>/data`
- `KB_UPLOAD_MAX_BYTES`：附件上限（字节），默认 10485760
- `KB_API_TOKEN`：可选共享密钥，默认空=不校验；配置后除 `/health`、`/api/skill/install.sh`、`/api/skill/install.ps1` 外所有请求含 `/uploads/*` 都要带 `Authorization: Bearer <token>`；给公网暴露前的最低限度保护，不是多用户账号系统。backend 配了这个后，MCP server 也要配同一个值，否则 MCP 调用会 401
- `QWEN_BASE_URL` / `QWEN_API_KEY` / `QWEN_MODEL`：LLM（OpenAI-compatible，拼 `/chat/completions`），默认空；BASE_URL+MODEL 都有才启用
- `STT_BASE_URL` / `STT_API_KEY` / `STT_MODEL`：语音转写（`/audio/transcriptions`），默认空；BASE_URL+MODEL 都有才启用
- `KB_LLM_TIMEOUT`：外部模型调用超时秒数，默认 30（Rerank 用 2 倍）
- `EMBED_BASE_URL` / `EMBED_API_KEY` / `EMBED_MODEL`：教训向量召回（`/embeddings`），默认空；BASE_URL+MODEL 都有才启用
- `RERANK_BASE_URL` / `RERANK_API_KEY` / `RERANK_MODEL`：交叉编码器精排（`/rerank`，也用于 `/api/llm/discrimination`），默认空；有 BASE_URL 即启用
- `KB_RERANK_CUTOFF`：精排阈值，默认 -0.9
- 没有 `KB_HOST`/`KB_PORT`：监听地址只由 uvicorn 的 `--host`/`--port` 参数决定

MCP server（`mcp/kb_mcp_server.py`）：`KB_BASE_URL`（默认 http://127.0.0.1:8000）、`KB_API_TOKEN`（默认空）、`KB_AGENT`（X-KB-Agent 头，默认 `mcp`）、`KB_MACHINE`（X-KB-Machine 头，默认空）。

scripts：`KB_BASE_URL`/`KB_API_TOKEN`（`e2e_verify.py` 的 `KB_BASE_URL` 只读环境变量，`KB_API_TOKEN` 按 环境 → `~/.kb_backend.env` → `~/.claude/kb-credentials` 取）；抽取脚本另读 `QWEN_BASE_URL`/`QWEN_API_KEY`/`QWEN_MODEL`；`kb_shell_hook.sh` 读 `KB_HOOK`（`off` 关闭，默认 on）。

配置在**每次调用时读取**（Settings 工厂，无模块级单例），测试可直接 monkeypatch 环境变量。

## 编码规范

- Python 3.8.10：用 `Optional[X]`/`List[X]`，不用 `X | Y`，也不用 `list[str]`/`dict[str, int]` 这类内置泛型（3.9 才支持）；不用 match
- 每个请求一个 sqlite 连接（FastAPI 依赖注入），`PRAGMA foreign_keys=ON`，WAL
- 服务层返回 dict 由 API 层序列化；内部组合查询用 `*_rows`（原始 Row）避免双重序列化
- 附件：uuid4().hex[:12]+扩展名存储名、扩展名白名单、魔数识别 MIME、`resolve()`+前缀检查防穿越
- 前端：TypeScript 严格模式必须过（`npm run typecheck`）；API 封装在 `frontend/src/api/client.ts`
- 中文文件一律 UTF-8；Windows 控制台注意（MCP server 已强制 stdio UTF-8）
- FTS 查询词逐词双引号转义（`""` 转义），防止 `AND`/`OR`/`NEAR` 劫持语义
- tag 值里**不能含英文逗号**（tags 是逗号拼接存储的，含逗号会被静默拆成两个 tag）
- 教训（lessons）不新建表、不加 `type` 取值——`knowledge_items.type` 有 CHECK 约束且本项目无迁移机制，一律用 `kind:lesson` tag 标识，见 `docs/lessons-system-plan.md`

## 禁止事项

- 不引：Kubernetes / Redis / Celery / Kafka / Elasticsearch / 独立向量库 / 微服务 / RBAC / ORM（SQLAlchemy 等）/ 官方 `mcp` 包（要求 Python 3.10+，我们在 3.8.10）
- 不让 LLM 成为硬依赖：任何 LLM 路径必须有 Noop/fallback
- 不在仓库里放：API key、`data/`、`node_modules/`、`venv/`、`frontend/dist/`、`backend/.testtmp/`、`*.log`
- 不让 MCP 直连 DB：一切走 REST
- 不在 POST /api/knowledge 用 JSON body：它是 multipart（要支持文件），JSON 会 422
- 不删 `data/uploads/.gitkeep` 和 `data/.gitkeep`
- coding agent 不得读取、打印或提交 `.env`、`~/.kb_backend.env`、`~/.claude/kb-credentials` 的内容：需要凭证时在同一条 shell 命令里加载为变量直接使用（如 `. ~/.claude/kb-credentials && curl ...`），不要 cat/Read 这些文件，不要 echo 变量值；调接口时不要用 `curl -v`、`set -x` 等会把 `Authorization` 头打印出来的调试方式；首次配置优先让用户在自己的终端运行 `scripts/install_kb_skill.*` 输入，而不是在对话里报出 token

## 提交与推送约定

每次 `git push` 之前，按下面几步更新 README，然后和要推送的改动一起提交，可以单独作为一个提交：

1. 运行 `date '+%Y-%m-%d %H:%M %Z'`，用它的实际输出更新 README 开头的「最后更新」。时间不要手写。
2. 在 README「最近更新」的最上面加一条，格式是 `- <同一个时间>：<概况>`。
   - 一次 push 只加一条，涵盖这次 push 的全部提交。
   - 概况写一两句话，说清改了什么。
3. 「最近更新」只保留最近 5 条。多出来的最旧条目，移到 `CHANGELOG.md` 的最上面，整个文件按时间倒序排列。
4. 概况只写功能和文档层面的变化：
   - 不写服务器信息、账户名、IP，也不写入侵细节。
   - 安全相关的改动，只写「部署与安全加固」这类概括。

## MCP 使用方式

```bash
claude mcp add kb -- python D:/aaa_hydro/Personal-knowledge-base/mcp/kb_mcp_server.py
# 或 .mcp.json: {"mcpServers":{"kb":{"command":"python","args":["<path>/mcp/kb_mcp_server.py"]}}}
```

工具：`kb_search(query, project_id?, type?, limit?)`、`kb_get(id)`、`kb_add(title, content, type?, project_id?, tags?, source?)`、`kb_recent(limit?)`、`project_get_context(project)`、`project_append_context(project, content, title?)`、`kb_lesson_match(signature, os?, machine?, stack?, project?, limit?)`、`kb_lesson_add(title, signature, root_cause, resolution, scope, …)`。
`project` 参数可为项目名或数字 id。backend 必须先启动。

## 当前已完成（2026-12-07）

- 后端全部 API：项目 CRUD、知识 CRUD（含 multipart 附件）、FTS5+LIKE 中文搜索、项目上下文/追加、教训匹配（关键词 → 向量 → 精排）、提案审核与审核标准、访问日志、Skill 安装脚本分发、LLM 摘要/tag 建议/逻辑分组/模式抽象与匹配/区分度检查（含 fallback 与 502 语义）、stats、health
- 前端 PWA：Dashboard、知识列表/详情/新建（文本/截图/语音三模式）、项目列表/详情（含上下文视图与时间线）、搜索、图谱、待审、访问日志；`vue-tsc` 与 `vite build` 通过
- 返回导航修复：独立 PWA 下子页面有返回按钮；搜索页与知识列表保留筛选、结果和滚动位置；新建后与删除后不留多余历史
- HTTPS 部署文件：`deploy/https/`（acme.sh 自动续期证书 + Caddy 终止 TLS + frp tcp 直通；后端只监听本机的单元在 `deploy/systemd/`）
- MCP：8 工具，零依赖 stdio；真实子进程往返验证通过（含中文+tags、按名/按 id 解析项目）
- 测试：136 项后端 pytest 全过（2026-12-09 复核）；`scripts/e2e_verify.py` 13 项真实 HTTP 检查全过（2026-12-07 对临时数据目录的独立实例复核，未写正式库）
- 集成验证（真实启动）：/health、项目创建、知识写入、附件字节往返、中英文搜索、项目上下文、前端页面/代理/PWA 资源/SPA 路由均实测通过

## 当前待办

- [ ] 真实移动端走查：手机浏览器实际录一条语音 + 拍一张图（桌面已验证接口与页面）
- [ ] 配置真实 Qwen key 后验证 summarize/suggest-tags 真路径（当前验证了 fallback 与错误路径）
- [ ] 生产部署形态：部署文件已就绪（`deploy/https/`），待上线
- [ ] 语音/截图的 OCR/VLM 理解（接口已预留：providers 抽象 + 摘要字段）
- [ ] 数据备份/导出（当前：整体拷贝 data/ 目录）
- [ ] 删除验证数据：`data/` 里留有 e2e/MCP 验证产生的条目（E2E 集成项目等），介意的话删库重建即可
