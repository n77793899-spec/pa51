# PA-51 真机四源 live 演示一键脚本（用于录 Demo 视频 / 演示）
# 用法：
#   pwsh -File scripts\showcase_live.ps1                 # 默认 30 秒、第 12 秒注入 Chat
#   pwsh -File scripts\showcase_live.ps1 -Seconds 25 -Llm openai
param(
    [int]$Seconds = 30,
    [string]$Llm = "openai",
    [int]$ChatAt = 12,
    [string]$ChatText = "把「崩溃」加进紧急关键词",
    [string]$Sources = "screen,system,camera,mic",
    [string]$OutDir = "data\live\demo_video"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$env:PYTHONPATH = $root

if (-not $env:PA51_LLM_BASE_URL) { $env:PA51_LLM_BASE_URL = "http://127.0.0.1:11434/v1" }
if (-not $env:PA51_LLM_MODEL) { $env:PA51_LLM_MODEL = "qwen2.5-3b:latest" }
if (-not $env:PA51_LLM_API_KEY) { $env:PA51_LLM_API_KEY = "ollama" }
if (-not $env:PA51_WHISPER_DIR) { $env:PA51_WHISPER_DIR = "D:\Cache\faster-whisper" }

Write-Host "PA-51 showcase: $Seconds s, sources=$Sources, llm=$Llm, chat@$ChatAt"
python -m pa51.cli demo-live --seconds $Seconds --sources $Sources --llm $Llm `
    --chat-at $ChatAt --chat-text $ChatText --out-dir $OutDir
