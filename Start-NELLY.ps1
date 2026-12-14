[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$LiveInput,
    [switch]$AllowMockLive,
    [switch]$TextOnly,
    [string]$LLMBaseUrl = 'https://api.groq.com/openai/v1',
    [string]$LLMModel = 'qwen/qwen3.8-27b',
    [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'

# This script is intended to be saved in the NELLY repository root.
$repoRoot = (Resolve-Path -LiteralPath $PSScriptRoot).Path
$python = Join-Path $repoRoot '.venv_perf\Scripts\python.exe'
$voicePackageCandidate = Join-Path $repoRoot '..\Nelly Voice agent'
$originalLocation = Get-Location

# Restore the caller's process environment when Uvicorn exits.
$managedEnvironment = @(
    'NELLY_VOICE_PACKAGE_ROOT',
    'NELLY_ASR_ENABLED',
    'NELLY_ASR_LANGUAGE',
    'NELLY_ASR_TIMEOUT_SECONDS',
    'NELLY_ASR_MAX_AUDIO_MB',
    'NELLY_TTS_ENABLED',
    'NELLY_TTS_BASE_URL',
    'NELLY_TTS_MODEL',
    'NELLY_TTS_DEFAULT_VOICE',
    'NELLY_TTS_STREAMING_ENABLED',
    'NELLY_TTS_TIMEOUT_SECONDS',
    'NELLY_LLM_BASE_URL',
    'NELLY_LLM_MODEL',
    'NELLY_LLM_API_KEY',
    'NELLY_DRY_RUN',
    'NELLY_LIVE_INPUT',
    'NELLY_ALLOW_MOCK_LIVE',
    'NELLY_MOCK_LIVE_PROFILE',
    'NELLY_EXECUTOR',
    'PYTHONUTF8'
)
$previousEnvironment = @{}
foreach ($name in $managedEnvironment) {
    $previousEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

$secureKey = $null
$keyPointer = [IntPtr]::Zero

try {
    Set-Location -LiteralPath $repoRoot

    if ($DryRun -and $LiveInput) { throw 'Choose one execution mode: -DryRun or -LiveInput.' }
    if ($AllowMockLive -and -not $LiveInput) {
        throw '-AllowMockLive requires -LiveInput and both explicit safety confirmations.'
    }

    Write-Host ''
    Write-Host '========== NELLY STARTUP ==========' -ForegroundColor Cyan
    Write-Host "Repository: $repoRoot"

    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw "Project interpreter not found: $python`nUse the existing .venv_perf environment; do not switch to .venv_ocr."
    }

    if (-not (Test-Path -LiteralPath $voicePackageCandidate -PathType Container)) {
        throw "Voice Agent package folder not found: $voicePackageCandidate"
    }
    $voicePackageRoot = (Resolve-Path -LiteralPath $voicePackageCandidate).Path

    $asrRunner = Join-Path $voicePackageRoot 'tools\run_qwencleo_asr.ps1'
    $asrModel = Join-Path $voicePackageRoot 'models\QwenCleo-ASR-GGUF\qwencleo-asr-q8_0.gguf'
    if (-not (Test-Path -LiteralPath $asrRunner -PathType Leaf)) {
        throw "QwenCleo runner not found: $asrRunner"
    }
    if (-not (Test-Path -LiteralPath $asrModel -PathType Leaf)) {
        throw "QwenCleo model not found: $asrModel"
    }

    # Verify imports using the exact interpreter that will run NELLY.
    & $python -c "import sys, langgraph, fastapi, uvicorn, pydantic, importlib.metadata as m; print('Python:', sys.executable); print('LangGraph:',m.version('langgraph'),next(iter(langgraph.__path__),langgraph.__file__)); print('FastAPI:',m.version('fastapi'),fastapi.__file__); print('Uvicorn:',m.version('uvicorn'),uvicorn.__file__); print('Pydantic:',m.version('pydantic'),pydantic.__file__)"
    if ($LASTEXITCODE -ne 0) {
        throw 'The .venv_perf interpreter is missing one or more required packages (LangGraph/FastAPI/Uvicorn).'
    }

    # Core voice configuration.
    $env:NELLY_VOICE_PACKAGE_ROOT = $voicePackageRoot
    $env:NELLY_ASR_ENABLED = '1'
    $env:NELLY_ASR_LANGUAGE = 'Arabic'
    $env:NELLY_ASR_TIMEOUT_SECONDS = '300'
    $env:NELLY_ASR_MAX_AUDIO_MB = '100'
    $env:NELLY_TTS_BASE_URL = 'http://127.0.0.1:8765'
    $env:NELLY_TTS_MODEL = 'voicetut-yasmin'
    $env:NELLY_TTS_DEFAULT_VOICE = 'yasmin'
    $env:NELLY_TTS_STREAMING_ENABLED = '1'
    $env:NELLY_TTS_TIMEOUT_SECONDS = '180'

    # TTS is enabled by default, but the VoiceTut process remains externally managed.
    if ($TextOnly) {
        $env:NELLY_TTS_ENABLED = '0'
    }
    else {
        $env:NELLY_TTS_ENABLED = '1'
    }

    # Existing Groq-compatible LLM configuration.
    $env:NELLY_LLM_BASE_URL = $LLMBaseUrl.TrimEnd('/')
    $env:NELLY_LLM_MODEL = $LLMModel
    $env:PYTHONUTF8 = '1'

    if ([string]::IsNullOrWhiteSpace($env:NELLY_LLM_API_KEY)) {
        $secureKey = Read-Host 'Enter your Groq API key (input is hidden)' -AsSecureString
        try {
            $keyPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
            $plainKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($keyPointer)
            if ([string]::IsNullOrWhiteSpace($plainKey)) {
                throw 'No API key was entered.'
            }
            $env:NELLY_LLM_API_KEY = $plainKey
        }
        finally {
            if ($keyPointer -ne [IntPtr]::Zero) {
                [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($keyPointer)
                $keyPointer = [IntPtr]::Zero
            }
            if ($null -ne $secureKey) {
                $secureKey.Dispose()
                $secureKey = $null
            }
            $plainKey = $null
        }
    }

    # Resolve the real provider in a safe environment first. A Mock backend remains
    # labelled Mock and needs a separate, narrow development opt-in plus two prompts.
    $env:NELLY_DRY_RUN = '1'
    $env:NELLY_LIVE_INPUT = '0'
    $env:NELLY_ALLOW_MOCK_LIVE = '0'
    $env:NELLY_MOCK_LIVE_PROFILE = ''
    $safetyProbe = @'
import json
import llm
from graph.safety_port import safety_status
print(json.dumps(safety_status()))
'@
    $safetyBase64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($safetyProbe))
    $safetyOutput = & $python -c "import base64; exec(base64.b64decode('$safetyBase64'))"
    if ($LASTEXITCODE -ne 0) { throw 'Could not resolve the configured Safety provider; NELLY was not started.' }
    $safetyJson = $safetyOutput | Where-Object { $_ -match '^\{' } | Select-Object -Last 1
    if (-not $safetyJson) { throw 'Safety provider probe returned no status; NELLY was not started.' }
    $safety = $safetyJson | ConvertFrom-Json

    if ($LiveInput) {
        if ($safety.mock) {
            if (-not $AllowMockLive) {
                throw 'Live startup refused: MockSafety is active. Use -LiveInput -AllowMockLive only for the restricted Notepad development profile.'
            }
            Write-Warning 'Safety: MOCK - RESTRICTED DEVELOPMENT LIVE. Only the authorized Notepad window and its verified Open/Save dialogs are in scope. Shell, other apps, deletion, system changes, network paths, and unapproved overwrites are blocked; edits to existing documents require separate approval.'
            $compatConfirmation = Read-Host 'Type ALLOW RESTRICTED MOCK LIVE to continue'
            if ($compatConfirmation -cne 'ALLOW RESTRICTED MOCK LIVE') {
                throw 'Restricted Mock Live compatibility was not confirmed.'
            }
        }
        else {
            if ($AllowMockLive) { throw '-AllowMockLive was requested, but the resolved provider is not MockSafety.' }
            if (-not $safety.live_safe) {
                throw "Live startup refused: the configured Safety provider is not valid ($($safety.reason))."
            }
        }

        $confirmation = Read-Host 'Type RUN-LIVE to enable actual mouse/keyboard actions'
        if ($confirmation -cne 'RUN-LIVE') { throw 'Live execution was not confirmed. NELLY was not started.' }
        $env:NELLY_DRY_RUN = '0'
        $env:NELLY_LIVE_INPUT = '1'
        if ($safety.mock) {
            $env:NELLY_ALLOW_MOCK_LIVE = '1'
            $env:NELLY_MOCK_LIVE_PROFILE = 'restricted_mock_live'
            $env:NELLY_EXECUTOR = 'desktop'
            & $python -c "from execution.executor_bridge import require; require(); print('Restricted Notepad executor: ready')"
            if ($LASTEXITCODE -ne 0) { throw 'Restricted Notepad mode requires the existing desktop executor and vision dependencies.' }
        }
    }
    else {
        $env:NELLY_DRY_RUN = '1'
        $env:NELLY_LIVE_INPUT = '0'
    }

    # Report VoiceTut readiness without trying to start/stop its process.
    if ($TextOnly) {
        Write-Host 'TTS: disabled by -TextOnly.' -ForegroundColor Yellow
    }
    else {
        try {
            $ttsHealth = Invoke-RestMethod -Uri "$($env:NELLY_TTS_BASE_URL)/health" -TimeoutSec 3
            $ttsModels = Invoke-RestMethod -Uri "$($env:NELLY_TTS_BASE_URL)/v1/models" -TimeoutSec 3
            $ttsModel = @($ttsModels.data | Where-Object { $_.id -eq $env:NELLY_TTS_MODEL -and $_.configured -ne $false } | Select-Object -First 1)
            if ($ttsHealth.status -eq 'ok' -and $ttsModel.Count -gt 0) {
                Write-Host "VoiceTut ready: health OK; model $($ttsModel[0].id) configured." -ForegroundColor Green
            }
            else {
                Write-Warning "VoiceTut responded, but the configured model $($env:NELLY_TTS_MODEL) is not ready. Text and ASR remain available."
            }
        }
        catch {
            Write-Warning "VoiceTut is not ready at $($env:NELLY_TTS_BASE_URL) (health/model check failed). Text and ASR remain available; speech output is unavailable. Details: $($_.Exception.Message)"
        }
    }

    # Avoid silently attaching to an unrelated process on the requested port.
    $listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if ($listeners.Count -gt 0) {
        $owners = ($listeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
        throw "Port $Port is already listening (PID: $owners). Inspect the process before starting another NELLY server."
    }

    Write-Host ''
    Write-Host 'NELLY configuration:' -ForegroundColor Cyan
    Write-Host "  Python:       $python"
    Write-Host "  Voice Agent:  $voicePackageRoot"
    Write-Host "  ASR:          enabled (QwenCleo)"
    Write-Host "  TTS:          $($env:NELLY_TTS_ENABLED) (VoiceTut external server)"
    Write-Host "  LLM endpoint: $($env:NELLY_LLM_BASE_URL)"
    Write-Host "  LLM model:    $($env:NELLY_LLM_MODEL)"
    if ($LiveInput -and $safety.mock) {
        Write-Host '  Safety:       MOCK - RESTRICTED DEVELOPMENT LIVE (verified Notepad window/dialog scope; live_safe=false)' -ForegroundColor Yellow
    }
    elseif ($LiveInput) {
        Write-Host "  Safety:       $($safety.provider); live_safe=true"
    }
    else {
        Write-Host "  Safety:       $($safety.provider); DRY RUN"
    }
    Write-Host "  Live input:   $($env:NELLY_LIVE_INPUT)"
    Write-Host "  Dry run:      $($env:NELLY_DRY_RUN)"
    Write-Host "  Frontend:     http://127.0.0.1:$Port"
    Write-Host ''
    Write-Host 'Starting NELLY. Press Ctrl+C in this window to stop the web server.' -ForegroundColor Green

    & $python -m uvicorn gateway.web_api:app --host 127.0.0.1 --port $Port
    $serverExitCode = $LASTEXITCODE
    if ($serverExitCode -ne 0) {
        throw "Uvicorn exited with code $serverExitCode"
    }
}
finally {
    # Restore all environment values, including the API key, to their prior state.
    foreach ($name in $managedEnvironment) {
        $oldValue = $previousEnvironment[$name]
        if ($null -eq $oldValue) {
            Remove-Item -Path "Env:$name" -ErrorAction SilentlyContinue
        }
        else {
            Set-Item -Path "Env:$name" -Value $oldValue
        }
    }

    Set-Location -LiteralPath $originalLocation.Path
    Write-Host 'NELLY launcher environment restored.' -ForegroundColor DarkGray
}
