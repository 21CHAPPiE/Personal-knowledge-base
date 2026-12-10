# 迁移手册：旧账户部署 → `<服务账户>` + 最新代码，并停用旧账户

这份手册把正在运行的旧部署迁到 `<服务账户>`：

- **旧部署**：服务以 `<旧账户>` 运行，代码和数据都在它的家目录里。
- **新部署**：
  - 代码用最新的 `origin/main`，放在 `/srv/pkb/app`
  - 数据放在 `/srv/pkb/data`
  - 服务单元用仓库里的 `deploy/systemd/`

迁移验证通过后，先锁定旧账户，稳定运行两周后再删除它。

正文里只用变量和占位符。本机的实际取值、凭证轮换清单和盘点结果都在 `docs/deploy-runbook.local.md`（下称 **local 文件**）。这个文件已经加进 `.gitignore`，不进仓库。执行前先打开它，对照着填第 0 节的变量。

**执行规则：**

- **按顺序逐步执行**，每步看完输出再走下一步。
- 标 **[sudo]** 的命令需要 root，执行前要先确认；其余命令以 `<服务账户>` 身份执行。
- **需要以 root 运行的脚本**，先 `sudo install -m 700 -o root -g root <脚本> /root/<脚本名>` 复制到 `/root`，再用 `sudo cat` 看过全文，最后才 `sudo bash /root/<脚本名>`。不要直接从 `/tmp` 或家目录以 root 运行脚本。
- **凭证文件不显示内容**：`.kb_backend.env`、`kb-credentials`、`frpc.toml` 一律不 cat、不 Read，也不 echo 其中的值。需要用到时，在同一条 shell 命令里加载使用；检查时只列变量名。调接口时不用 `curl -v`、`set -x`。
- **e2e 只在临时实例上跑**：`scripts/e2e_verify.py` 会写入测试项目和条目，不要对正式实例跑。
- **新部署只用 git 里的代码**：旧部署代码目录里不在 git 中的文件一律不复制，新部署里也不应出现任何 git 以外的文件（2.2 末尾有检查）。
- **旧账户家目录里的程序不复制**：来源和版本无从核对。程序一律在新账户下重新编译，或从官方渠道重新下载。
- **前端在 HTTPS 上线前不对外**：Vite 开发服务器（`kb-frontend.service`）不安装到生产环境。HTTPS 上线后由 Caddy 托管 `/srv/pkb/app/frontend/dist`。

## 0. 变量（每开一个新 shell 都先粘贴这一段）

```bash
OLD=<旧账户>                          # 旧部署的运行账户
OLD_HOME="$(getent passwd "$OLD" | cut -d: -f6)"
OLD_CODE=$OLD_HOME/Personal-knowledge-base
OLD_DATA=$OLD_CODE/data               # 以 1.3 的检查结果为准
NEW=<服务账户>
NEW_HOME=<服务账户家目录>
APP=/srv/pkb/app                      # 部署代码，属主 $NEW，755（Caddy 以后要读 frontend/dist）
DATA=/srv/pkb/data                    # 数据，属主 $NEW，700
BACKUP=/srv/pkb/backup                # 备份，属主 root，700
LAN_CIDR=<局域网网段>                  # 允许密码登录 SSH 的网段，如 192.168.x.0/24
ADMIN_IP=<你电脑的局域网 IP>            # 你添加公钥、做 SSH 验证用的那台电脑
FRPC_UNIT=<frpc 的单元名>              # 运行 frpc 的 systemd 单元（名字可能不叫 frpc）
FRPC_OLD_DIR=<旧 frpc 目录>            # 旧单元 ExecStart 里 frpc 所在目录
# 时间戳只在第一次生成，之后每次粘贴都从文件读回同一个值，回滚时才找得到备份
TS=$(cat $HOME/.pkb-migration-ts 2>/dev/null || date +%Y%m%d-%H%M | tee $HOME/.pkb-migration-ts)
STAGE=$NEW_HOME/pkb-units-$TS             # 渲染好的单元和验证用的临时文件放这里，不用 /tmp
```

## 1. 盘点（只读）

### 1.1 systemd 单元和 timer

```bash
grep -l "^User=$OLD" /etc/systemd/system/*.service
grep -l "$OLD_HOME" /etc/systemd/system/*.service /etc/systemd/system/*.timer
systemctl list-timers --all | grep -i kb
for u in kb-backend kb-frontend kb-embed kb-rerank kb-maintenance; do
  printf "%-15s %-9s %-9s " $u "$(systemctl is-active $u)" "$(systemctl is-enabled $u)"
  systemctl cat $u | grep -E '^ExecStart='
done
```

这次只迁知识库的单元。旧账户名下的其他服务、定时任务、桌面自动登录等，留到第 11 节统一盘点，由你决定每一项迁走还是不要。

### 1.2 旧账户的 crontab

```bash
sudo crontab -l -u $OLD                                 # [sudo]
grep -rn "$OLD_HOME\|kb_" /etc/cron.d /etc/crontab 2>/dev/null
```

逐条看：凡是**直接读写旧数据目录里文件**的任务（`$OLD_DATA` 下的 `knowledge.db`、`uploads/`、`access.jsonl`），都要记下来，第 5 节切换时一并改到新路径或停用。只通过 REST API 访问知识库的任务不用处理。

### 1.3 旧环境文件和数据目录

