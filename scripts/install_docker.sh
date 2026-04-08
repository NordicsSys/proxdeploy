#!/usr/bin/env bash
set -euo pipefail
echo "[proxdeploy] Installing Docker (distribution-agnostic stub)."
if command -v docker >/dev/null 2>&1; then
  echo "[proxdeploy] Docker already present: $(docker --version)"
  exit 0
fi
if command -v apt-get >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq ca-certificates curl
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL "https://download.docker.com/linux/$(. /etc/os-release && echo "${ID}")/gpg" -o /etc/apt/keyrings/docker.asc 2>/dev/null || true
  echo "[proxdeploy] For production, pin Docker repo per official docs for your distro."
  apt-get install -y -qq docker.io || true
elif command -v dnf >/dev/null 2>&1; then
  dnf install -y docker || true
else
  echo "[proxdeploy] No supported package manager found; install Docker manually." >&2
  exit 1
fi
if command -v docker >/dev/null 2>&1; then
  echo "[proxdeploy] Docker: $(docker --version)"
else
  echo "[proxdeploy] Docker not installed; check logs above." >&2
  exit 1
fi
