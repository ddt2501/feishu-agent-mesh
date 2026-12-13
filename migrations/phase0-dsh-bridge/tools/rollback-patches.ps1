#requires -Version 5.1
<#
.SYNOPSIS
    Roll the DSH im-connect patch chain back to pristine 1.0.58.

.DESCRIPTION
    Applies the patches in reverse order with:
        git -c core.autocrlf=false apply -R -p1
    and verifies the SHA-256 of six tracked files after every step. The final
    state must be byte-identical to 1.0.58, with lib/engine/peer-mesh.js absent.

    This script never deletes state files. See the reminder printed at the end.

.PARAMETER Base
    Directory containing the patched plugin copy (modified in place).

.PARAMETER BackupRoot
    Directory containing the patch work directories (a2d-work, dsh1c-work, ...).

.PARAMETER From
    Current checkpoint to roll back from. Default: DSH-2f.

.PARAMETER DryRun
    Validate the current state, print the reverse plan, do not modify files.

.PARAMETER Force
    Skip the current-state hash check. Use only for controlled recovery.

.PARAMETER StrictPatchChecksum
    Treat a patch-file checksum mismatch as an error (default: warning).

.EXAMPLE
    pwsh -NoProfile -File ./tools/rollback-patches.ps1 -Base <PLUGIN_COPY> -BackupRoot <DSH_BACKUP_DIR> -From DSH-2f

.NOTES
    Exit codes:
      0  rollback completed and the baseline hashes matched
      2  usage / path / patch file problem
      3  -Base does not match the expected -From state (use -Force to override)
      4  git not found
      5  git apply -R rejected a patch
      6  post-step file hash mismatch
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Base,
    [Parameter(Mandatory = $true)][string]$BackupRoot,
    [ValidateSet('A2', 'DSH-1c', 'DSH-2', 'DSH-2b', 'DSH-2c', 'DSH-2d', 'DSH-2e', 'DSH-2f')]
    [string]$From = 'DSH-2f',
    [switch]$DryRun,
    [switch]$Force,
    [switch]$StrictPatchChecksum
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# ---------------------------------------------------------------------------
# Expected state table (SHA-256, upper case). $null means "file must not exist".
# Keep in sync with replay-patches.ps1 / verify-install.ps1.
# ---------------------------------------------------------------------------
$script:FileList = @(
    'lib/engine/peer-mesh.js',
    'lib/engine/router.js',
    'lib/engine/gateway.js',
    'lib/engine/chat-commands.js',
    'lib/channels/feishu.js',
    'lib/index.js'
)

