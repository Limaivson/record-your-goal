# Script de build da ponte Tailscale (tsnet) para Windows / Desktop e Android
# Requer Go 1.22+ instalado (https://go.dev/dl/)

Write-Host "Baixando dependencias Go..."
go mod tidy

Write-Host "Compilando binario Desktop (Windows x64)..."
New-Item -ItemType Directory -Force -Path "..\assets\bin" | Out-Null
go build -o "..\assets\bin\vpn_bridge.exe" .\cmd\main.go

Write-Host "Concluido! Binario salvo em app\assets\bin\vpn_bridge.exe"
Write-Host "Para Android (.aar), instale gomobile e rode:"
Write-Host "  go install golang.org/x/mobile/cmd/gomobile@latest"
Write-Host "  gomobile init"
Write-Host "  gomobile bind -target=android -o ..\android\app\libs\vpnbridge.aar ."