```bash
ls -l $OLD_HOME/.kb_backend.env $OLD_HOME/.claude/machine-id $OLD_HOME/.kb_maintenance_state.json
# 旧环境文件有没有设 KB_DATA_DIR（只打印这一个键，它是路径，不是凭证）：
sudo grep '^KB_DATA_DIR=' $OLD_HOME/.kb_backend.env    # [sudo]
```

- 最后一条如果没有输出，旧数据目录就是 `$OLD_CODE/data`；如果有输出，就把第 0 节的 `OLD_DATA` 改成它显示的路径。
- 记下条目数，第 6 节验证时用来对比：

```bash
python3 -c "import sqlite3; c=sqlite3.connect('file:$OLD_DATA/knowledge.db?mode=ro&immutable=1', uri=True); print(c.execute('select count(*) from knowledge_items').fetchone()[0])"
```

### 1.4 新账户这边已有什么

```bash
ls -ld $NEW_HOME/llama.cpp/build/bin/llama-server $NEW_HOME/bge-m3/bge-m3-FP16.gguf \
       $NEW_HOME/embed-models/bge-reranker-v2-m3-FP16.gguf
/usr/bin/python3 --version     # 期望 3.8.10
/usr/bin/node --version
df -h /srv
```

如果 llama-server 或模型文件缺失，**不要从旧账户家目录复制**：

- llama-server 在 `$NEW` 下从 llama.cpp 源码重新编译。
- 模型从上游重新下载，或者核对 sha256 与上游发布的一致后再用。

## 2. 准备新环境（不停机）

### 2.1 目录

```bash
sudo install -d -m 755 -o root -g root /srv/pkb                    # [sudo]
sudo install -d -m 755 -o $NEW -g $NEW $APP                        # [sudo]
sudo install -d -m 700 -o $NEW -g $NEW $DATA                       # [sudo]
sudo install -d -m 700 -o root -g root $BACKUP                     # [sudo]
stat -c '%a %U %n' /srv/pkb $APP $DATA; sudo stat -c '%a %U %n' $BACKUP   # [sudo]
```

### 2.2 代码、venv、前端构建、测试

```bash
GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone https://github.com/21CHAPPiE/Personal-knowledge-base $APP   # HTTPS 匿名，不带任何凭证
cd $APP && git log --oneline -1                            # 应为 origin/main 最新提交
/usr/bin/python3 -m venv $APP/backend/.venv
$APP/backend/.venv/bin/pip install -r $APP/backend/requirements.txt
cd $APP/frontend && npm ci && npm run build                # dist/ 留给 HTTPS 那一步由 Caddy 托管
cd $APP/backend && .venv/bin/python -m pytest tests -q     # 全过再继续
```

git 经需要认证的 HTTP 代理时如果报 `Proxy CONNECT aborted`，而 curl 经同一代理正常，就在 `git` 后面加 `-c http.proxyAuthMethod=basic`。

pip 如果因为 shell 里的 SOCKS 代理报 `socksio`/`Using SOCKS proxy` 之类的错，在命令前加 `env -u all_proxy -u ALL_PROXY` 再试。

**不要**从旧代码目录复制任何不在 git 里的文件，包括 `frontend/public/` 下的文件。

构建完确认新部署和 git 一致，没有 git 以外的文件混进来，尤其是 `public/`：

```bash
git -C $APP status --porcelain | grep . && echo "有 git 以外或被改动的文件，停下" || echo "工作区干净"
git -C $APP status --porcelain --ignored -- frontend/public | grep . && echo "public/ 有 git 以外的文件，停下" || echo "public/ 干净"
ls $APP/frontend/dist                                      # 只应有 index.html、assets/、manifest、sw.js、图标等构建产物
```

### 2.3 新的环境文件（从零写，不复制旧的）

按迁移的常规做法，换账户时轮换所有凭证：新文件从零写，不从旧账户复制。

- 所有密钥由你轮换后，在自己的终端里填写。具体清单见 local 文件。
- 协助执行的 agent 不读取、不打印这个文件。

先建一个空文件：

```bash
install -m 600 /dev/null $NEW_HOME/.kb_backend.env
```

然后用编辑器打开 `$NEW_HOME/.kb_backend.env`，按 `.env.example` 填入需要的变量。

- **不要写 `KB_DATA_DIR`**：systemd 里 `EnvironmentFile` 会覆盖单元里的 `KB_DATA_DIR=/srv/pkb/data`。
- `KB_API_TOKEN` 用新生成的随机值，比如在自己的终端里运行 `python3 -c "import secrets; print(secrets.token_hex(32))"`，再把结果粘进文件。

检查时只看变量名和权限：

```bash
sed -n 's/=.*//p' $NEW_HOME/.kb_backend.env               # 只列变量名
grep -c '^KB_DATA_DIR=' $NEW_HOME/.kb_backend.env         # 必须为 0
stat -c '%a %U' $NEW_HOME/.kb_backend.env                 # 期望 600 <服务账户>
```

### 2.4 kb-credentials、machine-id、维护状态

- **`kb-credentials`**：不从旧账户复制。新后端启动以后，你在自己的终端里运行 `bash $APP/scripts/install_kb_skill.sh`，输入地址 `http://127.0.0.1:8000` 和上一步的新 `KB_API_TOKEN`。脚本会写好 `$NEW_HOME/.claude/kb-credentials`，夜间维护也读这个文件。
- **`machine-id`**：它只是机器标识，不是凭证。沿用旧值，带 `machine:` 作用域的教训才能继续在这台机器上匹配。在这一步之前，不要以 `$NEW` 身份运行 `scripts/machine_id.py`：没有 `~/.claude/machine-id` 时，它会自动生成一个新的标识写进去。
- **`.kb_maintenance_state.json`**：这是夜间维护的增量状态，属于数据，照常复制。

