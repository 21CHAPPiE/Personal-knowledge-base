#!/usr/bin/env bash
# 一次性运行：为知识库域名申请 Let's Encrypt 证书，并装好自动续期。
#
# 为什么不是自签证书：自签证书 iPhone/浏览器都不信任，每台设备都要手动安装并
# "完全信任"你的根证书——这等于让试点用户把"哪个网站是真的"的判定权交给你，
# 和"让人放心"正好相反。Let's Encrypt 免费、所有设备默认信任，续期同样是定时
# 脚本自动完成（acme.sh 安装时会自己加一条每天检查的 cron）。
#
# 用 DNS 验证（DNS-01）：不需要开放 80 端口，也不在乎服务挂在哪个端口，
# 正适合"本地服务器 + frp 转发"的结构。
#
# 用法（在运行 Caddy 的那台本地服务器上，root 执行）：
#   export KB_DOMAIN=kb.example.com
#   export ACME_EMAIL=you@example.com
#   export DNS_API=dns_ali            # 见下方对照表
#   export Ali_Key=xxx Ali_Secret=yyy # 对应 DNS 服务商的 API 凭据
#   bash issue_cert.sh
#
# DNS_API 对照（域名在哪家解析就用哪家）：
#   阿里云 dns_ali      -> Ali_Key / Ali_Secret
#   腾讯云 dns_tencent  -> Tencent_SecretId / Tencent_SecretKey
#   DNSPod dns_dp       -> DP_Id / DP_Key
#   Cloudflare dns_cf   -> CF_Token / CF_Zone_ID
# 凭据会被 acme.sh 存进 ~/.acme.sh/account.conf 供续期使用，所以请建一个
# 只有"DNS 解析"权限的子账号 key，不要用主账号 key。
set -euo pipefail

: "${KB_DOMAIN:?请先 export KB_DOMAIN，例如 kb.example.com}"
: "${ACME_EMAIL:?请先 export ACME_EMAIL}"
: "${DNS_API:?请先 export DNS_API，例如 dns_ali}"

CERT_DIR="${CERT_DIR:-/etc/pkb/tls}"
RELOAD_CMD="${RELOAD_CMD:-systemctl reload-or-restart caddy}"
ACME="$HOME/.acme.sh/acme.sh"

if [ ! -x "$ACME" ]; then
  echo "== 安装 acme.sh"
  # GitHub 不通时可改用 gitee 镜像：
  #   git clone https://gitee.com/neilpang/acme.sh.git && cd acme.sh && ./acme.sh --install -m "$ACME_EMAIL"
  curl -fsSL https://get.acme.sh | sh -s email="$ACME_EMAIL"
fi

# acme.sh 默认 CA 是 ZeroSSL，这里固定为 Let's Encrypt。
"$ACME" --set-default-ca --server letsencrypt

echo "== 申请证书：$KB_DOMAIN"
# 返回码 2 表示证书已存在且未到续期时间，不算失败。
"$ACME" --issue --dns "$DNS_API" -d "$KB_DOMAIN" --keylength ec-256 || [ $? -eq 2 ]

echo "== 安装证书到 $CERT_DIR（续期后自动复制并执行：$RELOAD_CMD）"
mkdir -p "$CERT_DIR"
"$ACME" --install-cert -d "$KB_DOMAIN" --ecc \
  --key-file       "$CERT_DIR/key.pem" \
  --fullchain-file "$CERT_DIR/fullchain.pem" \
  --reloadcmd      "$RELOAD_CMD"

chmod 600 "$CERT_DIR/key.pem"
if getent group caddy >/dev/null 2>&1; then
  # Caddy 以 caddy 用户运行时需要能读私钥
  chgrp caddy "$CERT_DIR" "$CERT_DIR/key.pem" "$CERT_DIR/fullchain.pem"
  chmod 750 "$CERT_DIR"; chmod 640 "$CERT_DIR/key.pem"
fi

echo "== 自动续期任务："
crontab -l 2>/dev/null | grep acme.sh || echo "（没找到 cron 条目，请检查 acme.sh 安装输出）"
echo "完成。证书：$CERT_DIR/fullchain.pem  私钥：$CERT_DIR/key.pem"
