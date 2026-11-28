#!/usr/bin/env pwsh
# Copyright (c) Microsoft Corporation.
# SPDX-License-Identifier: MIT
#Requires -Version 7.0

<#
.SYNOPSIS
Runs opt-in live Azure workflow smoke tests.
.DESCRIPTION
Runs the live workflow test suites with Azure CLI fallback. SMTP testing is
disabled unless -SendSmtpTest is explicitly supplied.
.PARAMETER RepoRoot
Repository root directory.
.PARAMETER SendSmtpTest
Send one explicitly confirmed SMTP connectivity test after the workflow tests.
.PARAMETER BaselinePath
Append privacy-safe live-run evidence to this JSONL file.
.PARAMETER JUnitPath
Write pytest JUnit XML to this temporary path.
.EXAMPLE
./scripts/Invoke-LiveWorkflowSmoke.ps1
.EXAMPLE
./scripts/Invoke-LiveWorkflowSmoke.ps1 -SendSmtpTest
.NOTES
Requires .env configuration and Azure CLI authentication.
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [string]$RepoRoot = (git rev-parse --show-toplevel 2>$null),

    [Parameter(Mandatory = $false)]
    [switch]$SendSmtpTest
,
    [Parameter(Mandatory = $false)]
    [string]$BaselinePath = (Join-Path $RepoRoot 'test-artifacts/live-workflow-baseline.jsonl'),

    [Parameter(Mandatory = $false)]
    [string]$JUnitPath = (Join-Path $env:TEMP ("hitl-live-workflow-{0}.xml" -f (Get-Date -Format 'yyyyMMdd-HHmmss')))
)

$ErrorActionPreference = 'Stop'

if (-not $RepoRoot) {
    throw 'Unable to determine the repository root.'
}

$python = Join-Path $RepoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw "Virtual environment Python not found: $python"
}

$previousLiveSetting = $env:RUN_LIVE_WORKFLOW_TESTS
$env:RUN_LIVE_WORKFLOW_TESTS = '1'
$pytestExitCode = 0
try {
    & $python -m pytest -q `
        (Join-Path $RepoRoot 'tests\test_workflows_integration.py') `
        (Join-Path $RepoRoot 'tests\test_handoff_magentic_integration.py') `
        --junitxml=$JUnitPath
    $pytestExitCode = $LASTEXITCODE
}
finally {
    if ($null -eq $previousLiveSetting) {
        Remove-Item Env:RUN_LIVE_WORKFLOW_TESTS -ErrorAction SilentlyContinue
    }
    else {
        $env:RUN_LIVE_WORKFLOW_TESTS = $previousLiveSetting
    }
}

$reportScript = Join-Path $RepoRoot 'scripts\record_live_smoke_result.py'
& $python $reportScript `
    --junit $JUnitPath `
    --baseline $BaselinePath `
    --source local `
    --exit-code $pytestExitCode
$recordExitCode = $LASTEXITCODE

if (Test-Path $JUnitPath) {
    Remove-Item $JUnitPath -Force
}

if ($recordExitCode -ne 0) {
    throw "Unable to record the live workflow baseline."
}
if ($pytestExitCode -ne 0) {
    throw "Live workflow smoke tests failed with exit code $pytestExitCode."
}

if ($SendSmtpTest) {
    $confirmation = Read-Host 'Send one live SMTP test? Type SEND to confirm'
    if ($confirmation -ne 'SEND') {
        Write-Host 'SMTP test not sent.'
        return
    }

    $smtpCode = @'
from dotenv import load_dotenv
load_dotenv('.env')
from workflows import WorkflowConfig
from workflows.approval_workflow import send_smtp_message

config = WorkflowConfig.from_env()
send_smtp_message(
    config,
    'HITL live SMTP test',
    'This is a live SMTP connectivity test from the Human-in-the-Loop dashboard. No workflow output is included.',
)
print('SMTP test accepted by server')
'@
    & $python -c $smtpCode
}