```bash
mkdir -p $NEW_HOME/.claude
[ -e $NEW_HOME/.claude/machine-id ] && echo "已存在，先对比再决定" || \
  sudo install -m 600 -o $NEW -g $NEW $OLD_HOME/.claude/machine-id $NEW_HOME/.claude/machine-id          # [sudo]
[ -e $NEW_HOME/.kb_maintenance_state.json ] && cp -a $NEW_HOME/.kb_maintenance_state.json $NEW_HOME/.kb_maintenance_state.json.pre-migration
sudo install -m 644 -o $NEW -g $NEW $OLD_HOME/.kb_maintenance_state.json $NEW_HOME/.kb_maintenance_state.json   # [sudo]
```

## 3. 渲染服务单元（不停机，不需要 sudo）

要安装的是 `kb-backend`、`kb-embed`、`kb-rerank`、`kb-maintenance.service` 和 `kb-maintenance.timer`，全部以 `<服务账户>` 运行。**不安装 `kb-frontend.service`**：它只监听 127.0.0.1，仅供本机开发。

```bash
mkdir -p $STAGE
for f in kb-backend.service kb-embed.service kb-rerank.service kb-maintenance.service kb-maintenance.timer; do
  sed -e "s|<服务账户家目录>/Personal-knowledge-base|$APP|g" \
      -e "s|<服务账户家目录>|$NEW_HOME|g" \
      -e "s|<服务账户>|$NEW|g" "$APP/deploy/systemd/$f" > $STAGE/$f
done
grep -n '<服务' $STAGE/* && echo "还有没替换的占位符" || echo "占位符已全部替换"
grep -nE '^(User|WorkingDirectory|EnvironmentFile|Environment|ExecStart)=' $STAGE/*.service
systemd-analyze verify $STAGE/*.service $STAGE/*.timer 2>&1 | grep -E 'kb-' || echo "无语法问题"
```

确认以下几点：

- 后端是 `--host 127.0.0.1`，并且有 `Environment=KB_DATA_DIR=/srv/pkb/data`。
- 代码路径都指向 `$APP`。
- embed、rerank 的模型和程序路径都指向 `$NEW_HOME`。

## 4. 停机并备份

**停机时段要避开每天 03:17 的夜间维护**，比如不要在 02:45–03:45 之间开始。

旧的后端和 timer 如果已经停止并取消了开机自启，下面这些命令重复执行也没有副作用，照样跑一遍，确认状态。

```bash
# 先停用旧账户的夜间维护（停止并取消开机自启），确认新旧两个维护任务不会同时跑
sudo systemctl disable --now kb-maintenance.timer                 # [sudo]
sudo systemctl stop kb-maintenance.service                        # [sudo]
systemctl is-enabled kb-maintenance.timer; systemctl is-active kb-maintenance.timer kb-maintenance.service
# 期望 disabled / inactive / inactive

sudo systemctl disable --now kb-backend                           # [sudo]
systemctl is-enabled kb-backend; systemctl is-active kb-backend   # 期望 disabled / inactive
ls -la $OLD_DATA                                                  # 停服务后通常已没有 -wal/-shm；有也一起复制

sudo cp -a $OLD_DATA $BACKUP/$OLD-data-$TS                        # [sudo] 整个目录，含 -wal/-shm、uploads/、access.jsonl
sudo mkdir -p $BACKUP/units-$TS                                   # [sudo]
sudo cp -a /etc/systemd/system/kb-*.service /etc/systemd/system/kb-*.timer $BACKUP/units-$TS/   # [sudo] 回滚用
sudo ls -la $BACKUP/$OLD-data-$TS $BACKUP/units-$TS               # [sudo]
sudo python3 -c "import sqlite3; c=sqlite3.connect('file:$BACKUP/$OLD-data-$TS/knowledge.db?mode=ro', uri=True); print(c.execute('pragma integrity_check').fetchone()[0], c.execute('select count(*) from knowledge_items').fetchone()[0])"   # [sudo] 期望 ok 和 1.3 记下的条目数
```

本机没有装 `sqlite3` 命令行工具。服务已经停了，直接复制整个目录得到的就是一致的快照。

## 5. 切换

### 5.1 拷数据

```bash
sudo cp -a $OLD_DATA/. $DATA/                             # [sudo] 从旧目录复制，旧目录不动
sudo chown -R $NEW:$NEW $DATA && sudo chmod 700 $DATA     # [sudo]
ls -la $DATA
```

1.2 里记下的、直接读写旧数据目录的定时任务，在这一步改到 `$DATA` 或停用。

### 5.2 停用旧单元，安装并启用新单元

新旧单元同名，安装时会覆盖 `/etc/systemd/system/` 里的旧文件，旧文件已在第 4 节备份。embed 和 rerank 新旧单元用的是同一个端口，必须先停旧的。

