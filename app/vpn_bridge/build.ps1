# Script de build da ponte Tailscale (tsnet) para Windows / Desktop e Android
# Requer Go 1.22+ instalado (https://go.dev/dl/)

if (-not (Get-Command go -ErrorAction SilentlyContinue)) {
    if (Test-Path "C:\Program Files\Go\bin\go.exe") {
        $env:PATH = "C:\Program Files\Go\bin;$env:PATH"
    } else {
        Write-Error "Go nao encontrado. Instale em https://go.dev/dl/ e reabra o terminal."
        exit 1
    }
}

Write-Host "Baixando dependencias Go..."
go mod tidy
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Compilando binario Desktop (Windows x64)..."
New-Item -ItemType Directory -Force -Path "..\assets\bin" | Out-Null
go build -o "..\assets\bin\vpn_bridge.exe" .\cmd\main.go
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Concluido! Binario salvo em app\assets\bin\vpn_bridge.exe"
Write-Host "Para Android (.aar), instale gomobile e rode:"
Write-Host "  go install golang.org/x/mobile/cmd/gomobile@latest"
Write-Host "  gomobile init"
Write-Host "  gomobile bind -target=android -o ..\android\app\libs\vpnbridge.aar ."
