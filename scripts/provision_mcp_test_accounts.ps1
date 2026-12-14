param(
    [string]$Path = (Join-Path (Split-Path $PSScriptRoot -Parent) '.env.mcp.test.local'),
    [string]$ApiUrl = 'http://127.0.0.1:8002'
)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $Path)) {
    throw "Local MCP test settings not found: $Path"
}

Get-Content -LiteralPath $Path | ForEach-Object {
    if ($_ -match '^\s*([^#=]+)=(.*)$') {
        [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2], 'Process')
    }
}

$readEmail = $env:MCP_TEST_READ_EMAIL
$readPassword = $env:MCP_TEST_READ_PASSWORD
$writerEmail = $env:MCP_TEST_WRITER_EMAIL
$writerPassword = $env:MCP_TEST_WRITER_PASSWORD
$adminEmail = $env:MCP_TEST_ADMIN_EMAIL
$adminPassword = $env:MCP_TEST_ADMIN_PASSWORD

try {
    $stage = 'API readiness'
    $apiReady = $false
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        try {
            Invoke-WebRequest -Uri "$ApiUrl/openapi.json" -TimeoutSec 2 -UseBasicParsing | Out-Null
            $apiReady = $true
            break
        } catch {
            Start-Sleep -Seconds 2
        }
    }
    if (-not $apiReady) {
        throw 'API did not become ready.'
    }

    $stage = 'test admin login'
    $adminToken = (Invoke-RestMethod -Method Post -Uri "$ApiUrl/api/auth/login" `
        -ContentType 'application/x-www-form-urlencoded' `
        -Body @{ username = $adminEmail; password = $adminPassword }).access_token
    $adminHeaders = @{ Authorization = "Bearer $adminToken" }

    $stage = 'test admin user lookup'
    $existingUsers = Invoke-RestMethod -Method Get -Uri "$ApiUrl/api/users" -Headers $adminHeaders
    $accounts = @(
        @{ email = $readEmail; password = $readPassword; role = 'mcp_readonly' },
        @{ email = $writerEmail; password = $writerPassword; role = 'mcp_incident_writer' }
    )

    foreach ($account in $accounts) {
        $stage = "$($account.role) account create or lookup"
        $user = $existingUsers | Where-Object { $_.email -eq $account.email } | Select-Object -First 1
        if (-not $user) {
            $body = @{ email = $account.email; password = $account.password } | ConvertTo-Json -Compress
            $user = Invoke-RestMethod -Method Post -Uri "$ApiUrl/api/users" `
                -ContentType 'application/json' -Body $body
        }

        $stage = "$($account.role) role assignment"
        $roleBody = @{ role = $account.role } | ConvertTo-Json -Compress
        $updated = Invoke-RestMethod -Method Put -Uri "$ApiUrl/api/users/$($user.id)" `
            -Headers $adminHeaders -ContentType 'application/json' -Body $roleBody
        if ($updated.role -ne $account.role) {
            throw 'API returned an unexpected role.'
        }

        $stage = "$($account.role) login verification"
        $serviceToken = (Invoke-RestMethod -Method Post -Uri "$ApiUrl/api/auth/login" `
            -ContentType 'application/x-www-form-urlencoded' `
            -Body @{ username = $account.email; password = $account.password }).access_token
        if ([string]::IsNullOrWhiteSpace($serviceToken)) {
            throw 'Service identity login returned no token.'
        }
        if ($account.role -eq 'mcp_readonly') {
            $stage = 'read-only API route verification'
            $serviceHeaders = @{ Authorization = "Bearer $serviceToken" }
            $ticket = Invoke-RestMethod -Method Get -Uri "$ApiUrl/api/incidents/1" -Headers $serviceHeaders
            $stock = Invoke-RestMethod -Method Get -Uri "$ApiUrl/api/inventory/products/1" -Headers $serviceHeaders
            if ($ticket.id -ne 1 -or $stock.id -ne 1) {
                throw 'Read-only fixture response did not match.'
            }
        }
        Write-Output "$($account.role): login and role verified"
    }
} catch {
    throw "MCP test-account setup failed during $stage. Check API readiness and test volume; credentials were not printed."
}