```bash
sudo systemctl disable --now kb-frontend kb-embed kb-rerank kb-backend kb-maintenance.timer   # [sudo]
ss -ltn | grep -E ':(8000|5173|18090|18092)\b' || echo "端口已全部释放"
sudo install -m 644 $STAGE/kb-backend.service $STAGE/kb-embed.service $STAGE/kb-rerank.service \
     $STAGE/kb-maintenance.service $STAGE/kb-maintenance.timer /etc/systemd/system/          # [sudo]
sudo rm /etc/systemd/system/kb-frontend.service                                  # [sudo] 旧的 Vite 单元不再保留（备份在 $BACKUP/units-$TS）
sudo systemctl daemon-reload                                                     # [sudo]
sudo systemctl enable --now kb-embed kb-rerank                                   # [sudo]
sudo systemctl enable --now kb-backend                                           # [sudo]
date -u +%Y-%m-%dT%H:%M:%SZ | tee $HOME/.pkb-cutover-at                          # 记下切换时刻（UTC），回滚时用来判断有没有新写入
sudo systemctl enable --now kb-maintenance.timer                                 # [sudo]
systemctl show -p User --value kb-backend kb-embed kb-rerank kb-maintenance      # 全部应为 <服务账户>
```

然后按 2.4 运行安装脚本，写好新的 `kb-credentials`。

## 6. 验证

全部以 `<服务账户>` 执行。带 token 的请求都先在 shell 里加载凭证，不打印。

```bash
# 服务和端口
systemctl is-active kb-backend kb-embed kb-rerank kb-maintenance.timer
ss -ltn | grep -E ':(8000|5173|18090|18092)\b'          # 8000 应为 127.0.0.1:8000；5173 不应出现
journalctl -u kb-backend -n 30 --no-pager

# 健康检查（免 token）
curl -s --noproxy '*' http://127.0.0.1:8000/health      # status/db/uploads 均为 ok

# 条目数和 1.3 记下的一致
. ~/.claude/kb-credentials && curl -s --noproxy '*' -H "Authorization: Bearer $KB_API_TOKEN" \
  http://127.0.0.1:8000/api/stats | python3 -c 'import json,sys; print(json.load(sys.stdin)["total_items"])'

# 搜索，并打开第一条
. ~/.claude/kb-credentials && curl -s --noproxy '*' -G -H "Authorization: Bearer $KB_API_TOKEN" \
  --data-urlencode "q=知识库" http://127.0.0.1:8000/api/search \
  | python3 -c 'import json,sys; r=json.load(sys.stdin); print(len(r), r[0]["id"] if r else None)'

# embed 和 rerank
curl -s --noproxy '*' http://127.0.0.1:18090/health; echo
curl -s --noproxy '*' http://127.0.0.1:18092/health; echo
. ~/.claude/kb-credentials && curl -s --noproxy '*' -H "Authorization: Bearer $KB_API_TOKEN" \
  http://127.0.0.1:8000/api/lessons/status                # embedding.configured=true，embedded 与 lessons 数相近

# 夜间任务
systemctl list-timers kb-maintenance.timer --no-pager    # 下次触发时间正常
```

### 6.1 确认读写的是新数据目录

新建一条测试条目，确认新数据目录的 `knowledge.db` 或 `-wal` 修改时间变了、旧数据目录没变，然后删掉这条测试条目。

```bash
before() { stat -c '%Y %n' $DATA/knowledge.db* ; sudo stat -c '%Y %n' $OLD_DATA/knowledge.db* ; }   # [sudo] 读旧目录
before > $STAGE/mtime-before.txt; cat $STAGE/mtime-before.txt
sleep 2

. ~/.claude/kb-credentials && curl -s --noproxy '*' -H "Authorization: Bearer $KB_API_TOKEN" \
  --form-string "title=migration-check-$TS" --form-string "content=迁移验证，验证后删除" \
  http://127.0.0.1:8000/api/knowledge | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])'
# 记下输出的 id

before > $STAGE/mtime-after.txt; diff $STAGE/mtime-before.txt $STAGE/mtime-after.txt
# 期望：只有 $DATA 下的行变了（knowledge.db 或 knowledge.db-wal）；$OLD_DATA 下的行完全相同

. ~/.claude/kb-credentials && curl -s --noproxy '*' -X DELETE -H "Authorization: Bearer $KB_API_TOKEN" \
  http://127.0.0.1:8000/api/knowledge/<上面的 id> -o /dev/null -w '%{http_code}\n'      # 200
. ~/.claude/kb-credentials && curl -s --noproxy '*' -H "Authorization: Bearer $KB_API_TOKEN" \
  http://127.0.0.1:8000/api/knowledge/<上面的 id> -o /dev/null -w '%{http_code}\n'      # 404
```

第二天早上看一下 `journalctl -u kb-maintenance --since today`。

### 6.2 接入 OpenAI 兼容的大模型（可选）

大模型是可选增强，不配置时后端照常可用，只是退回 Noop：截断摘要、空 tag。

- 环境文件里写 `QWEN_BASE_URL`、`QWEN_MODEL`、`QWEN_API_KEY`，必要时加上 `KB_LLM_TIMEOUT`。由你自己填写，agent 不读取、不打印。
- 如果模型服务要走内网地址：
  - 在 `/etc/hosts` 里把它的域名指到内网 IP（[sudo]）。
  - 在环境文件里用 `NO_PROXY` 写上这个域名，保证直连、不走代理。后端的 HTTP 客户端会读代理环境变量。
- 改完重启后端（[sudo] `systemctl restart kb-backend`），再验证：

```bash
curl -s --noproxy '*' http://127.0.0.1:8000/health          # llm 应为 qwen，不再是 noop
. ~/.claude/kb-credentials && curl -s --noproxy '*' -H "Authorization: Bearer $KB_API_TOKEN" \
  http://127.0.0.1:8000/api/llm/status                     # configured=true
```