$script:Stages = [ordered]@{
    '1.0.58' = [ordered]@{
        'lib/engine/peer-mesh.js'    = $null
        'lib/engine/router.js'       = '97E21DE1D32EC813F23F338D27679A4B0551BD716996BA6D609588CEDD83E2A0'
        'lib/engine/gateway.js'      = 'DB36BCF86C603C39F264B20F27ACC517F013F47F547529099A98F32855CBCA2B'
        'lib/engine/chat-commands.js'= 'CD7207180AD0800A732020E9F59648C8085D64B12C00B25E619FC174CFBBA62B'
        'lib/channels/feishu.js'     = 'DA146170DC25C9C739ABAABCC07F3B10366D67C74B9B654AEA06F5EC492D7284'
        'lib/index.js'               = '8BF2873A8BE270329FFFF03278E37EA794847EF22CA4EFE98D7736F16801390C'
    }
    'A2' = [ordered]@{
        'lib/engine/peer-mesh.js'    = $null
        'lib/engine/router.js'       = '97E21DE1D32EC813F23F338D27679A4B0551BD716996BA6D609588CEDD83E2A0'
        'lib/engine/gateway.js'      = '0E2419743BFC576146522C4AFCBCA38198147F1E1C2A88E3B8596371DF91EF20'
        'lib/engine/chat-commands.js'= 'CD7207180AD0800A732020E9F59648C8085D64B12C00B25E619FC174CFBBA62B'
        'lib/channels/feishu.js'     = '19BA848A002A93D8687F7BD78E7E95983D0927DCD2609408EB28E974C3EE97B6'
        'lib/index.js'               = '8BF2873A8BE270329FFFF03278E37EA794847EF22CA4EFE98D7736F16801390C'
    }
    'DSH-1c' = [ordered]@{
        'lib/engine/peer-mesh.js'    = '6C601301D191AB82FB40BBBF6F94E0BCABB0EC7260931BC59BEA7E3F98D97209'
        'lib/engine/router.js'       = '97E21DE1D32EC813F23F338D27679A4B0551BD716996BA6D609588CEDD83E2A0'
        'lib/engine/gateway.js'      = '33A18CA834ADD9E8242B2F86A8C518BBECE35A9C9F019BF70E9F3B901D374A90'
        'lib/engine/chat-commands.js'= 'CD7207180AD0800A732020E9F59648C8085D64B12C00B25E619FC174CFBBA62B'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = '8BF2873A8BE270329FFFF03278E37EA794847EF22CA4EFE98D7736F16801390C'
    }
    'DSH-2' = [ordered]@{
        'lib/engine/peer-mesh.js'    = '0BC43197E89A544FAB170A8843B485614F76720BD968395A7C5D39387F894353'
        'lib/engine/router.js'       = '69CB9CB4F1ACDCE83FA8D3C7A76376098748DB29CBE98F306EEB3958E100BE8B'
        'lib/engine/gateway.js'      = '3661D585491BE7A5A6FC312ED8D3AE165E7109E96780E83D2BB88FD0C8FA8E1F'
        'lib/engine/chat-commands.js'= 'CD7207180AD0800A732020E9F59648C8085D64B12C00B25E619FC174CFBBA62B'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = 'E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930'
    }
    'DSH-2b' = [ordered]@{
        'lib/engine/peer-mesh.js'    = '3DCD548F98712474ABDF80A905E4A3C01BD19AC6940A473DE507C05C7A04D24A'
        'lib/engine/router.js'       = '51935BA9A5DE0C29F9D07894221ADE43354B15923652D282220703E390E3D912'
        'lib/engine/gateway.js'      = 'B0E299A49F182D0F33A54EB07A851D8A17EE0E659FC6A24F433A954768A648BE'
        'lib/engine/chat-commands.js'= '8C72BB47A6CDC760414B3E9946F60101607C4497C95B167100445B54D1A8AE91'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = 'E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930'
    }
    'DSH-2c' = [ordered]@{
        'lib/engine/peer-mesh.js'    = '0793361C7B16E68FEBDA46F5D5F1AB76E14493EEC245976B37566BEF008E5344'
        'lib/engine/router.js'       = 'BF1F632E8A7EFAFDC5EA618D1D01343F974AF92DFDBCD134772948998E951083'
        'lib/engine/gateway.js'      = '3B34F986592D2BD716996CCF1DCF2BC943FFC7D0C8D5E663BA54D8DD4497D4C0'
        'lib/engine/chat-commands.js'= 'B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = 'E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930'
    }
    'DSH-2d' = [ordered]@{
        'lib/engine/peer-mesh.js'    = '2AFCC18CE75382F1D430E3CBBA20F9B24BE8A1B75E4EF679F67C46BC2B4F926A'
        'lib/engine/router.js'       = 'C95DD8B048FAC2832F1328D80F8B73771E160674F21BE057B4B05D2AE922E2EC'
        'lib/engine/gateway.js'      = '1EAD3DF9C417183DC6760111E2B5281CA308607EBCB795CF662E4B280F4AFC1A'
        'lib/engine/chat-commands.js'= 'B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = 'E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930'
    }
    'DSH-2e' = [ordered]@{
        'lib/engine/peer-mesh.js'    = 'B5D0FB8C72E3E6FE463AC82D845AD28FC787F4B0119A6BC1470D6D09EE772CCB'
        'lib/engine/router.js'       = '30F2D07B34515E1B49E527BA5FDF45E86FF3CF26E2656EBEC982692DE0837928'
        'lib/engine/gateway.js'      = '86C05887985EFA14FF44DF8D0712E11DEFBB526E13784CD5305C6CFD618FEC8E'
        'lib/engine/chat-commands.js'= 'B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = 'E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930'
    }
    'DSH-2f' = [ordered]@{
        'lib/engine/peer-mesh.js'    = 'B5D0FB8C72E3E6FE463AC82D845AD28FC787F4B0119A6BC1470D6D09EE772CCB'
        'lib/engine/router.js'       = '32954C6AE7C41565A6CE570327B3067ECCCC778F51F51381574B82C1D50D02DE'
        'lib/engine/gateway.js'      = '86C05887985EFA14FF44DF8D0712E11DEFBB526E13784CD5305C6CFD618FEC8E'
        'lib/engine/chat-commands.js'= 'B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = 'E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930'
    }
}

