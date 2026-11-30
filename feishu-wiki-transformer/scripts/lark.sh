#!/bin/sh
# 凭据包装：从 `claude mcp get lark-mcp` 读取 APP_ID / APP_SECRET（不回显、不落盘），
# 再调用 lark-wiki.js。
#
# 用法: ./lark.sh node-list --space <space_id>
#       ./lark.sh blocks --doc <doc_token>

DIR="$(cd "$(dirname "$0")" && pwd)"

cfg="$(claude mcp get lark-mcp 2>/dev/null)"
APP_ID="$(printf '%s\n' "$cfg" | sed -n 's/.*APP_ID=//p' | head -1 | tr -d '\r')"
APP_SECRET="$(printf '%s\n' "$cfg" | sed -n 's/.*APP_SECRET=//p' | head -1 | tr -d '\r')"

if [ -z "$APP_ID" ] || [ -z "$APP_SECRET" ]; then
  echo "未能从 claude mcp 配置读取凭据。可改为显式导出 LARK_APP_ID / LARK_APP_SECRET。" >&2
  exit 2
fi

LARK_APP_ID="$APP_ID" LARK_APP_SECRET="$APP_SECRET" exec node "$DIR/lark-wiki.js" "$@"
