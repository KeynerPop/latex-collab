#!/usr/bin/env bash
# Inicia Cloudflare Tunnel hacia el servidor local (puerto 8000).
# Imprime la URL HTTPS pública para usar en github_callback_url.
#
# Requiere: cloudflared instalado (brew install cloudflared / apt install cloudflared / winget install Cloudflare.cloudflared)

set -euo pipefail

PORT="${1:-8000}"
HOST="${2:-127.0.0.1}"

echo "🚀 Iniciando Cloudflare Tunnel hacia http://$HOST:$PORT ..."
echo "   Copia la URL 'https://xxx.trycloudflare.com' y úsala en:"
echo "   1. server/.env → github_callback_url"
echo "   2. GitHub App/OAuth App settings → Homepage URL + Callback URL"
echo ""

cloudflared tunnel --url "http://$HOST:$PORT"