$script:Steps = @(
    [pscustomobject]@{ Stage = 'A2';     Pre = '1.0.58'; WorkDir = 'a2d-work';   Patch = 'patch-full-vs-baseline.diff'; PatchSha = '4EB1BBF9FFB1E3E9B3EEAB61DC20C916EF94B684EBA6A27F2D48A7A1E7E2C2B3' }
    [pscustomobject]@{ Stage = 'DSH-1c'; Pre = '1.0.58'; WorkDir = 'dsh1c-work'; Patch = 'patch-full-vs-baseline.diff'; PatchSha = 'A75EA3610B2D0759B99AB582A428C9C80143D77EC36EF2B624651688D88FFBBC' }
    [pscustomobject]@{ Stage = 'DSH-2';  Pre = 'DSH-1c'; WorkDir = 'dsh2-work';  Patch = 'patch.diff'; PatchSha = '4E2F05CAA581FEDB50ECA90AA5BB08AA9C2A6DDC7ED5ED588F1C70C29C080B7C' }
    [pscustomobject]@{ Stage = 'DSH-2b'; Pre = 'DSH-2';  WorkDir = 'dsh2b-work'; Patch = 'patch.diff'; PatchSha = '93B2D7CC2DE4FC4EF542CEE982F7D17D59625BD570DAB0006735E13C941FF135' }
    [pscustomobject]@{ Stage = 'DSH-2c'; Pre = 'DSH-2b'; WorkDir = 'dsh2c-work'; Patch = 'patch.diff'; PatchSha = '0D5ED7230F22DF9EFC8AE0C6C558CEB69480FE1634DDD9BD100313B86F7032C9' }
    [pscustomobject]@{ Stage = 'DSH-2d'; Pre = 'DSH-2c'; WorkDir = 'dsh2d-work'; Patch = 'patch.diff'; PatchSha = '512252E53A1D0A555F2D892440A3F9EACD552F142BC79F4BA60C3012A05A916A' }
    [pscustomobject]@{ Stage = 'DSH-2e'; Pre = 'DSH-2d'; WorkDir = 'dsh2e-work'; Patch = 'patch.diff'; PatchSha = 'A7E0C95E29916757327A01D61D60B62A33A17148A65B630ED0E8561E158B3024' }
    [pscustomobject]@{ Stage = 'DSH-2f'; Pre = 'DSH-2e'; WorkDir = 'dsh2f-work'; Patch = 'patch.diff'; PatchSha = '851F43D83DABC7569C7D52CBFDB8316A5A4F61E1ED37142264D7913E88F75D33' }
)

function Write-Fail {
    param([int]$Code, [string]$Message)
    Write-Host ''
    Write-Host "FAILED: $Message" -ForegroundColor Red
    exit $Code
}

function Get-RelativeFullPath {
    param([string]$Root, [string]$Relative)
    $native = $Relative -replace '/', [string][System.IO.Path]::DirectorySeparatorChar
    return (Join-Path $Root $native)
}

function Get-StageStatus {
    param([string]$Root, [string]$Stage)
    $expected = $script:Stages[$Stage]
    if ($null -eq $expected) { throw "unknown stage: $Stage" }
    $failures = New-Object System.Collections.Generic.List[string]
    foreach ($relative in $script:FileList) {
        $want = $expected[$relative]
        $full = Get-RelativeFullPath -Root $Root -Relative $relative
        $exists = Test-Path -LiteralPath $full -PathType Leaf
        if ($null -eq $want) {
            if ($exists) { $failures.Add("unexpected file present: $relative") }
        }
        elseif (-not $exists) {
            $failures.Add("missing file: $relative")
        }
        else {
            $actual = (Get-FileHash -LiteralPath $full -Algorithm SHA256).Hash
            if ($actual -ne $want) {
                $failures.Add("hash mismatch: $relative`n    expected $want`n    actual   $actual")
            }
        }
    }
    return [pscustomobject]@{ Stage = $Stage; Failures = $failures.ToArray() }
}

