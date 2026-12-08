# Test WF-02 via n8n REST API using owner API key from n8n store
$ErrorActionPreference = "Stop"
$base = "http://localhost:5678/api/v1"

# Get owner API key from the SQLite DB inside container (n8n_data volume) via n8n user-management CLI is not exposed,
# so we use the public API with basic auth cookie flow is complex. Instead use N8N API key if provided by env.
$apiKey = $env:N8N_API_KEY
if (-not $apiKey) {
    Write-Error "N8N_API_KEY not set. Create one in n8n UI: Settings > n8n API, then `$env:N8N_API_KEY='...' before running."
}
$headers = @{ "X-N8N-API-KEY" = $apiKey; "accept" = "application/json" }

$wf = Invoke-RestMethod -Uri "$base/workflows?limit=50" -Headers $headers
$wf.data | ForEach-Object { "{0} | {1} | active={2}" -f $_.id, $_.name, $_.active }