再按 6.1 的办法新建一条测试条目，对它调一次 `/api/llm/summarize`（`fallback=false`），应当返回 200，`fallback` 为 false。验证完删掉这条测试条目。

**模型服务是共用的，先算清楚夜间维护一次会调用多少次大模型，再启用 `kb-maintenance.timer`**：

- 每晚默认的增量运行，只处理上次运行之后有变动的条目。
- 补摘要：最多 20 次（`--summary-limit`）。
- 疑似重复：范围内每条带触发签名的教训，最多产生 4 个提议，每个提议 2 次调用（摘要、tag）。
- 路径失效：每个提议 2 次调用。
- `--full` 和 `--logic-groups` 都不在默认流程里，手动运行前单独估算。
- 不管哪种情况，一次运行向大模型发出的请求总数不超过 `--llm-budget`，默认 30。用完后，其余需要大模型的步骤留到下次。

## 7. 回滚

任何一步验证失败都可以回滚：把旧单元文件放回去，旧数据目录从第 4 节开始就没有动过。

回滚只是临时状态，有三个限制：

- 旧单元跑的是旧账户目录里的代码和旧环境文件，用的仍是轮换前的凭证。
- 回滚期间**不恢复 frp**，只在本机使用。
- 尽快排查后重新切换。

### 7.1 先停新单元

```bash
sudo systemctl disable --now kb-embed kb-rerank kb-backend kb-maintenance.timer                # [sudo]
systemctl is-active kb-backend                                                                  # 期望 inactive，后面才能复制出一致的数据
```

### 7.2 处理切换后的写入

**切换后新写入的数据只存在于 `$DATA`，旧目录里没有。** 先看切换以后有没有写入：

```bash
cat $HOME/.pkb-cutover-at                                    # 切换时刻（UTC）
python3 - "$DATA/access.jsonl" "$(cat $HOME/.pkb-cutover-at)" <<'PY'
import json, sys
path, since = sys.argv[1], sys.argv[2]
for line in open(path, encoding="utf-8"):
    try:
        r = json.loads(line)
    except ValueError:
        continue
    if r.get("at", "") >= since and r.get("method") in ("POST", "PUT", "PATCH", "DELETE"):
        print(r.get("at"), r.get("method"), r.get("path"), r.get("status"))
PY
```

除了 6.1 那条测试条目的新建和删除，如果还有别的写入，二选一：

- **保留这段写入**：把旧目录整体挪开留作备份，再用 `$DATA` 的完整副本替换它。不要在旧目录上直接覆盖，否则旧目录里残留的 `-wal`/`-shm` 会和新的 `knowledge.db` 混在一起。

  ```bash
  sudo mv $OLD_DATA $BACKUP/$OLD-data-before-rollback-$TS     # [sudo] 旧目录原样留作备份
  sudo cp -a $DATA $OLD_DATA                                  # [sudo] 完整复制新目录，含 -wal、uploads/、access.jsonl
  sudo chown -R $OLD:$OLD $OLD_DATA                         # [sudo] 改回旧账户属主
  sudo chmod --reference=$BACKUP/$OLD-data-before-rollback-$TS $OLD_DATA   # [sudo] 目录权限恢复原值
  sudo ls -la $OLD_DATA                                       # [sudo]
  ```

- **放弃这段写入**：直接进入 7.3。会丢失从 `~/.pkb-cutover-at` 记录的时刻，到 7.1 停掉新后端为止写入的全部内容，包括条目、附件和访问日志。`$DATA` 保持原样，事后还能手工找回。

### 7.3 放回旧单元

```bash
sudo install -m 644 $BACKUP/units-$TS/kb-backend.service $BACKUP/units-$TS/kb-embed.service \
     $BACKUP/units-$TS/kb-rerank.service $BACKUP/units-$TS/kb-maintenance.service \
     $BACKUP/units-$TS/kb-maintenance.timer /etc/systemd/system/                               # [sudo]
# 旧的后端单元监听 0.0.0.0，回滚时改成只监听本机：
sudo sed -i 's/--host 0\.0\.0\.0/--host 127.0.0.1/' /etc/systemd/system/kb-backend.service   # [sudo]
grep -n 'ExecStart=' /etc/systemd/system/kb-backend.service                                     # 必须是 --host 127.0.0.1
sudo systemctl daemon-reload                                                                    # [sudo]
sudo systemctl enable --now kb-embed kb-rerank kb-backend kb-maintenance.timer                 # [sudo]
systemctl show -p User --value kb-backend                                                       # 应为 <旧账户>
ss -ltn | grep -E ':8000\b'                                                                     # 应为 127.0.0.1:8000
curl -s --noproxy '*' http://127.0.0.1:8000/health
```

旧的 `kb-frontend`（Vite 开发服务器）**不放回去**，回滚后前端同样不对外。旧单元的环境文件里没有 `/srv/pkb/data`，所以回滚后会自然用回旧数据目录。

## 8. SSH 加固（恢复 frp 之前完成）

目标：

- **只有 `$LAN_CIDR` 允许密码登录**，其余来源一律只能用公钥。
- 经 frp 进来的连接来源是 127.0.0.1，**绝不能**放进允许密码登录的范围。
- 禁止 root 登录。
- `<服务账户>` 的 `authorized_keys` 只放你自己的公钥，root 不放任何公钥。

### 8.1 公钥

