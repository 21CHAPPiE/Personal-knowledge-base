# Personal Knowledge Base（个人知识库）

> 最后更新：2026-12-10 01:59 PST

面向个人项目与日常知识持续积累的云端个人知识库 MVP。

- **手机**（浏览器/PWA）：随时录入文本、上传截图、录制并上传语音
- **PC**（浏览器）：浏览、全文搜索、管理项目与知识、查看项目上下文；另有知识图谱（`/graph`）、待审队列（`/review`）、访问日志（`/audit`）三个页面
- **Coding Agent**（Claude Code / Codex）：通过 MCP，或仓库里的 `kb` Skill（`skills/kb/SKILL.md`，装到 Skill 目录后自动发现，无需注册，见下文），搜索知识、写入知识、获取/追加项目上下文、查/写踩坑教训
- **LLM 增强（可选）**：配置 Qwen（OpenAI-compatible API）后可生成摘要、推荐 tags；配置 Embedding/Rerank 后教训检索可走语义匹配；不配置时系统完全可用

技术栈：Python 3.8.10 + FastAPI + SQLite(FTS5) + 附件目录 / Vue 3 + TypeScript + Vite(PWA) / 零依赖 MCP server。
架构细节见 [docs/architecture.md](docs/architecture.md)，API 文档见 [docs/api.md](docs/api.md)，后续开发指引见 [CLAUDE.md](CLAUDE.md)。

## 最近更新

只保留最近 5 条，更早的见 [CHANGELOG.md](CHANGELOG.md)。

- 2026-12-10 01:59 PST：夜间维护脚本新增 `--llm-budget`，限制一次维护向大模型发出的请求数（默认 30）；模型返回空正文时改为按 LLM 错误处理，不再报 500；新增迁移手册 `docs/deploy-runbook.md`，按常规迁移做法编写（换账户时轮换所有凭证，新部署只用 git 里的代码），正文只用变量和占位符。
- 2026-12-09 02:20 PST：部署与安全加固：前端开发服务器单元改为只监听本机、仅供开发，生产环境的前端改由 HTTPS 反向代理托管构建产物，相关文档同步更新。新增提交与推送约定：每次推送更新本页的「最后更新」和「最近更新」，更早的记录移入 CHANGELOG.md。

## 快速开始（新机器）

要求：Python 3.8.10（当前实际运行版本，`backend/.venv` 基于系统 `/usr/bin/python3`）、Node 18+。

```bash
# 1. 后端
cd backend
pip install -r requirements.txt
# 可选：先 export QWEN_* 等变量（后端不读 .env 文件，见下文「环境变量」）
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
# 健康检查：curl http://127.0.0.1:8000/health

# 2. 前端（另一个终端）
cd frontend
npm install
npm run dev
# 打开 http://127.0.0.1:5173 （开发模式自动代理 /api 与 /uploads 到 8000）
# 生产构建：npm run build，产物在 frontend/dist
```

Windows 下也可用 `scripts/dev.ps1` 一键启动前后端，Linux/macOS 用 `scripts/dev.sh`。

数据默认落在 `data/`（`knowledge.db` + `uploads/` + 访问日志 `access.jsonl`），不进入 Git；`deploy/systemd/` 部署时由 `KB_DATA_DIR` 指到 `/srv/pkb/data`，与代码目录分开。

## 环境变量

后端（`backend/app/config.py`）**只读进程环境变量，不读任何 `.env` 文件**。
[`.env.example`](.env.example) 只是全部变量的清单（含用途和默认值），不会被自动加载。后端实际拿到变量的途径：

- **前台手动启动 / `scripts/dev.sh` / `scripts/dev.ps1`**：两个 dev 脚本不加载任何文件，后端继承启动它的那个
  shell 的环境变量。需要配置时先 export，或从 `~/.kb_backend.env` 一次性导入：
  ```bash
  set -a; . ~/.kb_backend.env; set +a   # 文件是每行 KEY=VALUE
  scripts/dev.sh
  ```
- **systemd 常驻**：`deploy/systemd/kb-backend.service` 用
  `EnvironmentFile=<服务账户家目录>/.kb_backend.env` 注入，格式同为每行 `KEY=VALUE`。
- **`scripts/` 下直连模型的抽取脚本**（`kb_unpack.py`、`kb_causality.py`、`kb_relations.py`、`kb_book_extract*.py`）
  按「进程环境 → `~/.kb_backend.env` → `~/.claude/kb-credentials`」的顺序自己取 `KB_*` 和 `QWEN_*`，
  所以它们和后端共用同一个 `~/.kb_backend.env`。

`~/.kb_backend.env` 在用户主目录、不在仓库里；里面的 key 不要复制进仓库。

## MCP 接入（Claude Code）

