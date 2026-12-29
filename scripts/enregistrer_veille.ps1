# Enregistre une tache planifiee Windows qui lance un cycle de veille chaque
# jour (scripts/veiller.py --lancer).
#
# Ce script PREPARE la tache, il ne l'execute pas et ne la declenche pas :
# executer ce fichier est une action volontaire, a faire une fois, sur le
# poste ou la veille doit tourner.
#
# Usage :
#   powershell -ExecutionPolicy Bypass -File scripts\enregistrer_veille.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\enregistrer_veille.ps1 -Heure "07:30" -Budget 10
#
# Prerequis : le venv (.venv) doit deja exister et contenir les dependances
# (voir README, section Installation), la base PostgreSQL doit etre joignable
# au moment du declenchement, et .env doit contenir au moins un jeu
# d'identifiants (FT_CLIENT_ID/FT_CLIENT_SECRET, LBA_API_KEY, ou
# ADZUNA_APP_ID/ADZUNA_APP_KEY) -- sinon le cycle echouera au premier
# declenchement, silencieusement si le log n'est pas consulte.
#
# Verifier ensuite :
#   Get-ScheduledTask -TaskName "AlternanceFinder-Veille"
#   Start-ScheduledTask -TaskName "AlternanceFinder-Veille"   # premier declenchement manuel
#   Get-Content logs\veille.log -Tail 40 -Wait
#
# Et surtout, apres le premier declenchement :
#   (Get-ScheduledTaskInfo -TaskName "AlternanceFinder-Veille").LastTaskResult
#
# 0 = cycle reussi. Une valeur non nulle signale un cycle ou aucun appel n'a
# abouti (identifiants, quota, reseau) : c'est le seul signal qu'un ordonnanceur
# sait rendre sans qu'on lise le journal, et veiller.py a ete corrige pour le
# produire -- il renvoyait 0 meme apres une panne totale.

param(
    [string]$Heure = "08:00",
    [int]$Budget = 5,
    [string]$NomTache = "AlternanceFinder-Veille"
)

$Racine = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Racine ".venv\Scripts\python.exe"
$ScriptVeille = Join-Path $Racine "scripts\veiller.py"
$DossierLogs = Join-Path $Racine "logs"
$FichierLog = Join-Path $DossierLogs "veille.log"

if (-not (Test-Path $Python)) {
    Write-Host "Environnement virtuel introuvable : $Python" -ForegroundColor Red
    Write-Host "Creer d'abord le venv (voir README, section Installation) avant d'enregistrer la tache."
    exit 1
}

if (-not (Test-Path $ScriptVeille)) {
    Write-Host "scripts\veiller.py introuvable sous $Racine -- execution depuis le mauvais dossier ?" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path $DossierLogs)) {
    New-Item -ItemType Directory -Path $DossierLogs | Out-Null
}

# --indexer : encode les offres neuves dans la foulee. Sans lui la tache
# collecte chaque nuit des offres qui n'obtiennent jamais de vecteur, donc
# invisibles a la recherche semantique -- une automatisation sans effet.
$Argument = "`"$ScriptVeille`" --budget $Budget --lancer --indexer --log-fichier `"$FichierLog`""

$Action = New-ScheduledTaskAction -Execute $Python -Argument $Argument -WorkingDirectory $Racine
$Trigger = New-ScheduledTaskTrigger -Daily -At $Heure
$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -RunOnlyIfNetworkAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30)

Register-ScheduledTask `
    -TaskName $NomTache `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Cycle quotidien de veille alternance-finder (scripts/veiller.py --lancer)." `
    -Force | Out-Null

Write-Host "Tache '$NomTache' enregistree : declenchement quotidien a $Heure." -ForegroundColor Green
Write-Host "Journal ecrit dans : $FichierLog"
Write-Host ""
Write-Host "Verifier l'enregistrement :        Get-ScheduledTask -TaskName '$NomTache'"
Write-Host "Declencher immediatement (test) :  Start-ScheduledTask -TaskName '$NomTache'"
Write-Host "Suivre le journal en direct :      Get-Content '$FichierLog' -Tail 40 -Wait"