```bash
# 在你自己的电脑（$ADMIN_IP）上生成新密钥，趁局域网还能用密码登录时把公钥加给 <服务账户>：
#   ssh-keygen -t ed25519 -C "<你的标识>"
#   ssh-copy-id -i ~/.ssh/id_ed25519.pub <服务账户>@<服务器局域网 IP>
# 只用这一个公钥，不从旧账户或别处复制公钥过来。
# 回到服务器，先备份，再只保留你自己的那一把：
cp -a $NEW_HOME/.ssh/authorized_keys $NEW_HOME/.ssh/authorized_keys.bak-$TS
ssh-keygen -lf $NEW_HOME/.ssh/authorized_keys             # 列出指纹，确认哪一把是你刚加的
# 用编辑器删掉其他行，然后再看一次：
ssh-keygen -lf $NEW_HOME/.ssh/authorized_keys             # 只剩你自己的一把
ls -la $NEW_HOME/.ssh/authorized_keys2 2>&1               # 不应存在；存在就备份后清空

sudo ls -la /root/.ssh 2>&1                               # [sudo] 期望不存在，或其中没有 authorized_keys(2)
```

### 8.2 sshd 配置

`/etc/ssh/sshd_config` 第 13 行附近有 `Include /etc/ssh/sshd_config.d/*.conf`，放在这个目录里的配置先读到、优先生效。

```bash
sudo tee /etc/ssh/sshd_config.d/10-pkb-hardening.conf >/dev/null <<EOF    # [sudo]
PermitRootLogin no
PasswordAuthentication no
ChallengeResponseAuthentication no
KbdInteractiveAuthentication no
AuthorizedKeysFile .ssh/authorized_keys

# 只有局域网可以用密码。经 frp 进来的连接来源是 127.0.0.1，不在这个网段里；不要把 127.0.0.1 或 localhost 加进来
Match Address $LAN_CIDR
    PasswordAuthentication yes

# 结束上面的 Match，免得主配置里 Include 之后的设置被算进这个 Match
Match all
EOF
grep -n 'Match Address' /etc/ssh/sshd_config.d/10-pkb-hardening.conf   # 确认变量已展开成实际网段
sudo chmod 644 /etc/ssh/sshd_config.d/10-pkb-hardening.conf   # [sudo]
sudo sshd -t && echo "语法正确"                                 # [sudo] 有报错就停下，不要 reload

# 不连接，直接让 sshd 按来源算出生效值：
sudo sshd -T -C user=$NEW,host=x,addr=127.0.0.1 | grep -E '^(passwordauthentication|kbdinteractiveauthentication|challengeresponseauthentication|permitrootlogin) '   # [sudo] 期望全部 no
sudo sshd -T -C user=$NEW,host=x,addr=$ADMIN_IP  | grep -E '^(passwordauthentication|permitrootlogin) '   # [sudo] 期望 yes / no
sudo sshd -T -C user=root,host=x,addr=$ADMIN_IP  | grep -E '^permitrootlogin '                          # [sudo] 期望 no
```

### 8.3 生效与验证（保持当前会话不断开）

```bash
sudo systemctl reload ssh                                  # [sudo] reload 不会断开已有会话
```

**当前会话不要关**，另开连接验证：

1. 从你的电脑用公钥登录 `<服务账户>`：应当成功。
2. 从你的电脑强制用密码登录（`ssh -o PubkeyAuthentication=no <服务账户>@<服务器局域网 IP>`）：局域网内应当允许。
3. 在服务器上模拟经 frp 进来的连接（`ssh -o PubkeyAuthentication=no <服务账户>@127.0.0.1`）：应当直接返回 `Permission denied (publickey)`，不出现密码提示。
4. `ssh root@127.0.0.1`：应当被拒绝。

全部符合预期后，才可以关闭旧会话。任何一项不对，就在旧会话里删掉 `10-pkb-hardening.conf`、执行 `sshd -t` 后 reload，回到原状再排查。

## 9. frpc：配置移到 /etc/frp，只保留 SSH

前提：第 8 节已经完成并验证。**这一步之前 frp 一直保持停止。**

frpc 的程序和配置原来放在旧账户家目录里，旧账户删掉之后就没了，所以要移到 root 所有的位置：

- 程序：`/usr/local/bin/frpc`
  - 不复制旧目录里的程序，从 frp 的 GitHub Releases 重新下载。
  - 版本与中转机上的 frps 保持一致，并核对 Release 里给出的 sha256。
- 配置：`/etc/frp/frpc.toml`，root 所有，权限 600。
  - 和环境文件一样从零写，不复制旧文件。
  - 旧文件里的 `serverAddr`、`serverPort` 和 SSH 那条的 `remotePort`，由你自己看了之后填进新文件。

配置里**只保留 SSH 一条**。知识库原来的两条，以及其他所有转发规则（local 文件列出了本机的）一律不写进新文件。等 HTTPS 上线时再加 `deploy/https/frpc-kb-https.toml` 里的 8443。

**frp 的鉴权 token 也一起轮换**：

- 和其它凭证一样，迁移时换成新值，中转机上的 frps 同步修改。具体清单见 local 文件。
- 旧配置放在旧账户能读的位置，换账户后不再沿用。

轮换要同时改中转机上 frps 的配置，新 token 由你填，不经过 agent。

```bash
systemctl cat $FRPC_UNIT | grep ExecStart                  # 先确认单元名和旧路径
sudo install -d -m 700 -o root -g root /etc/frp            # [sudo]
# 下载、校验并解压到 $STAGE 后（只用官方 Release）：
sudo install -m 755 -o root -g root $STAGE/<解压目录>/frpc /usr/local/bin/frpc   # [sudo]
/usr/local/bin/frpc --version                              # 与 frps 版本一致
sudo install -m 600 -o root -g root /dev/null /etc/frp/frpc.toml                  # [sudo] 新建空文件
sudoedit /etc/frp/frpc.toml                                # [sudo] 按下面的模板填写
```

