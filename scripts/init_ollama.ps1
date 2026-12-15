Write-Host "Ollama icinde bge-m3 modeli indiriliyor..." -ForegroundColor Cyan
docker compose exec -T ollama ollama pull bge-m3
if ($LASTEXITCODE -eq 0) {
    Write-Host "bge-m3 hazir." -ForegroundColor Green
} else {
    Write-Host "bge-m3 indirme basarisiz oldu. Docker servislerinin ayakta oldugunu kontrol edin." -ForegroundColor Red
    exit 1
}
