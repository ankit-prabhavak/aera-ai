# Shared settings and helpers for up.ps1 and down.ps1.
# Dot-sourced by both scripts. Nothing secret lives here.

$ErrorActionPreference = "Continue"   # native commands are checked by exit code below

$Region            = "ap-south-1"
$ExpectedAccount   = "625552167867"
$ClusterName       = "aera"
$Namespace         = "aera"
$KubernetesVersion = "1.36"
$LbcChartVersion   = "3.7.1"
$EsoChartVersion   = "2.15.0"
$ZoneName          = "aera.prabhavak.in"
$AppHosts          = @("aera.prabhavak.in", "api.aera.prabhavak.in")

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

function Write-Step {
    param([string]$Text)
    Write-Host ""
    Write-Host "==> $Text" -ForegroundColor Cyan
}

# Run a native command; stop the script if it fails.
function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed (exit $LASTEXITCODE): $Exe $($Arguments -join ' ')"
    }
}

# Run a native command and return its output as one trimmed string; stop if it fails.
function Get-NativeOutput {
    param([string]$Exe, [string[]]$Arguments)
    $out = & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed (exit $LASTEXITCODE): $Exe $($Arguments -join ' ')"
    }
    return (($out | Out-String)).Trim()
}

# Run a native command quietly; return $true if it succeeded.
function Test-Native {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments *> $null
    return ($LASTEXITCODE -eq 0)
}

# Retry a script block (used where a webhook may not be ready yet).
function Invoke-WithRetry {
    param([scriptblock]$Action, [int]$Attempts = 6, [int]$DelaySeconds = 15)
    for ($i = 1; $i -le $Attempts; $i++) {
        try {
            & $Action
            return
        } catch {
            if ($i -eq $Attempts) { throw }
            Write-Host "Attempt $i of $Attempts failed, retrying in $DelaySeconds s: $($_.Exception.Message)" -ForegroundColor Yellow
            Start-Sleep -Seconds $DelaySeconds
        }
    }
}

function Assert-AwsAccount {
    $acct = Get-NativeOutput aws @("sts", "get-caller-identity", "--query", "Account", "--output", "text")
    if ($acct -ne $ExpectedAccount) {
        throw "Logged in to AWS account $acct, expected $ExpectedAccount. Stopping."
    }
    Write-Host "AWS account OK ($acct)"
}

# Route 53 hosted zone id for aera.prabhavak.in (stack 1 has no output for it).
function Get-ZoneId {
    $json = Get-NativeOutput aws @("route53", "list-hosted-zones-by-name", "--dns-name", $ZoneName, "--max-items", "1", "--output", "json")
    $zone = ($json | ConvertFrom-Json).HostedZones | Select-Object -First 1
    if (-not $zone -or $zone.Name -ne "$ZoneName.") {
        throw "No Route 53 hosted zone named $ZoneName found."
    }
    return ($zone.Id -replace "^/hostedzone/", "")
}

# Write JSON without a BOM, as the AWS CLI expects.
function Write-JsonFile {
    param([string]$Path, [object]$Object)
    $json = $Object | ConvertTo-Json -Depth 10
    [System.IO.File]::WriteAllText($Path, $json, (New-Object System.Text.UTF8Encoding($false)))
}

function Submit-Route53Change {
    param([string]$ZoneId, [object]$Changes, [string]$Comment)
    $file = Join-Path $env:TEMP "aera-route53-change.json"
    Write-JsonFile -Path $file -Object @{ Comment = $Comment; Changes = @($Changes) }
    Invoke-Native aws @("route53", "change-resource-record-sets", "--hosted-zone-id", $ZoneId, "--change-batch", "file://$file")
    Remove-Item $file -ErrorAction SilentlyContinue
}