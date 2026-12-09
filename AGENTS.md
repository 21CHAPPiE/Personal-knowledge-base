# AGENTS.md

给 Codex 及其他读取 `AGENTS.md` 的 coding agent。Claude Code 读的是 `CLAUDE.md`
和 `skills/kb/SKILL.md`，内容等价，只是入口不同。

## 项目约定

动手改代码前先读 [`CLAUDE.md`](CLAUDE.md)——架构、编码规范、禁止事项都在那里。
几条最容易踩的：Python 3.8.10（不能用 `X | Y` 类型语法，也不能用 `list[str]` 这类内置泛型）、不引 ORM 和任何需要单独运行的
服务、tag 值里不能含英文逗号、`POST /api/knowledge` 是 multipart 不是 JSON。

## 禁止事项

完整清单见 [`CLAUDE.md`](CLAUDE.md)「禁止事项」，这里重复与凭证有关的一条：

- coding agent 不得读取、打印或提交 `.env`、`~/.kb_backend.env`、`~/.claude/kb-credentials`
  的内容：需要凭证时在同一条 shell 命令里加载为变量直接使用（如
  `. ~/.claude/kb-credentials && curl ...`），不要 cat/读取这些文件，不要 echo 变量值；调接口时
  不要用 `curl -v`、`set -x` 等会把 `Authorization` 头打印出来的调试方式；首次配置优先让用户在
  自己的终端运行 `scripts/install_kb_skill.*` 输入，而不是在对话里报出 token。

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

## 这个知识库怎么用

它是一个 REST API（完整参考见 [`docs/api.md`](docs/api.md)），有两种接入方式：

**方式一：MCP（推荐）。** `mcp/kb_mcp_server.py` 是零依赖的标准 stdio MCP server，
任何支持 MCP 的 agent 都能用。注册后可直接调用 8 个工具：`kb_search`、`kb_get`、
`kb_add`、`kb_recent`、`project_get_context`、`project_append_context`、
`kb_lesson_match`、`kb_lesson_add`。

需要两个环境变量：`KB_BASE_URL`（后端地址）和 `KB_API_TOKEN`（后端配了鉴权时必需，
否则所有请求 401）。

**Codex 一键接入 MCP。** 用户说"帮我把知识库接上"这类话时，走这个流程：

1. 先按方式二（下面）确认 `~/.claude/kb-credentials` 存在（不存在就请用户在终端跑安装脚本）。
2. 自己执行注册命令（`<repo>` 换成这个仓库的绝对路径）。凭证在同一条命令里从文件加载，
   不要把值抄进命令行：
   ```bash
   . ~/.claude/kb-credentials && codex mcp add kb --command python --args <repo>/mcp/kb_mcp_server.py \
     --env KB_BASE_URL="$KB_BASE_URL" ${KB_API_TOKEN:+--env KB_API_TOKEN="$KB_API_TOKEN"}
   ```
   `${KB_API_TOKEN:+...}` 让 token 为空时整段省略，不会传空字符串。
3. 明确告诉用户：**这一步注册完，工具要等下一次新会话才能真正调用**（跟 Claude Code
   的 Skill 一样，当前会话看不到刚注册的东西）。当前这一轮如果用户马上要用，先用
   方式二的 REST 调用把事情做完，MCP 留到下次会话验证。
4. 下次会话如果 `kb_search` 等工具已经出现在可用工具列表里，就是接入成功了；如果
   没有，回退到方式二并告诉用户注册可能失败了，需要人工检查。

`mcp/kb_mcp_server.py` 自身已经强制不查系统代理（不管 `http_proxy`/`all_proxy`
开没开都直连 `KB_BASE_URL`），所以工具调用不应该再被本机代理坑到。如果还是一直
超时/连不上 backend，但直接 `curl --noproxy '*' $KB_BASE_URL/health` 是通的，
说明问题出在别处（比如注册命令里的路径/端口写错了），不要再往代理方向排查。

**方式二：直接 curl 调 REST。** 不依赖 MCP 是否注册，做法和参数见
[`skills/kb/SKILL.md`](skills/kb/SKILL.md)——那份文档虽然是 Claude Code 的 skill 格式，
但正文就是纯粹的接口用法，对任何 agent 都适用，直接读即可。凭证在
`~/.claude/kb-credentials`（`KEY=VALUE` 格式，仓库外），每条命令开头用
`. ~/.claude/kb-credentials &&` 加载成变量再调 curl，不要把文件内容读进对话。文件不存在时，
先请用户在自己的终端跑安装脚本（`bash <(curl -fsSL <KB_BASE_URL>/api/skill/install.sh)`，
Windows 用 `irm <KB_BASE_URL>/api/skill/install.ps1 | iex`）输入；用户没法跑脚本时才在对话里问
并写进去。**绝不要把 token 写进仓库里的任何文件——这个仓库是 GitHub public 的。**

## 教训机制：动手前查，解决后写

这个知识库不只是笔记本，它记录已经踩过的坑，目的是同一个问题不解决第二遍。

**动手前**：做那些以前烧过时间的事情之前（跑不熟悉的命令、搭新服务或新框架、动
systemd/网络/权限/代理），先用即将执行的命令或预期报错去 `kb_lesson_match` 查一次。
**不是每个动作都查**——只在重复踩坑确实可能发生的地方查，否则开销大于收益。

**解决后**：非平凡的问题（花了不止一两轮才搞定）解决之后写一条教训。写之前先 match
一次，已有等价的就更新那条而不是写重复的。

教训的正文格式和 tag 规范见 `skills/kb/SKILL.md`，那里逐条讲了为什么每个字段都是承重的
（简单说：`【触发签名】`要短标记逐行写、逐字抄真实报错，因为检索是拿新报错去"包含"这些
标记；`【根因】`和`【解法】`会被分别打分，因为"这是什么错"和"怎么修"需要不同的那一半）。

## 命令失败时的自动兜底

`scripts/kb_shell_hook.sh` 通过 `BASH_ENV` 挂在 shell 层：任何命令返回非零时，它拿
命令文本去查一次知识库，命中就把教训打到 stderr——**不需要 agent 主动调用任何东西**，
提示会直接出现在你的命令输出里。装法是 `export BASH_ENV=~/.kb_shell_hook.sh`
（写进 `~/.profile` 和 `~/.bashrc`），`KB_HOOK=off` 可关闭。

它放在 shell 而不是某个 agent 的 hook 配置里，正是因为所有 agent 最终都通过 bash 执行
命令，绑定到某一家就只覆盖那一家。知识库不可达时它静默失败（2 秒超时），绝不阻塞干活。

注意它只能拿到**失败的命令文本**，拿不到 stderr（`trap ERR` 的限制），所以精度不如你
手动把报错原文喂给 `kb_lesson_match`。它是兜底，不是替代。

作用域选择是这套机制里最容易做错、代价也最大的一步：范围划窄了换个项目要重新踩一遍，
划宽了会被错误迁移到根本不成立的环境、制造新 bug。判断方法是问"换台机器还成立吗？换个
项目还成立吗？换个框架还成立吗？"，第一个"不成立"出现在哪一层就选上一层。
