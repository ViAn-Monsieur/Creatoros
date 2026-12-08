# CreatorOS Quick Start Script (Windows 11 - On-demand)
$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ToolsDir = Join-Path $RootDir "creatoros-tools"
$VenvPython = Join-Path $ToolsDir ".venv\Scripts\python.exe"

Write-Host "=== 1. Starting n8n (Docker :5678) ===" -ForegroundColor Cyan
Set-Location (Join-Path $RootDir "n8n")
docker compose up -d

Write-Host "=== 2. Checking Ollama (:11434) ===" -ForegroundColor Cyan
try {
    $null = Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -TimeoutSec 3
    Write-Host "Ollama is running on port 11434." -ForegroundColor Green
} catch {
    Write-Warning "Ollama is NOT reachable on port 11434 (optional if using Gemini API)."
}

if (-not (Test-Path $VenvPython)) {
    Write-Error ".venv not found in creatoros-tools. Please run: python -m venv .venv && pip install -r requirements.txt"
}

Write-Host "=== 3. Starting FastAPI Tool Server (:8001) ===" -ForegroundColor Cyan
Start-Process -FilePath $VenvPython -ArgumentList "-m uvicorn tool_server:app --host 0.0.0.0 --port 8001" -WorkingDirectory $ToolsDir

Write-Host "=== 4. Starting Streamlit Dashboard (:8501) ===" -ForegroundColor Cyan
Start-Process -FilePath $VenvPython -ArgumentList "-m streamlit run ..\dashboard\app.py --server.port 8501 --server.headless true" -WorkingDirectory $ToolsDir

Write-Host ""
Write-Host "CreatorOS is starting up!" -ForegroundColor Green
Write-Host "  - n8n Workflows : http://localhost:5678"
Write-Host "  - FastAPI Tools : http://localhost:8001/docs"
Write-Host "  - Streamlit UI  : http://localhost:8501"
