param(
    [string]$McpUrl = 'https://1zz7vvzg-8080.uks1.devtunnels.ms/mcp',
    [string]$KeycloakIssuer = 'https://1zz7vvzg-8081.uks1.devtunnels.ms/realms/nexova-mcp',
    [string]$PlaygroundOrigin = 'https://www.mcpplayground.tech'
)

$ErrorActionPreference = 'Stop'

function Read-EnvFile([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { throw "Missing local env file: $Path" }
    $values = @{}
    foreach ($line in Get-Content -LiteralPath $Path) {
        if ($line -match '^\s*([^#=]+)=(.*)$') {
            $values[$matches[1].Trim()] = $matches[2].Trim().Trim('"').Trim("'")
        }
    }
    return $values
}

function Get-AccessToken([string]$ClientId, [string]$ClientSecret, [string]$Scope) {
    $form = @{
        grant_type = 'client_credentials'
        client_id = $ClientId
        client_secret = $ClientSecret
        scope = $Scope
    }
    $response = Invoke-RestMethod -Method Post `
        -Uri "$KeycloakIssuer/protocol/openid-connect/token" -Body $form
    if (-not $response.access_token) { throw "Keycloak did not issue a token for $ClientId" }
    return [string]$response.access_token
}

function Send-PlaygroundRequest([string]$Path, [hashtable]$Payload) {
    $body = $Payload | ConvertTo-Json -Depth 30 -Compress
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Method Post `
            -Uri "$PlaygroundOrigin$Path" -ContentType 'application/json' -Body $body
        return [pscustomobject]@{
            Status = [int]$response.StatusCode
            Data = ($response.Content | ConvertFrom-Json)
        }
    }
    catch {
        $status = 0
        $content = ''
        if ($_.Exception.Response) {
            try { $status = [int]$_.Exception.Response.StatusCode } catch { }
            try {
                $reader = [System.IO.StreamReader]::new($_.Exception.Response.GetResponseStream())
                $content = $reader.ReadToEnd()
                $reader.Dispose()
            } catch { }
        }
        $data = $null
        if ($content) { try { $data = $content | ConvertFrom-Json } catch { } }
        return [pscustomobject]@{ Status = $status; Data = $data }
    }
}

function Get-ToolData($Response) {
    if ($Response.Status -ne 200) { throw "Playground API returned HTTP $($Response.Status)" }
    if (-not $Response.Data.success) { throw "Playground could not execute the MCP tool" }
    $result = $Response.Data.result
    if ($result.isError) {
        $text = (($result.content | Where-Object { $_.type -eq 'text' } | ForEach-Object text) -join "`n")
        return [pscustomobject]@{ IsError = $true; ErrorText = $text; Value = $null }
    }
    if ($null -ne $result.structuredContent) {
        return [pscustomobject]@{ IsError = $false; ErrorText = ''; Value = $result.structuredContent }
    }
    $text = (($result.content | Where-Object { $_.type -eq 'text' } | ForEach-Object text) -join "`n")
    try { $value = $text | ConvertFrom-Json }
    catch { $value = $text }
    return [pscustomobject]@{ IsError = $false; ErrorText = ''; Value = $value }
}

function Invoke-Tool([string]$Name, [hashtable]$Arguments, [string]$Token) {
    return Send-PlaygroundRequest '/api/mcp/execute' @{
        url = $McpUrl
        toolName = $Name
        args = $Arguments
        headers = @{ Authorization = "Bearer $Token" }
    }
}

