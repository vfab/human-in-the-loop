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
try {
    & $python -m pytest -q `
        (Join-Path $RepoRoot 'tests\test_workflows_integration.py') `
        (Join-Path $RepoRoot 'tests\test_handoff_magentic_integration.py')
    if ($LASTEXITCODE -ne 0) {
        throw "Live workflow smoke tests failed with exit code $LASTEXITCODE."
    }
}
finally {
    if ($null -eq $previousLiveSetting) {
        Remove-Item Env:RUN_LIVE_WORKFLOW_TESTS -ErrorAction SilentlyContinue
    }
    else {
        $env:RUN_LIVE_WORKFLOW_TESTS = $previousLiveSetting
    }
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
