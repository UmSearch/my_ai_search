param(
    [ValidateSet("dev", "holdout", "both", "sales", "smoke", "regression", "manual", "chapters")][string]$Suite = "dev",
    [switch]$Reindex,
    [switch]$IndexSales,
    [switch]$IndexAll,
    [switch]$Migrate,
    [switch]$Gpu
)

$ErrorActionPreference = 'Stop'
if ($IndexAll -and ($IndexSales -or $Reindex -or $PSBoundParameters.ContainsKey('Suite'))) {
    throw 'Run -IndexAll separately.'
}
if ($Reindex -and $Suite -in @('manual', 'chapters')) { throw 'Use -IndexAll first.' }
if ($Gpu -and -not ($IndexSales -or $IndexAll)) { throw 'Use -Gpu with -IndexSales or -IndexAll.' }
if ($IndexSales -and ($Reindex -or $PSBoundParameters.ContainsKey('Suite'))) {
    throw 'Run -IndexSales separately, then -Suite sales.'
}
if ($Reindex -and $Suite -in @('sales', 'smoke', 'regression')) { throw 'Use -IndexSales to index chapter 4.' }
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $out = Join-Path $PSScriptRoot 'test_output'
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    $name = "onec-$Suite-$(Get-Date -Format yyyyMMdd-HHmmss).jsonl"
    $running = @(docker compose ps --services --status running)
    if ($LASTEXITCODE) { throw 'Start Docker Desktop first.' }
    if ($running -notcontains 'db') {
        docker compose start db
        if ($LASTEXITCODE) { throw 'Could not start the existing database.' }
    }
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        docker compose exec -T db pg_isready -q
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 2
    }
    if (-not $ready) { throw 'Database is not ready.' }

    # Keep a single set of models on the GPU. Restore the API only if it was running.
    $restore = $running -contains 'app'
    try {
        if ($restore) {
            docker compose stop app
            if ($LASTEXITCODE) { throw 'Could not stop app.' }
        }
        if ($Migrate) {
            Write-Host 'Applying database migrations before loading models...'
            docker compose run --rm --no-deps --pull never -T --entrypoint alembic app upgrade head
            if ($LASTEXITCODE) { throw 'Migration failed. Evaluation was not started.' }
            Write-Host 'MIGRATIONS OK'
        }
        if ($IndexAll) {
            docker compose run --rm --no-deps --pull never -T --entrypoint python app -m src.ai.evaluation.manual
            if ($LASTEXITCODE) { throw 'Full indexing failed. See the error above.' }
        } elseif ($IndexSales) {
            $device = if ($Gpu) { 'cuda' } else { 'cpu' }
            docker compose run --rm --no-deps --pull never -T --entrypoint python app -m src.ai.evaluation.sales --device $device
            if ($LASTEXITCODE) { throw 'Sales indexing failed. See the error above.' }
        } else {
            $options = @('--suite', $Suite, '--output', "/results/$name")
            if ($Reindex) { $options += '--reindex' }
            docker compose run --rm --no-deps --pull never -T -v "$($out):/results" --entrypoint python app -m src.ai.evaluation @options
            if ($LASTEXITCODE) { throw 'Evaluation failed. See the error above.' }
            Write-Host "Result: $(Join-Path $out $name)"
        }
    } finally {
        if ($restore) {
            docker compose start app
            if ($LASTEXITCODE) { Write-Warning 'Failed to restart app.' }
        }
    }
} finally {
    Pop-Location
}