function Invoke-GitApplyReverse {
    param([string]$Root, [string]$PatchPath, [switch]$Check)
    $flags = New-Object System.Collections.Generic.List[string]
    $flags.Add('-c'); $flags.Add('core.autocrlf=false')
    $flags.Add('apply'); $flags.Add('-p1'); $flags.Add('--whitespace=nowarn'); $flags.Add('-R')
    if ($Check) { $flags.Add('--check') }
    $flags.Add($PatchPath)

    Push-Location -LiteralPath $Root
    try {
        $saved = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            if ($env:OS -eq 'Windows_NT') {
                $parts = @('git')
                foreach ($flag in $flags) {
                    if ($flag -eq $PatchPath) { $parts += ('"' + $flag + '"') }
                    else { $parts += $flag }
                }
                $commandLine = ($parts -join ' ') + ' 2>&1'
                $raw = & cmd.exe /d /c $commandLine
            }
            else {
                $gitArgs = @()
                foreach ($flag in $flags) { $gitArgs += $flag }
                $raw = & git @gitArgs 2>&1
            }
            $code = $LASTEXITCODE
        }
        finally {
            $ErrorActionPreference = $saved
        }
    }
    finally {
        Pop-Location
    }
    $lines = @()
    if ($null -ne $raw) {
        foreach ($item in @($raw)) { $lines += ($item | Out-String).TrimEnd() }
    }
    return [pscustomobject]@{ ExitCode = $code; Output = ($lines -join "`n").Trim() }
}

function Write-CurrentHashes {
    param([string]$Root, [string]$Stage)
    $expected = $script:Stages[$Stage]
    foreach ($relative in $script:FileList) {
        $full = Get-RelativeFullPath -Root $Root -Relative $relative
        if (Test-Path -LiteralPath $full -PathType Leaf) {
            $actual = (Get-FileHash -LiteralPath $full -Algorithm SHA256).Hash
        }
        else {
            $actual = '<absent>'
        }
        Write-Host ("  {0,-31} {1}" -f $relative, $actual)
    }
}

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------
Write-Host '== rollback-patches: ' -NoNewline
Write-Host $From -NoNewline
Write-Host ' -> 1.0.58'

if (-not (Test-Path -LiteralPath $Base -PathType Container)) {
    Write-Fail 2 "-Base is not a directory: $Base"
}
try { $basePath = (Resolve-Path -LiteralPath $Base).Path }
catch { Write-Fail 2 "cannot resolve -Base: $Base" }
if (-not (Test-Path -LiteralPath $BackupRoot -PathType Container)) {
    Write-Fail 2 "-BackupRoot is not a directory: $BackupRoot"
}
try { $backupPath = (Resolve-Path -LiteralPath $BackupRoot).Path }
catch { Write-Fail 2 "cannot resolve -BackupRoot: $BackupRoot" }
if (-not (Test-Path -LiteralPath (Join-Path $basePath 'lib/index.js') -PathType Leaf)) {
    Write-Fail 2 "-Base does not look like an im-connect package (missing lib/index.js): $basePath"
}

$git = Get-Command git -CommandType Application -ErrorAction SilentlyContinue
if ($null -eq $git) {
    Write-Host 'git was not found on PATH. Install Git for Windows (or portable git) and re-run.' -ForegroundColor Red
    Write-Host 'Manual fallback: cd <PLUGIN_COPY>; git -c core.autocrlf=false apply -R -p1 <patch> (reverse order).'
    exit 4
}

$current = Get-StageStatus -Root $basePath -Stage $From
if ($current.Failures.Count -gt 0) {
    if (-not $Force) {
        Write-Host ''
        Write-Host ("-Base does not match the expected {0} state:" -f $From) -ForegroundColor Red
        foreach ($failure in $current.Failures) { Write-Host "  $failure" -ForegroundColor Red }
        Write-Host ''
        Write-Host 'Hash details:'
        Write-CurrentHashes -Root $basePath -Stage $From
        Write-Fail 3 "pass -From with the real checkpoint, restore a copy, or use -Force."
    }
    Write-Host 'WARNING: -Force is set; current-state check skipped.' -ForegroundColor Yellow
}

$fromIndex = -1
for ($i = 0; $i -lt $script:Steps.Count; $i++) {
    if ($script:Steps[$i].Stage -eq $From) { $fromIndex = $i; break }
}
if ($fromIndex -lt 0) { Write-Fail 2 "unknown -From value: $From" }