function Require([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
}

$envValues = Read-EnvFile '.env.mcp.local'
$requiredSecret = $envValues['MCP_KEYCLOAK_PLAYGROUND_CLIENT_SECRET']
$wrongAudienceSecret = $envValues['MCP_KEYCLOAK_WRONG_AUDIENCE_CLIENT_SECRET']
if (-not $requiredSecret -or -not $wrongAudienceSecret) {
    throw 'Required local Keycloak client credentials are missing.'
}

$results = [ordered]@{
    checked_at_utc = [DateTime]::UtcNow.ToString('o')
    transport = 'MCP Playground server API using Streamable HTTP'
    mcp_url = $McpUrl
    playground_api = $PlaygroundOrigin
    checks = [ordered]@{}
}

# The web Playground API routes are the same server-side MCP client used by its UI.
$anonymous = Send-PlaygroundRequest '/api/mcp/inspect' @{ url = $McpUrl; headers = @{} }
$results.checks['missing_token_http'] = $anonymous.Status
Require ($anonymous.Status -eq 401) "Missing token was not rejected with HTTP 401 (received HTTP $($anonymous.Status); response=$($anonymous.Data.error))."

$wrongAudienceToken = Get-AccessToken 'mcp-wrong-audience-test' $wrongAudienceSecret 'incidents:read'
$wrongAudience = Send-PlaygroundRequest '/api/mcp/inspect' @{
    url = $McpUrl
    headers = @{ Authorization = "Bearer $wrongAudienceToken" }
}
$results.checks['wrong_audience_http'] = $wrongAudience.Status
Require ($wrongAudience.Status -eq 401) 'Wrong-audience token was not rejected with HTTP 401.'
$wrongAudienceToken = $null

$readToken = Get-AccessToken 'nexova-support-agent' $envValues['MCP_KEYCLOAK_AGENT_CLIENT_SECRET'] 'incidents:read inventory:read'
$readHeaders = @{ Authorization = "Bearer $readToken" }
$readInspect = Send-PlaygroundRequest '/api/mcp/inspect' @{ url = $McpUrl; headers = $readHeaders }
Require ($readInspect.Status -eq 200) 'Read-only client could not inspect the server.'
$readNames = @($readInspect.Data.tools | ForEach-Object name | Sort-Object)
$results.checks['read_only_tools'] = $readNames
Require (($readNames -join ',') -eq 'get_incident,get_inventory_stock') 'Read-only client received an unexpected tool list.'
$readWrite = Invoke-Tool 'create_incident' @{ title = 'not allowed'; description = 'not allowed'; category = 'other'; origin = 'internal'; branch = 'central' } $readToken
$results.checks['read_only_create_http'] = $readWrite.Status
Require ($readWrite.Status -eq 403) 'Read-only client could invoke incident creation.'
$readToken = $null

$fullScope = 'incidents:read inventory:read incidents:create incidents:status'
$token = Get-AccessToken 'mcp-playground-test' $requiredSecret $fullScope
$headers = @{ Authorization = "Bearer $token" }
$inspect = Send-PlaygroundRequest '/api/mcp/inspect' @{ url = $McpUrl; headers = $headers }
Require ($inspect.Status -eq 200) 'Playground client could not inspect the server.'
$toolNames = @($inspect.Data.tools | ForEach-Object name | Sort-Object)
$results.checks['playground_tools'] = $toolNames
Require (($toolNames -join ',') -eq 'create_incident,get_incident,get_inventory_stock,update_incident_status') 'Playground did not list the expected four tools.'

$initialIncident = Get-ToolData (Invoke-Tool 'get_incident' @{ incident_id = 1 } $token)
Require (-not $initialIncident.IsError) 'Could not read the isolated fixture incident.'
$results.checks['fixture_incident_read'] = 'passed'

$inventoryById = Get-ToolData (Invoke-Tool 'get_inventory_stock' @{ asset_id = 1 } $token)
Require (-not $inventoryById.IsError -and $inventoryById.Value.current_stock -eq 7) 'Stock by ID did not return 7.'
$inventoryBySku = Get-ToolData (Invoke-Tool 'get_inventory_stock' @{ sku = 'NXV-MCP-TEST-1' } $token)
Require (-not $inventoryBySku.IsError -and $inventoryBySku.Value.current_stock -eq 7) 'Stock by SKU did not return 7.'
$inventoryZero = Get-ToolData (Invoke-Tool 'get_inventory_stock' @{ asset_id = 2 } $token)
Require (-not $inventoryZero.IsError -and $inventoryZero.Value.current_stock -eq 0) 'Stock zero was not preserved.'
$inventoryAmbiguous = Get-ToolData (Invoke-Tool 'get_inventory_stock' @{ name = 'MCP Test Laptop' } $token)
Require (-not $inventoryAmbiguous.IsError -and $inventoryAmbiguous.Value.outcome -eq 'ambiguous' -and @($inventoryAmbiguous.Value.candidates).Count -eq 2) 'Ambiguous name lookup did not return both candidates.'
$inventoryMissing = Get-ToolData (Invoke-Tool 'get_inventory_stock' @{ sku = 'NXV-MCP-TEST-MISSING' } $token)
Require ($inventoryMissing.IsError -and $inventoryMissing.ErrorText -match 'NOT_FOUND') 'Missing inventory SKU was not reported as NOT_FOUND.'
$results.checks['inventory_id_sku_zero_ambiguous_missing'] = 'passed'

$testTitle = 'MCP Playground isolated workflow ' + [guid]::NewGuid().ToString('N').Substring(0, 10)
$created = Get-ToolData (Invoke-Tool 'create_incident' @{
    title = $testTitle
    description = 'Fictional ticket created only in the isolated MCP test API.'
    category = 'technical_failure'
    origin = 'internal'
    branch = 'central'
} $token)
Require (-not $created.IsError -and $created.Value.id) 'Could not create the isolated test incident.'
$incidentId = [int]$created.Value.id
$results.checks['created_test_incident_id'] = $incidentId

$invalidTransition = Get-ToolData (Invoke-Tool 'update_incident_status' @{ incident_id = $incidentId; status = 'resolved' } $token)
Require ($invalidTransition.IsError -and $invalidTransition.ErrorText -match 'INVALID_STATUS_TRANSITION') 'API did not reject open-to-resolved transition.'
$stillOpen = Get-ToolData (Invoke-Tool 'get_incident' @{ incident_id = $incidentId } $token)
Require (-not $stillOpen.IsError -and $stillOpen.Value.status -eq 'open') 'Rejected transition changed the incident state.'

$toProgress = Get-ToolData (Invoke-Tool 'update_incident_status' @{ incident_id = $incidentId; status = 'in_progress' } $token)
Require (-not $toProgress.IsError -and $toProgress.Value.status -eq 'in_progress') 'Transition to in_progress failed.'
$toResolved = Get-ToolData (Invoke-Tool 'update_incident_status' @{ incident_id = $incidentId; status = 'resolved' } $token)
Require (-not $toResolved.IsError -and $toResolved.Value.status -eq 'resolved') 'Transition to resolved failed.'
$finalIncident = Get-ToolData (Invoke-Tool 'get_incident' @{ incident_id = $incidentId } $token)
Require (-not $finalIncident.IsError -and $finalIncident.Value.status -eq 'resolved') 'Final incident read did not return resolved.'
$results.checks['incident_workflow_and_invalid_transition'] = 'passed'

# Direct call checks the hidden rejection path; it must not write through to the API.
$inventoryWrite = Get-ToolData (Invoke-Tool 'write_inventory' @{ asset_id = 1; quantity = 999 } $token)
Require ($inventoryWrite.IsError -and $inventoryWrite.ErrorText -match 'INVENTORY_READ_ONLY') 'Inventory write did not return INVENTORY_READ_ONLY.'
$afterWrite = Get-ToolData (Invoke-Tool 'get_inventory_stock' @{ asset_id = 1 } $token)
Require (-not $afterWrite.IsError -and $afterWrite.Value.current_stock -eq 7) 'Inventory stock changed after a rejected write.'
$results.checks['inventory_write_rejected_and_stock_unchanged'] = 'passed'

$token = $null
$evidencePath = 'docs/aprendiendo/evidencia-playground-mcp.json'
$results.checks['overall'] = 'passed'
$results | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $evidencePath -Encoding utf8
Write-Output "MCP Playground validation passed. Evidence: $evidencePath"
Write-Output "Verified tools: $($toolNames -join ', ')"
Write-Output "Isolated incident ID: $incidentId"
