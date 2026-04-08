#!/usr/bin/env bash
set -euo pipefail
echo "[proxdeploy] Installing nginx (if not already installed)."
if command -v nginx >/dev/null 2>&1; then
  echo "[proxdeploy] nginx already present."
else
  if command -v apt-get >/dev/null 2>&1; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y -qq nginx
  elif command -v dnf >/dev/null 2>&1; then
    dnf install -y nginx
  else
    echo "[proxdeploy] No supported package manager found." >&2
    exit 1
  fi
fi
systemctl enable nginx 2>/dev/null || true
systemctl restart nginx 2>/dev/null || nginx -s reload 2>/dev/null || true
echo "[proxdeploy] nginx installation step finished."
