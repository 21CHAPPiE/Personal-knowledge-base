# 知识库上 HTTPS（本地服务器 + frp 转发）

目标：浏览器 → 公网中转机(frps) → frp 隧道 → 本地服务器上的 Caddy(解密) → 后端/前端。
TLS 在本地服务器终止，中转机只转发加密字节，看不到内容和 token。

```
iPhone/电脑 ──HTTPS──▶ 中转机:8443 (frps，只转发) ──frp(TLS)──▶ 本地 Caddy:8443 ──▶ 127.0.0.1:8000 后端
                                                                         └──▶ frontend/dist 静态文件
```

## 步骤（本地服务器按 Linux 写）

文中和 `deploy/` 下各文件里的 `<服务账户>`（运行服务的系统用户名）和 `<服务账户家目录>`（它的家目录，如 `/home/<服务账户>`）是占位符，部署时替换成实际值。仓库是公开的，所以不写真实用户名。

1. **DNS**：在域名解析里加一条 A 记录，`kb.你的域名` → 中转机公网 IP。
2. **装 Caddy**：按官方文档用系统包管理器安装（Debian/Ubuntu 为 apt），装完会以 `caddy` 用户常驻。
3. **申请证书**（root，一次性；之后自动续期）：
   ```bash
   export KB_DOMAIN=kb.你的域名 ACME_EMAIL=你的邮箱 DNS_API=dns_ali Ali_Key=... Ali_Secret=...
   bash deploy/https/issue_cert.sh
   ```
4. **前端构建**：`cd frontend && npm ci && npm run build`，把 `frontend/dist` 放到 Caddyfile 里的 `KB_FRONTEND_DIST` 路径（或改这个变量指向它）。以后前端有改动都要重新 build。
5. **后端只监听本机**：用 `deploy/systemd/kb-backend.service`（替换好 `<服务账户>`、`<服务账户家目录>` 后）`sudo cp` 到 `/etc/systemd/system/`，`sudo systemctl daemon-reload && sudo systemctl enable --now kb-backend`。确认 `ss -ltnp | grep 8000` 显示 `127.0.0.1:8000`。
6. **Caddy 配置**：
   ```bash
   sudo cp deploy/https/Caddyfile /etc/caddy/Caddyfile
   sudo systemctl edit caddy     # 加入下面三行后保存
   #   [Service]
   #   Environment=KB_DOMAIN=kb.你的域名
   #   Environment=KB_FRONTEND_DIST=/srv/pkb/app/frontend/dist
   sudo -u caddy KB_DOMAIN=kb.你的域名 caddy validate --config /etc/caddy/Caddyfile
   sudo systemctl restart caddy
   ```
7. **frp**：把 `frpc-kb-https.toml` 的内容追加到 `/etc/frp/frpc.toml`（root 所有，600，见 `docs/deploy-runbook.md` 第 9 节）并重启 frpc；中转机放行 TCP 8443（安全组 + 防火墙 + frps 的 allowPorts）。
8. **验证**：
   - `curl -I https://kb.你的域名:8443/health` 返回 200，且没有证书错误；
   - iPhone Safari 打开 `https://kb.你的域名:8443`，地址栏有锁；
   - **主屏幕图标要删掉重新添加**：新地址是新的来源，旧图标里的登录状态不会带过来；
   - 带 token 的书签改成新地址：`https://kb.你的域名:8443/?kb_token=...`。
9. **下线旧入口**：删除 frpc.toml 里暴露 Vite(5173) 或后端(8000) 的旧 proxy，重启 frpc，确认旧的 http 地址已打不开。

## 注意

- 为什么用 8443 而不是 443：DNS 验证不需要 80/443 端口；另外，如果中转机在中国大陆，未备案域名走 80/443 通常会被云厂商拦截，换非标准端口一般可以避开（不保证）。想用 443 就先做 ICP 备案。
- 证书续期：acme.sh 每天检查，快到期时自动续期并执行 `systemctl reload-or-restart caddy`。`crontab -l | grep acme` 可以看到这条任务。
- DNS API 的 key 只给"解析"权限，它会被保存在服务器上用于续期。