if ($From -eq 'A2') { $forward = @($script:Steps[0]) }
else { $forward = @($script:Steps[1..$fromIndex]) }
$reverse = @()
for ($i = $forward.Count - 1; $i -ge 0; $i--) { $reverse += $forward[$i] }

Write-Host ''
Write-Host ("Plan: {0} reverse step(s)" -f $reverse.Count)

$stepNumber = 0
foreach ($step in $reverse) {
    $stepNumber++
    $patchPath = Join-Path (Join-Path $backupPath $step.WorkDir) $step.Patch
    if (-not (Test-Path -LiteralPath $patchPath -PathType Leaf)) {
        Write-Fail 2 "patch file not found: $patchPath"
    }
    $patchSha = (Get-FileHash -LiteralPath $patchPath -Algorithm SHA256).Hash
    $shaMark = 'OK'
    if ($patchSha -ne $step.PatchSha) {
        $shaMark = 'MISMATCH'
        if ($StrictPatchChecksum) {
            Write-Fail 2 "patch checksum mismatch: $patchPath (expected $($step.PatchSha), actual $patchSha)"
        }
    }
    Write-Host ("  [{0}/{1}] -{2}  <- {3}/{4}  [{5}]" -f $stepNumber, $reverse.Count, $step.Stage, $step.WorkDir, $step.Patch, $shaMark)
    if ($shaMark -eq 'MISMATCH') {
        Write-Host '         WARNING: patch file differs from the measured artifact.' -ForegroundColor Yellow
    }

    if (-not $DryRun) {
        $check = Invoke-GitApplyReverse -Root $basePath -PatchPath $patchPath -Check
        if ($check.ExitCode -ne 0) {
            if ($check.Output) { Write-Host $check.Output -ForegroundColor Red }
            Write-Fail 5 "git apply -R --check rejected $($step.Stage) (exit $($check.ExitCode))."
        }
        $apply = Invoke-GitApplyReverse -Root $basePath -PatchPath $patchPath
        if ($apply.ExitCode -ne 0) {
            if ($apply.Output) { Write-Host $apply.Output -ForegroundColor Red }
            Write-Fail 5 "git apply -R failed for $($step.Stage) (exit $($apply.ExitCode))."
        }
        $status = Get-StageStatus -Root $basePath -Stage $step.Pre
        if ($status.Failures.Count -gt 0) {
            Write-Host ''
            Write-Host ("Post-step verification failed; expected state {0}:" -f $step.Pre) -ForegroundColor Red
            foreach ($failure in $status.Failures) { Write-Host "  $failure" -ForegroundColor Red }
            Write-Fail 6 "hash verification failed after reversing $($step.Stage)."
        }
        Write-Host ("         reverse ok; 6/6 file hashes match {0}" -f $step.Pre) -ForegroundColor Green
    }
}

if ($DryRun) {
    Write-Host ''
    Write-Host 'Dry run: no files were modified.'
    exit 0
}

$final = Get-StageStatus -Root $basePath -Stage '1.0.58'
if ($final.Failures.Count -gt 0) {
    Write-Host 'Final baseline verification failed:' -ForegroundColor Red
    foreach ($failure in $final.Failures) { Write-Host "  $failure" -ForegroundColor Red }
    exit 6
}

Write-Host ''
Write-Host 'Rollback complete: pristine 1.0.58 hashes verified; lib/engine/peer-mesh.js is absent.' -ForegroundColor Green
Write-Host ''
Write-Host 'Manual follow-up (state is never deleted by this script):'
Write-Host '  1. Restart DSH so the old plugin code is loaded.'
Write-Host '  2. auto_relay_enabled is forced back to false when the plugin loads;'
Write-Host '     running /relay off before rollback is still recommended.'
Write-Host '  3. State lives under <DSH_STATE_DIR> (next to the plugin state):'
Write-Host '       peer-mesh.json   relay roster/config; delete only if you intend to drop relay configuration'
Write-Host '       sessions.json    peer records and history:<old> entries; old code can read it,'
Write-Host '                        but peer sessions become visible as ordinary sessions'
Write-Host '     Preferred order: /relay reset for each peer chat while DSH-2f is still loaded, then roll back.'
exit 0