模板如下，尖括号里的值由你填：

```toml
serverAddr = "<中转机地址>"
serverPort = <frps 端口>
auth.method = "token"
auth.token = "<轮换后的 token>"

[[proxies]]
name = "ssh"
type = "tcp"
localIP = "127.0.0.1"
localPort = 22
remotePort = <SSH 的公网端口>
```

```bash
sudo grep -cE '^\s*\[\[proxies\]\]' /etc/frp/frpc.toml                                   # [sudo] 期望 1
sudo grep -nE '^\s*(name|type|localIP|localPort|remotePort)\s*=' /etc/frp/frpc.toml       # [sudo] 只看转发规则，不看鉴权行
sudo stat -c '%a %U %n' /etc/frp /etc/frp/frpc.toml                                      # [sudo] 期望 700 root / 600 root
sudo /usr/local/bin/frpc verify -c /etc/frp/frpc.toml                                     # [sudo]
sudo systemctl edit --full $FRPC_UNIT     # [sudo] User=root（或删掉 User= 行），ExecStart=/usr/local/bin/frpc -c /etc/frp/frpc.toml
systemctl cat $FRPC_UNIT | grep -nE '^(User|ExecStart)='                                  # 不再引用旧账户的任何路径
sudo systemctl daemon-reload && sudo systemctl enable --now $FRPC_UNIT                    # [sudo]
systemctl is-active $FRPC_UNIT; journalctl -u $FRPC_UNIT -n 20 --no-pager
```

- 验证：从外网经 frp 用公钥登录 SSH 成功，强制用密码登录（`-o PubkeyAuthentication=no`）直接被拒。
- 旧 frpc 目录里的 `frpc.toml` 及其 `.bak*` 副本都带鉴权信息，归档到 `$BACKUP` 后从原位置删除，这一步也是 [sudo]，删除时写完整文件名。

## 10. 锁定旧账户（第 6 节验证通过后立即做）

只锁密码挡不住公钥登录，所以要把下面几件事都做完：

```bash
sudo ls -la $OLD_HOME/.ssh/authorized_keys $OLD_HOME/.ssh/authorized_keys2 2>&1   # [sudo] 应为 0 字节或不存在；有内容就先备份到 $BACKUP 再清空
sudo chage -E 0 $OLD                          # [sudo] 账户过期：任何方式都无法登录
sudo usermod -s /usr/sbin/nologin $OLD        # [sudo]
sudo passwd -l $OLD                           # [sudo]
sudo loginctl disable-linger $OLD             # [sudo] 不再开机启动旧账户的 user manager
sudo chage -l $OLD | grep -i 'account expires'; getent passwd $OLD | cut -d: -f7; sudo passwd -S $OLD   # [sudo] 期望 已过期 / nologin / L
loginctl show-user $OLD -p Linger 2>&1             # 期望 Linger=no，或提示用户不存在/未登录
```

**桌面自动登录**：如果 `/etc/gdm3/custom.conf` 里 `AutomaticLogin=$OLD`，改为不自动登录，或者改为 `$NEW`：

```bash
grep -nE '^\s*AutomaticLogin(Enable)?=' /etc/gdm3/custom.conf
sudo cp -a /etc/gdm3/custom.conf $BACKUP/gdm3-custom.conf-$TS   # [sudo]
sudoedit /etc/gdm3/custom.conf                                   # [sudo] AutomaticLoginEnable=False，或 AutomaticLogin=<服务账户>
```

账户过期后，`$OLD` 的 crontab 会因为 PAM 账户检查失败而停止运行。仍需要的定时任务，按第 11 节的盘点迁到 `$NEW`。

锁定不会结束已经在运行的进程，也不会停掉以 `User=$OLD` 运行的 systemd 服务（systemd 启动服务不走登录检查）：

```bash
ps -u $OLD -o pid,lstart,args                     # 仍在运行的进程
grep -l "^User=$OLD" /etc/systemd/system/*.service | xargs -r -n1 basename | while read u; do
  printf "%-28s %-9s %s\n" $u "$(systemctl is-active $u)" "$(systemctl is-enabled $u)"; done
```

这些在第 11 节逐项决定。在决定之前，凡是 enabled 的，至少先 `sudo systemctl disable --now <单元名>`（[sudo]，写完整单元名）。

## 11. 删除旧账户（迁移稳定运行两周后才执行）

### 11.1 删除前盘点

把结果逐项列成"迁到 `<服务账户>` / 不要了"，由你来选。local 文件里有本机已知的条目清单，下面的命令用来查漏。

- 查找**不加 `-xdev`**，覆盖所有挂载的数据盘，只排除 `/proc` 和 `/sys`。
- local 文件里标为"不归旧账户管理"的目录（比如别人的数据），即使查出属于旧账户的文件，也只记录，清理时不动。

