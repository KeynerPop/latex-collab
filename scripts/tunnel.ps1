<#
.SYNOPSIS
    Inicia Cloudflare Tunnel hacia el servidor local (puerto 8000).
    Imprime la URL HTTPS pública para usar en github_callback_url.

.REQUIRES
    - cloudflared instalado (winget install Cloudflare.cloudflared)
#>

param(
    [int]$Port = 8000,
    [string]$Host = "127.0.0.1"
)

Write-Host "🚀 Iniciando Cloudflare Tunnel hacia http://$Host:$Port ..." -ForegroundColor Cyan
Write-Host "   Copia la URL 'https://xxx.trycloudflare.com' y úsala en:" -ForegroundColor Yellow
Write-Host "   1. server\.env → github_callback_url" -ForegroundColor Yellow
Write-Host "   2. GitHub App/OAuth App settings → Homepage URL + Callback URL" -ForegroundColor Yellow
Write-Host ""

# Ejecutar tunnel (salida va a stdout, la URL aparece en las primeras líneas)
cloudflared tunnel --url http://$Host:$Port