先确保 backend 已启动（默认 http://127.0.0.1:8000）。

```bash
claude mcp add kb -- python path/to/mcp/kb_mcp_server.py
```

或写入 `~/.claude.json` / 项目 `.mcp.json`：

```json
{
  "mcpServers": {
    "kb": {
      "command": "python",
      "args": ["D:/aaa_hydro/Personal-knowledge-base/mcp/kb_mcp_server.py"]
    }
  }
}
```

提供 8 个工具：`kb_search`、`kb_get`、`kb_add`、`kb_recent`、`project_get_context`、`project_append_context`、
`kb_lesson_match`、`kb_lesson_add`（以 `mcp/kb_mcp_server.py` 的 `TOOLS` 为准）。
`KB_BASE_URL` 环境变量可指定 backend 地址；backend 配了 `KB_API_TOKEN` 的话，MCP server 也要配同一个
`KB_API_TOKEN` 环境变量，否则请求会被 401 拒绝。

## Codex / 其他 agent 接入

`skills/kb/SKILL.md` 是 Claude Code 专有格式，**Codex 不认**——它读的是仓库根目录的
[`AGENTS.md`](AGENTS.md)，那份文件覆盖了同样的内容并指向具体接口文档。

跨 agent 更可靠的路子是 MCP：`mcp/kb_mcp_server.py` 是标准的 stdio JSON-RPC MCP server
（零第三方依赖），任何支持 MCP 的客户端都能注册使用，配置时给它 `KB_BASE_URL` 和
`KB_API_TOKEN` 两个环境变量即可。具体配置语法各家不同，以你所用版本的文档为准；
Codex CLI 的一键注册命令（`codex mcp add ...`）和完整流程见 [`AGENTS.md`](AGENTS.md)。

## 新机器一条命令接入（推荐，跨项目自动生效）

在**任何一台从没碰过这个项目的新机器**上，跑一条命令就够了——装完之后这台机器上任何项目
目录、任何时候新开的 Claude Code 会话都会自动发现 `kb` 这个 skill，不用再管：

```bash
# Linux / macOS（curl ... | bash 也可以；脚本从 /dev/tty 读输入，输入 token 时不回显）
bash <(curl -fsSL https://raw.githubusercontent.com/21CHAPPiE/Personal-knowledge-base/main/scripts/install_kb_skill.sh)
```

```powershell
# Windows PowerShell
irm https://raw.githubusercontent.com/21CHAPPiE/Personal-knowledge-base/main/scripts/install_kb_skill.ps1 | iex
```

会问你 `KB_BASE_URL`（这台机器要是跟知识库后端不是同一台，必须填公网地址）和
`KB_API_TOKEN`（没配置鉴权就留空），存进这台机器的 `~/.claude/kb-credentials`，以后这台机
器上所有项目共用，不会重复问。这一步是唯一躲不掉的手动动作——Skill 得是本机磁盘上真实存
在的文件，Claude Code 才能自动发现它，一台全新机器没法凭空知道要下载什么；跑完这一条命
令之后，往后就是真正意义上的"任何位置都自动"。

这个仓库是 public 的，上面两条命令直接可用。

**备用路径（不经 GitHub）**：这台机器连不上 GitHub，或者仓库将来改成私有（`raw.githubusercontent.com`
对私有仓库的匿名请求是 404）时，直接从你自己的后端拉这两个安装脚本——后端已经
把它们和 Skill 内容本身都通过 `GET /api/skill/*` 开放出来了，`install.sh`/`install.ps1`
这两个接口本身不需要 token，就是为了解决"还没装上就已经要认证"这个先有鸡还是先有蛋的
问题：

```bash
# Linux / macOS，把 <你的知识库地址> 换成 KB_BASE_URL 的实际值
bash <(curl -fsSL <你的知识库地址>/api/skill/install.sh)
```

```powershell
# Windows PowerShell
irm <你的知识库地址>/api/skill/install.ps1 | iex
```

这条路径全程不碰 GitHub。

下面是这条命令背后具体做了什么、以及不想用这条命令时的手动步骤：

## Skill 接入（Claude Code，自动发现，无需 MCP 注册）

仓库自带一个 Skill：[`skills/kb/SKILL.md`](skills/kb/SKILL.md)。Claude Code 只扫描
`.claude/skills/`（项目级）和 `~/.claude/skills/`（用户级），而 `.claude/` 在 `.gitignore` 里，
**新克隆的仓库里没有 `.claude/skills/kb/`**，要用就得自己从 `skills/kb/` 复制一份过去。
它跟 MCP 效果一样，都是直接调 REST API，只是不需要 `claude mcp add` 这一步。

**两种安装范围，按你要用的场景选：**

