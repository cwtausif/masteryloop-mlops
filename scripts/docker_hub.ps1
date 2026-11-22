# Build the MasteryLoop images, push them to Docker Hub, or run the pipeline in Docker.
# Run `docker login` once first (type your Docker Hub username and an access token).
#
#   .\scripts\docker_hub.ps1 -User <dockerhub-user> -Action build      # build api + ml images
#   .\scripts\docker_hub.ps1 -User <dockerhub-user> -Action push       # tag with git sha + latest, push
#   .\scripts\docker_hub.ps1 -User <dockerhub-user> -Action pipeline   # dvc repro inside the ml image
#   .\scripts\docker_hub.ps1 -User <dockerhub-user> -Action stack      # pull from Docker Hub, start the stack
param(
    [Parameter(Mandatory = $true)][string]$User,
    [ValidateSet("build", "push", "pipeline", "stack", "all")][string]$Action = "all"
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$sha = (git rev-parse --short HEAD).Trim()
$api = "$User/masteryloop-api"
$ml = "$User/masteryloop-ml"

function Invoke-Checked([string]$cmd) {
    Write-Host ">> $cmd" -ForegroundColor Cyan
    Invoke-Expression $cmd
    if ($LASTEXITCODE -ne 0) { throw "failed: $cmd" }
}

function Build {
    Invoke-Checked "docker build -f docker/Dockerfile -t ${api}:$sha -t ${api}:latest ."
    Invoke-Checked "docker build -f docker/Dockerfile.ml -t ${ml}:$sha -t ${ml}:latest ."
}

function Push {
    foreach ($img in @($api, $ml)) {
        Invoke-Checked "docker push ${img}:$sha"
        Invoke-Checked "docker push ${img}:latest"
    }
}

function Pipeline {
    # The repo is mounted, so outputs (data, models, dvc.lock, mlflow.db) land in this folder.
    # -u 0: a Windows bind mount is owned by root inside the container, and DVC's git check refuses
    # a repo owned by another user.
    $repo = (Get-Location).Path
    Invoke-Checked "docker run --rm -u 0 -v `"${repo}:/app`" -w /app ${ml}:latest dvc repro"
    Invoke-Checked "docker run --rm -u 0 -v `"${repo}:/app`" -w /app ${ml}:latest python -m feature_store.materialize"
    # Windows mounts make every file look executable; drop that noise from dvc.lock.
    $lock = Join-Path $repo "dvc.lock"
    $lines = [IO.File]::ReadAllLines($lock) | Where-Object { $_ -notmatch '^\s+isexec: true$' }
    [IO.File]::WriteAllText($lock, ($lines -join "`n") + "`n", (New-Object Text.UTF8Encoding $false))
}

function Stack {
    $env:API_IMAGE = "${api}:latest"
    Invoke-Checked "docker compose pull api"
    Invoke-Checked "docker compose up -d --no-build"
    Invoke-Checked "docker compose ps"
}

switch ($Action) {
    "build" { Build }
    "push" { Push }
    "pipeline" { Pipeline }
    "stack" { Stack }
    "all" { Build; Push; Pipeline; Stack }
}