```bash
sudo find / \( -path /proc -o -path /sys -o -path "$OLD_HOME" \) -prune -o -user $OLD -print 2>/dev/null   # [sudo] 家目录以外属于旧账户的文件，含数据盘
sudo du -sh $OLD_HOME/* $OLD_HOME/.[!.]* 2>/dev/null | sort -h | tail -40         # [sudo] 家目录里的大项
ps -u $OLD -o pid,lstart,args                                                      # 旧账户名下仍在运行的进程
grep -l "^User=$OLD\|$OLD_HOME" /etc/systemd/system/*.service /etc/systemd/system/*.timer   # 以旧账户运行或引用其家目录的单元
systemctl list-timers --all --no-pager                                             # 所有 timer
sudo ls -la $OLD_HOME/.config/systemd/user 2>&1; loginctl show-user $OLD -p Linger 2>&1   # [sudo] 用户级单元、linger
sudo crontab -l -u $OLD                                                            # [sudo]
sudo grep -rn "$OLD_HOME" /etc/crontab /etc/cron.d /var/spool/cron /etc/rc.local /etc/systemd/system 2>/dev/null   # [sudo] 系统级任务里引用旧家目录的
sudo ls -la /etc/sudoers.d/; sudo grep -ln "$OLD" /etc/sudoers.d/* 2>/dev/null     # [sudo]
grep -nE '^\s*AutomaticLogin' /etc/gdm3/custom.conf
```

**优先看以 root 身份运行、却执行旧家目录里文件的任务**（root 的 crontab、`/etc/cron.d`、没有 `User=` 的单元）：旧账户能改写自己家目录里的文件，这类任务等于让旧账户能以 root 执行代码，是常见的提权路径。发现了就先停用，不必等两周。

### 11.2 只迁数据，不迁配置和凭证

- **迁**：研究产出和模型文件，按需复制给 `$NEW` 并改属主（`sudo cp -a … && sudo chown -R $NEW:$NEW …`）。`$NEW` 已经有的模型不再复制。
- **不迁**：dotfiles、各 agent 的安装目录、`.ssh`、`.claude`、`.codex`、`.grok`、`.pi`、`.netrc` 等一律不复制。需要的工具在 `$NEW` 下重新安装、重新登录。
- 仍需要的服务或定时任务，在 `$NEW` 下重新建，不沿用旧账户的配置文件。

### 11.3 顺序

1. 锁定（第 10 节，此时应已完成）。
2. 迁移后稳定运行两周。
3. 把要保留的数据归档给 `$NEW`，再按 11.1 的清单处理完每一项。
4. 删除前再做一次 `$OLD_HOME` 的整体归档（可选，放 `$BACKUP`，root 700）。
5. 删除账户：

```bash
ps -u $OLD -o pid,args                                            # 必须为空，有进程 userdel 会失败
sudo userdel -r $OLD                                              # [sudo] 删除账户和家目录
sudo find / \( -path /proc -o -path /sys \) -prune -o -nouser -print 2>/dev/null   # [sudo] 残留的无主文件，含数据盘；逐个确认后删除或改属主，local 文件里标为不动的目录跳过
sudo rm /etc/sudoers.d/<旧账户相关的条目文件名>                     # [sudo] 写完整文件名，不用通配符
sudo visudo -c                                                    # [sudo] 语法检查
```

## 12. 稳定后的待办

- [x] **系统补丁**：已开通 Ubuntu Pro（esm-infra、esm-apps），装好安全更新并重启。具体版本记在 local 文件。
- [ ] **定期更新**：
  - 每月至少一次 `sudo apt update && sudo apt upgrade`，有新内核就安排重启。
  - 用 `pro status` 确认 esm 仍然有效。
  - 确认 `unattended-upgrades` 开着：`systemctl is-enabled unattended-upgrades`，以及 `/etc/apt/apt.conf.d/20auto-upgrades` 里是 `1`。
  - NVIDIA 驱动单独安排，目前先不动。`unattended-upgrades` 可能顺带升级驱动包，如果不想这样，用 `sudo apt-mark hold` 锁定对应的包，并在这里记下锁了哪些。
- [ ] **`scripts/kb_export.py` 改为读 `KB_DATA_DIR`**：它现在把数据目录写死为仓库下的 `data/`，迁移后打包的不是 `/srv/pkb/data`。改好之前，不要依赖它做备份，备份用停服务后整体复制 `$DATA` 的方式。
- [ ] **Python 升级另行安排**：现在是系统自带的 3.8.10，已经停止维护。升级会牵动 venv、依赖和编码规范，单独计划，不和这次迁移混在一起。
- [ ] **HTTPS 上线**：Caddy 托管 `/srv/pkb/app/frontend/dist`，即 Caddy 的 `KB_FRONTEND_DIST`。同时在 `/etc/frp/frpc.toml` 里加上 8443 那条规则，步骤见 `deploy/https/README.md`。
- [ ] 旧单元的备份和旧数据目录至少保留两周，到第 11 节删除旧账户时再处理。

## 13. 提交本手册前

1. 确认 local 文件被忽略，而且没有被跟踪：

```bash
cd <仓库目录>
git check-ignore -v docs/deploy-runbook.local.md        # 应当输出 .gitignore 里对应的那一行
git ls-files docs/deploy-runbook.local.md                # 应当没有输出
```

2. 在设好第 0 节变量的 shell 里检查手册正文，下面每条都应当没有输出：

```bash
grep -nwF -e "$OLD" -e "$NEW" -e "$NEW_HOME" -e "$FRPC_OLD_DIR" -e "$ADMIN_IP" -e "${LAN_CIDR%/*}" docs/deploy-runbook.md
grep -nE '([0-9]{1,3}\.){3}[0-9]{1,3}' docs/deploy-runbook.md | grep -vE '127\.0\.0\.1|0\.0\.0\.0'
```

3. 第 0 节里应当只有占位符和 `/srv/pkb/...` 这类通用路径。push 另行决定。