- **只在这个仓库自己的会话里用**：在仓库根目录装一份项目级 Skill（`.claude/` 被 git 忽略，
  这份副本不会被提交，`skills/kb/SKILL.md` 更新后需要重新复制）：
  ```bash
  mkdir -p .claude/skills/kb
  cp skills/kb/SKILL.md .claude/skills/kb/SKILL.md
  ```
  之后 Claude Code 在这个项目目录下启动新会话时会自动发现名为 `kb` 的 skill。
- **在别的项目里也要用**（比如你正在建的另一个项目，想让它的 Coding Agent 会话也能读写这
  同一个知识库）：项目级 Skill **只在这个仓库目录下生效，换一个项目目录不会被扫到**。要跨
  项目用，把同一份文件装到用户级全局目录：
  ```bash
  mkdir -p ~/.claude/skills/kb
  cp skills/kb/SKILL.md ~/.claude/skills/kb/SKILL.md
  ```
  装好之后，**任何**项目目录下新开的 Claude Code 会话都会自动发现 `kb` 这个 skill，不用在
  每个项目里重复放一份，也不用改那个项目自己的任何配置。

注意：skill 是在会话启动时扫描的，**已经打开的旧会话看不到新加的 skill，需要开一个新会话**才会出现在可用列表里——不管是项目级还是全局级都一样。

连接信息存在 `~/.claude/kb-credentials`（用户主目录下，**不在仓库里**——这个仓库是 public 的，
任何密钥都不能提交进来），这台机器上所有项目共用。首次配置优先在**你自己的终端**里跑上面的
安装脚本输入 `KB_BASE_URL` 和 `KB_API_TOKEN`，这样 token 不会出现在对话里；skill 发现这个文件不存在时
也会先请你这么做，只有你没法跑脚本时才在对话里问。agent 使用时在 shell 里加载这个文件，不会把
内容读进对话或打印出来。

## 部署（HTTPS）

**当前状态：正在切换到 HTTPS。** 旧入口是 frp 把 Vite 开发服务器（5173）/ 后端（8000）以明文 HTTP
暴露到公网（迁移前在跑的旧单元里，Vite 和后端都监听 `0.0.0.0`）；
新方案的部署文件已在 [`deploy/https/`](deploy/https/README.md)，待上线。

新方案的结构：

```
浏览器 ──HTTPS──▶ 中转机:8443 (frps，tcp 直通) ──frp──▶ 本地 Caddy:8443（终止 TLS）──▶ 127.0.0.1:8000 后端
                                                                         └──▶ frontend/dist 静态文件
```

- **TLS 在本地服务器终止**：frp 用 `type = "tcp"` 原样转发加密字节，公网中转机看不到内容和 token。
- **证书**：`deploy/https/issue_cert.sh` 用 acme.sh 通过 DNS-01 申请 Let's Encrypt 证书（不需要开 80 端口），
  acme.sh 自带的每日 cron 自动续期并 `systemctl reload-or-restart caddy`。
- **前端用 build 产物**：`cd frontend && npm ci && npm run build`，Caddy 直接托管 `frontend/dist`，
  不再把 Vite 开发服务器暴露到公网；前端有改动要重新 build。
- **后端只监听本机**：`deploy/systemd/kb-backend.service` 以 `--host 127.0.0.1` 启动，外部只能经 Caddy（或本机 Vite 代理）访问。
- **数据与代码分开**：后端单元固定 `KB_DATA_DIR=/srv/pkb/data`，不放在仓库的 `data/` 下（`.kb_backend.env` 里不要再设 `KB_DATA_DIR`，systemd 中它会覆盖单元里的值）。
- **服务定义只有一份**：`deploy/systemd/` 下 6 个单元（后端、Vite、embed、rerank、夜间维护及其 timer），其中 `<服务账户>`、
  `<服务账户家目录>` 是占位符，安装前替换。Vite 单元只监听 127.0.0.1、仅供本机开发，不装到生产；HTTPS 上线前前端不对外。
- 用 8443 而不是 443 的原因、iPhone 主屏幕图标要重新添加、上线后下线旧的 5173/8000 入口等步骤，
  见 [`deploy/https/README.md`](deploy/https/README.md)。

## 测试

```bash
cd backend
python -m pytest tests -q
```

端到端验证（backend 需已启动）：

```bash
python scripts/e2e_verify.py
```

## 目录结构

见 [CLAUDE.md](CLAUDE.md)。

## 边界（第一版刻意不做的事）

不引入 Kubernetes / Redis / Celery / Kafka / Elasticsearch / 独立向量库 / 微服务 / RBAC / ORM；
单用户、SQLite 单文件、数据可整体迁移（拷贝 data/ 目录）。认证是可选的共享密钥（`KB_API_TOKEN`），
不是多用户账号系统——公网暴露前建议配置，纯本地用不配也行。
