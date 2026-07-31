# Diagnostic Docker sous Windows.
# Usage :  powershell -ExecutionPolicy Bypass -File scripts\diagnostic_docker.ps1

Write-Host "`nDiagnostic Docker" -ForegroundColor Cyan
Write-Host ("=" * 44)

# 1. Le binaire existe-t-il ?
$chemins = @(
    "C:\Program Files\Docker\Docker\resources\bin\docker.exe",
    "$env:ProgramFiles\Docker\Docker\resources\bin\docker.exe",
    "$env:LOCALAPPDATA\Programs\Docker\Docker\resources\bin\docker.exe"
)
$binaire = $chemins | Where-Object { Test-Path $_ } | Select-Object -First 1

Write-Host "`n1. Binaire docker.exe"
if ($binaire) {
    Write-Host "   TROUVE : $binaire" -ForegroundColor Green
} else {
    Write-Host "   INTROUVABLE" -ForegroundColor Red
    Write-Host "   -> Docker Desktop n'est pas reellement installe."
    Write-Host "      Telecharger : https://www.docker.com/products/docker-desktop/"
    exit 1
}

# 2. Est-il dans le PATH de CETTE session ?
Write-Host "`n2. PATH de la session courante"
if (Get-Command docker -ErrorAction SilentlyContinue) {
    Write-Host "   docker est accessible" -ForegroundColor Green
} else {
    Write-Host "   docker ABSENT du PATH de ce terminal" -ForegroundColor Yellow
    Write-Host "   -> Correction immediate pour cette session :"
    Write-Host "      `$env:Path += ';$(Split-Path $binaire)'"
    Write-Host "   -> Correction durable : fermer et rouvrir le terminal"
    Write-Host "      (le PATH n'est lu qu'a l'ouverture)"
}

# 3. Le moteur tourne-t-il ?
Write-Host "`n3. Moteur Docker"
$proc = Get-Process "Docker Desktop" -ErrorAction SilentlyContinue
if ($proc) {
    Write-Host "   Docker Desktop est lance (PID $($proc.Id))" -ForegroundColor Green
} else {
    Write-Host "   Docker Desktop n'est PAS lance" -ForegroundColor Yellow
    Write-Host "   -> Le demarrer depuis le menu Demarrer, puis attendre que"
    Write-Host "      l'icone baleine se stabilise dans la barre des taches."
}

# 4. Le moteur repond-il ?
Write-Host "`n4. Reponse du moteur"
try {
    & $binaire info --format '{{.ServerVersion}}' 2>$null | ForEach-Object {
        Write-Host "   Serveur Docker version $_" -ForegroundColor Green
    }
    if ($LASTEXITCODE -ne 0) { throw "pas de reponse" }
} catch {
    Write-Host "   Le moteur ne repond pas" -ForegroundColor Red
    Write-Host "   -> Causes frequentes :"
    Write-Host "      . Docker Desktop demarre mais pas encore pret (patienter)"
    Write-Host "      . WSL2 absent      : wsl --install  puis redemarrer"
    Write-Host "      . Virtualisation desactivee dans le BIOS"
    Write-Host "        (verifier : Gestionnaire des taches > Performance > CPU)"
}

Write-Host "`n" ("=" * 44)
