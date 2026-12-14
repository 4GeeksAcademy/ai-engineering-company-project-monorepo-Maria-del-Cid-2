param(
    [string]$Path = (Join-Path (Split-Path $PSScriptRoot -Parent) '.env.mcp.test.local')
)

$ErrorActionPreference = 'Stop'

if (Test-Path -LiteralPath $Path) {
    throw "Refusing to overwrite existing local test credentials: $Path"
}

$repoRoot = Split-Path $PSScriptRoot -Parent
$imageRows = docker compose --project-directory $repoRoot images backend --format json | ConvertFrom-Json
$image = $imageRows | Select-Object -First 1
if (-not $image -or -not $image.Repository -or -not $image.Tag) {
    throw 'Build or start the backend once before preparing the isolated MCP API test.'
}

$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
function New-Secret([int]$ByteCount) {
    $bytes = New-Object byte[] $ByteCount
    $rng.GetBytes($bytes)
    return [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

$volumeSuffix = [Guid]::NewGuid().ToString('N').Substring(0, 12)
$contents = @(
    "MCP_TEST_API_IMAGE=$($image.Repository):$($image.Tag)"
    "MCP_TEST_API_VOLUME=nexova_mcp_test_$volumeSuffix"
    "MCP_TEST_API_SECRET_KEY=$(New-Secret 48)"
    'MCP_TEST_ADMIN_EMAIL=mcp-test-admin@example.com'
    "MCP_TEST_ADMIN_PASSWORD=$(New-Secret 32)"
    'MCP_TEST_READ_EMAIL=mcp-readonly-test@example.com'
    "MCP_TEST_READ_PASSWORD=$(New-Secret 32)"
    'MCP_TEST_WRITER_EMAIL=mcp-incident-writer-test@example.com'
    "MCP_TEST_WRITER_PASSWORD=$(New-Secret 32)"
) -join "`n"

[System.IO.File]::WriteAllText($Path, $contents + "`n", [System.Text.UTF8Encoding]::new($false))
$rng.Dispose()
Write-Output 'Created ignored local MCP test settings; generated credentials were not printed.'
