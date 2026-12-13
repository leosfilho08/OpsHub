# Verificação rápida no Windows (PowerShell). Não altera nada.
# Uso:  powershell -ExecutionPolicy Bypass -File scripts\windows-check.ps1
Write-Host "== WSL"
try { wsl --status } catch { Write-Host "WSL não encontrado. Instale com:  wsl --install -d Ubuntu  (reinicie o PC depois)" }
Write-Host "`n== Distribuições instaladas"
try { wsl -l -v } catch { }
Write-Host "`n== Docker Desktop"
try { docker --version; docker info --format "Servidor: {{.ServerVersion}} | SO: {{.OperatingSystem}}" } catch { Write-Host "Docker não respondeu. Abra o Docker Desktop e aguarde o ícone ficar verde." }
Write-Host "`nPróximo passo: abra o terminal do Ubuntu (menu Iniciar > Ubuntu) e siga docs/07-TESTE-NO-WINDOWS-WSL.md"
