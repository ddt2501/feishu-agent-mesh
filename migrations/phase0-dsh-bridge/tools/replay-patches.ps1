#requires -Version 5.1
<#
.SYNOPSIS
    Replay the DSH im-connect patch chain onto a pristine 1.0.58 plugin copy.

.DESCRIPTION
    Applies the local peer-mesh patch chain in order and verifies, after every
    step:
      1. the SHA-256 of six tracked files;
      2. that the step changed NOTHING under -Base outside that step's known
         file list (a tampered patch cannot touch other files unnoticed).

    Patch artifacts are fail-closed: the SHA-256 of every patch file is checked
    BEFORE the first apply, and a mismatch aborts with exit 2. Local debugging
    can bypass the check with -SkipPatchChecksum (or -Force); both print a loud
    warning and are not meant for production replay.

    git is invoked directly (no shell). Before any git call the script sets
    GIT_CEILING_DIRECTORIES to the parent of -Base and refuses to run if git
    still resolves a work tree that is not -Base itself, so a copy that happens
    to live inside another repository can never rewrite the parent repository.

    Chain (recommended):
        1.0.58 --(dsh1c full)--> DSH-1c --(dsh2)--> ... --(dsh2f)--> DSH-2f

    Alternative (legacy checkpoint, terminal):
        1.0.58 --(a2 full)--> A2
    A2 cannot be continued with the DSH-2 chain; use a fresh copy plus the
    DSH-1c full patch instead.

    Patch application uses:
        git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -p1
    git is the only external tool required. All paths are parameters; nothing
    outside -Base is modified.

.PARAMETER Base
    Directory containing a pristine 1.0.58 copy of @michengai/dsh-im-connect
    (the copy is modified in place). It must not live inside another git work
    tree.

.PARAMETER BackupRoot
    Directory that contains the patch work directories:
    a2d-work, dsh1c-work, dsh2-work, dsh2b-work, ... dsh2f-work.

.PARAMETER To
    Target checkpoint. Default: DSH-2f.

.PARAMETER DryRun
    Validate the base, patch files and checksums, print the plan, do not apply.

.PARAMETER Force
    Skip the pristine-1.0.58 check on -Base AND the patch-checksum check.
    Controlled recovery / debugging only.

.PARAMETER SkipPatchChecksum
    Skip the patch-file SHA-256 check (local debugging only). A patch that
    differs from the measured artifact can still corrupt -Base; the per-step
    "no unexpected files" check remains active either way.

.EXAMPLE
    pwsh -NoProfile -File ./tools/replay-patches.ps1 -Base <PLUGIN_COPY> -BackupRoot <DSH_BACKUP_DIR> -To DSH-2f

.EXAMPLE
    pwsh -NoProfile -File ./tools/replay-patches.ps1 -Base <PLUGIN_COPY> -BackupRoot <DSH_BACKUP_DIR> -To DSH-1c -DryRun

.NOTES
    Exit codes:
      0  replay completed and every step hash matched
      2  usage / path / patch file problem / patch checksum mismatch
         (fail-closed) / foreign git work tree above -Base
      3  -Base is not a pristine 1.0.58 copy (use -Force to override)
      4  git not found
      5  git apply rejected a patch
      6  post-step verification failed (hashes or unexpected file changes)
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Base,
    [Parameter(Mandatory = $true)][string]$BackupRoot,
    [ValidateSet('A2', 'DSH-1c', 'DSH-2', 'DSH-2b', 'DSH-2c', 'DSH-2d', 'DSH-2e', 'DSH-2f')]
    [string]$To = 'DSH-2f',
    [switch]$DryRun,
    [switch]$Force,
    [switch]$SkipPatchChecksum
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# ---------------------------------------------------------------------------
# Expected state table (SHA-256, upper case). $null means "file must not exist".
# Measured by a full replay; do not edit without re-running SELFTEST.md.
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

# Patch steps. Pre = expected state before the step; Stage = after the step.
# Files = the only paths this step may create/modify/delete under -Base. Any
# other change is treated as tampering and aborts with exit 6.
$script:Steps = @(
    [pscustomobject]@{ Stage = 'A2';     Pre = '1.0.58'; WorkDir = 'a2d-work';   Patch = 'patch-full-vs-baseline.diff'; PatchSha = '4EB1BBF9FFB1E3E9B3EEAB61DC20C916EF94B684EBA6A27F2D48A7A1E7E2C2B3'; Note = 'A2 group history (legacy checkpoint)'; Files = @('lib/channels/feishu.js', 'lib/engine/gateway.js') }
    [pscustomobject]@{ Stage = 'DSH-1c'; Pre = '1.0.58'; WorkDir = 'dsh1c-work'; Patch = 'patch-full-vs-baseline.diff'; PatchSha = 'A75EA3610B2D0759B99AB582A428C9C80143D77EC36EF2B624651688D88FFBBC'; Note = 'DSH-1c = A2 + DSH-1 (full vs 1.0.58)'; Files = @('lib/channels/feishu.js', 'lib/engine/gateway.js', 'lib/engine/peer-mesh.js') }
    [pscustomobject]@{ Stage = 'DSH-2';  Pre = 'DSH-1c'; WorkDir = 'dsh2-work';  Patch = 'patch.diff'; PatchSha = '4E2F05CAA581FEDB50ECA90AA5BB08AA9C2A6DDC7ED5ED588F1C70C29C080B7C'; Note = 'peer read-only session + auto relay hard gate'; Files = @('lib/engine/peer-mesh.js', 'lib/engine/router.js', 'lib/engine/gateway.js', 'lib/index.js') }
    [pscustomobject]@{ Stage = 'DSH-2b'; Pre = 'DSH-2';  WorkDir = 'dsh2b-work'; Patch = 'patch.diff'; PatchSha = '93B2D7CC2DE4FC4EF542CEE982F7D17D59625BD570DAB0006735E13C941FF135'; Note = '4 blockers + 9 majors'; Files = @('lib/engine/chat-commands.js', 'lib/engine/gateway.js', 'lib/engine/peer-mesh.js', 'lib/engine/router.js') }
    [pscustomobject]@{ Stage = 'DSH-2c'; Pre = 'DSH-2b'; WorkDir = 'dsh2c-work'; Patch = 'patch.diff'; PatchSha = '0D5ED7230F22DF9EFC8AE0C6C558CEB69480FE1634DDD9BD100313B86F7032C9'; Note = 'M1/M3/M4/M5 + B1/B2/M9 closure'; Files = @('lib/engine/chat-commands.js', 'lib/engine/gateway.js', 'lib/engine/peer-mesh.js', 'lib/engine/router.js') }
    [pscustomobject]@{ Stage = 'DSH-2d'; Pre = 'DSH-2c'; WorkDir = 'dsh2d-work'; Patch = 'patch.diff'; PatchSha = '512252E53A1D0A555F2D892440A3F9EACD552F142BC79F4BA60C3012A05A916A'; Note = 'audit round 3 remaining items'; Files = @('lib/engine/gateway.js', 'lib/engine/peer-mesh.js', 'lib/engine/router.js') }
    [pscustomobject]@{ Stage = 'DSH-2e'; Pre = 'DSH-2d'; WorkDir = 'dsh2e-work'; Patch = 'patch.diff'; PatchSha = 'A7E0C95E29916757327A01D61D60B62A33A17148A65B630ED0E8561E158B3024'; Note = 'last 3 blockers + 1 major'; Files = @('lib/engine/gateway.js', 'lib/engine/peer-mesh.js', 'lib/engine/router.js') }
    [pscustomobject]@{ Stage = 'DSH-2f'; Pre = 'DSH-2e'; WorkDir = 'dsh2f-work'; Patch = 'patch.diff'; PatchSha = '851F43D83DABC7569C7D52CBFDB8316A5A4F61E1ED37142264D7913E88F75D33'; Note = 'archived peer auto-rebuild + reset archive fallback'; Files = @('lib/engine/router.js') }
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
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

# Every hash read is fail-closed: an IO problem is a usage/path error (exit 2),
# never a silent "no mismatch".
function Get-Sha256 {
    param([string]$Path)
    try {
        return (Get-FileHash -LiteralPath $Path -Algorithm SHA256 -ErrorAction Stop).Hash
    }
    catch {
        Write-Fail 2 ("cannot read/hash file: {0}`n  {1}" -f $Path, $_.Exception.Message)
    }
}

function Get-StageStatus {
    param([string]$Root, [string]$Stage)
    $expected = $script:Stages[$Stage]
    if ($null -eq $expected) {
        throw "unknown stage: $Stage"
    }
    $failures = New-Object System.Collections.Generic.List[string]
    foreach ($relative in $script:FileList) {
        $want = $expected[$relative]
        $full = Get-RelativeFullPath -Root $Root -Relative $relative
        $exists = Test-Path -LiteralPath $full
        if ($null -eq $want) {
            if ($exists) { $failures.Add("unexpected file present: $relative") }
        }
        elseif (-not $exists) {
            $failures.Add("missing file: $relative")
        }
        else {
            $actual = Get-Sha256 -Path $full
            if ($actual -ne $want) {
                $failures.Add("hash mismatch: $relative`n    expected $want`n    actual   $actual")
            }
        }
    }
    return [pscustomobject]@{ Stage = $Stage; Failures = $failures.ToArray() }
}

# Content snapshot of every file under -Base (except .git internals).
# Used to prove a patch touched nothing outside its declared file list.
function Get-TreeSnapshot {
    param([string]$Root)
    $map = @{}
    $files = @()
    try {
        $files = @(Get-ChildItem -LiteralPath $Root -Recurse -File -Force -ErrorAction Stop)
    }
    catch {
        Write-Fail 2 ("cannot enumerate -Base: {0}`n  {1}" -f $Root, $_.Exception.Message)
    }
    foreach ($file in $files) {
        $relative = $file.FullName.Substring($Root.Length).TrimStart([char[]]@('\', '/'))
        $relative = $relative -replace '\\', '/'
        # .git internals are not part of the package and may be touched by git
        # itself; every other file under -Base must be accounted for.
        if ($relative -match '(^|/)\.git/') { continue }
        $map[$relative] = Get-Sha256 -Path $file.FullName
    }
    return $map
}

function Get-TreeDelta {
    param([hashtable]$Before, [hashtable]$After)
    $changed = @()
    foreach ($relative in $After.Keys) {
        if (-not $Before.ContainsKey($relative)) {
            $changed += [pscustomobject]@{ Op = 'added'; Path = $relative }
        }
        elseif ($Before[$relative] -ne $After[$relative]) {
            $changed += [pscustomobject]@{ Op = 'modified'; Path = $relative }
        }
    }
    foreach ($relative in $Before.Keys) {
        if (-not $After.ContainsKey($relative)) {
            $changed += [pscustomobject]@{ Op = 'deleted'; Path = $relative }
        }
    }
    return @($changed | Sort-Object -Property Path)
}

function Test-SamePath {
    param([string]$Left, [string]$Right)
    try {
        $l = [System.IO.Path]::GetFullPath($Left).TrimEnd([char[]]@('\', '/'))
        $r = [System.IO.Path]::GetFullPath($Right).TrimEnd([char[]]@('\', '/'))
    }
    catch {
        return $false
    }
    if ($env:OS -eq 'Windows_NT') {
        return [string]::Equals($l, $r, [System.StringComparison]::OrdinalIgnoreCase)
    }
    return [string]::Equals($l, $r, [System.StringComparison]::Ordinal)
}

# Single git invocation path. No shell, no cmd.exe: arguments are passed as an
# array, so paths with spaces or quotes are safe on PS5.1 and PS7 alike.
# GIT_CEILING_DIRECTORIES is injected for the child process only.
function Invoke-Git {
    param([string]$Root, [string]$Ceiling, [string[]]$Arguments)
    $savedCeiling = $null
    $hadCeiling = $false
    if (Test-Path -LiteralPath Env:GIT_CEILING_DIRECTORIES) {
        $savedCeiling = $env:GIT_CEILING_DIRECTORIES
        $hadCeiling = $true
    }
    $savedPreference = $ErrorActionPreference
    $raw = $null
    $code = -1
    $env:GIT_CEILING_DIRECTORIES = $Ceiling
    $ErrorActionPreference = 'Continue'
    Push-Location -LiteralPath $Root
    try {
        $raw = & git @Arguments 2>&1
        $code = $LASTEXITCODE
    }
    finally {
        Pop-Location
        $ErrorActionPreference = $savedPreference
        if ($hadCeiling) { $env:GIT_CEILING_DIRECTORIES = $savedCeiling }
        else { Remove-Item -LiteralPath Env:GIT_CEILING_DIRECTORIES -ErrorAction SilentlyContinue }
    }
    $lines = New-Object System.Collections.Generic.List[string]
    if ($null -ne $raw) {
        foreach ($item in @($raw)) {
            # [string] on an ErrorRecord (PS 5.1 native stderr) yields just the
            # message, not the "At line ... CategoryInfo" block that Out-String adds.
            $lines.Add(([string]$item).TrimEnd())
        }
    }
    return [pscustomobject]@{ ExitCode = $code; Output = (($lines -join "`n").Trim()) }
}

# Refuse to operate when git resolves a work tree that is not -Base. With the
# ceiling in place git cannot discover a repository above -Base; this assertion
# is the second line of defence (and catches a -Base that is one level below a
# repository root, where the ceiling would otherwise hide it from the check).
function Assert-GitRepoIsolation {
    param([string]$Root)
    $parent = Split-Path -Parent $Root
    if ([string]::IsNullOrEmpty($parent)) { $parent = $Root }
    $ceiling = $parent.TrimEnd([char[]]@('\', '/'))
    if ([string]::IsNullOrEmpty($ceiling)) { $ceiling = $parent }
    $probe = Invoke-Git -Root $Root -Ceiling $ceiling -Arguments @('rev-parse', '--show-toplevel')
    if ($probe.ExitCode -eq 0) {
        $top = (($probe.Output -split "`n")[0]).Trim()
        if (-not (Test-SamePath $top $Root)) {
            Write-Fail 2 ("git resolved a work tree above -Base:`n    top-level: {0}`n    -Base:     {1}`nrefusing to run: applying patches here would rewrite files outside -Base. Move the copy out of that work tree, or make -Base itself the repository root." -f $top, $Root)
        }
        Write-Host ("git: -Base is a git work tree root ({0}); patches apply inside it." -f $top)
    }
    else {
        Write-Host 'git: no enclosing work tree visible from -Base (good).'
    }
    return $ceiling
}

function Invoke-GitApply {
    param([string]$PatchPath, [switch]$Reverse, [switch]$Check)
    $arguments = @(
        '-c', 'core.autocrlf=false',
        '-c', 'core.eol=lf',
        '-c', 'core.symlinks=false',
        'apply', '-p1', '--whitespace=nowarn'
    )
    if ($Check) { $arguments += '--check' }
    if ($Reverse) { $arguments += '-R' }
    $arguments += $PatchPath
    return Invoke-Git -Root $script:BasePath -Ceiling $script:GitCeiling -Arguments $arguments
}

function Write-RollbackHint {
    param([string]$LastGoodStage)
    Write-Host ''
    Write-Host 'Rollback hint (disk is still at the previous checkpoint):' -ForegroundColor Yellow
    if ($LastGoodStage -eq '1.0.58') {
        Write-Host '  No patch has been applied successfully. Restore -Base from a pristine 1.0.58 copy.'
        return
    }
    Write-Host ('  pwsh -NoProfile -File <REPO>/tools/rollback-patches.ps1 -Base "{0}" -BackupRoot "{1}" -From {2}' -f $script:BasePath, $script:BackupPath, $LastGoodStage)
    Write-Host '  The reverse replay verifies the checkpoint hashes at every step.'
}

# exit 6 must never claim "the disk is at the previous checkpoint": the step
# already wrote to -Base (fully or partially) and then failed verification.
function Write-VerifyFailureHint {
    param([string]$StepStage, [string]$StepWorkDir, [string]$StepPatch, [string]$LastGoodStage)
    $patchPath = Join-Path (Join-Path $script:BackupPath $StepWorkDir) $StepPatch
    Write-Host ''
    Write-Host '==================================================================' -ForegroundColor Yellow
    Write-Host ("VERIFICATION FAILED after step {0}" -f $StepStage) -ForegroundColor Yellow
    Write-Host 'The step was applied to -Base but the result did not verify,' -ForegroundColor Yellow
    Write-Host ("so -Base is now PARTIALLY or COMPLETELY modified by {0}." -f $StepStage) -ForegroundColor Yellow
    Write-Host ("Do not assume the previous checkpoint ({0}) is on disk." -f $LastGoodStage) -ForegroundColor Yellow
    Write-Host '==================================================================' -ForegroundColor Yellow
    Write-Host ''
    Write-Host 'Inspect the real state first:'
    Write-Host ('  pwsh -NoProfile -File <REPO>/tools/verify-install.ps1 -PluginDir "{0}" -Expected {1}' -f $script:BasePath, $LastGoodStage)
    Write-Host ''
    Write-Host 'Recovery A (recommended): replace -Base with a clean 1.0.58 copy, then replay.'
    Write-Host '  Copy-Item -Recurse <IM_1_0_58_COPY> <PLUGIN_COPY>'
    Write-Host ''
    Write-Host ('Recovery B (only if this step applied completely): reverse step {0}, then roll back:' -f $StepStage)
    Write-Host '  Push-Location <PLUGIN_COPY>'
    Write-Host ('  git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -R -p1 "{0}"' -f $patchPath)
    Write-Host '  Pop-Location'
    if ($LastGoodStage -eq '1.0.58') {
        Write-Host '  pwsh -NoProfile -File <REPO>/tools/verify-install.ps1 -PluginDir "<PLUGIN_COPY>" -Expected 1.0.58'
        Write-Host '  (reversing the first step returns to 1.0.58; nothing further to roll back)'
    }
    else {
        Write-Host ('  pwsh -NoProfile -File <REPO>/tools/rollback-patches.ps1 -Base "{0}" -BackupRoot "{1}" -From {2}' -f $script:BasePath, $script:BackupPath, $LastGoodStage)
    }
    Write-Host ''
    Write-Host 'If "git apply -R" rejects the patch, the step was only partially applied: use recovery A.'
    Write-Host 'Do not run rollback-patches.ps1 straight from the previous checkpoint.'
}

function Write-StageHashes {
    param([string]$Root, [string]$Stage)
    $expected = $script:Stages[$Stage]
    foreach ($relative in $script:FileList) {
        $full = Get-RelativeFullPath -Root $Root -Relative $relative
        if (Test-Path -LiteralPath $full) {
            $actual = Get-Sha256 -Path $full
        }
        else {
            $actual = '<absent>'
        }
        $want = $expected[$relative]
        if ($null -eq $want) { $want = '<absent>' }
        $mark = 'OK'
        if ($actual -ne $want) { $mark = 'DIFF' }
        Write-Host ("  {0,-4} {1,-31} {2}" -f $mark, $relative, $actual)
    }
}

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------
Write-Host '== replay-patches: im-connect 1.0.58 -> ' -NoNewline
Write-Host $To -ForegroundColor Cyan

if (-not (Test-Path -LiteralPath $Base)) {
    Write-Fail 2 "-Base is not a directory: $Base"
}
try {
    $basePath = (Resolve-Path -LiteralPath $Base).ProviderPath
}
catch {
    Write-Fail 2 "cannot resolve -Base: $Base"
}
if (-not (Test-Path -LiteralPath $BackupRoot)) {
    Write-Fail 2 "-BackupRoot is not a directory: $BackupRoot"
}
try {
    $backupPath = (Resolve-Path -LiteralPath $BackupRoot).ProviderPath
}
catch {
    Write-Fail 2 "cannot resolve -BackupRoot: $BackupRoot"
}
if (-not (Test-Path -LiteralPath (Join-Path $basePath 'lib/index.js'))) {
    Write-Fail 2 "-Base does not look like an im-connect package (missing lib/index.js): $basePath"
}

$script:BasePath = $basePath
$script:BackupPath = $backupPath

$git = Get-Command git -CommandType Application -ErrorAction SilentlyContinue
if ($null -eq $git) {
    Write-Host ''
    Write-Host 'git was not found on PATH. This script needs git to apply the patches.' -ForegroundColor Red
    Write-Host 'Options:'
    Write-Host '  1. Install Git for Windows (or a portable git) and re-run.'
    Write-Host '  2. Apply manually with GNU patch (bash / Git Bash / MSYS2 / WSL syntax):'
    Write-Host '       pushd <PLUGIN_COPY>'
    Write-Host '       patch -p1 --binary < <DSH_BACKUP_DIR>/dsh1c-work/patch-full-vs-baseline.diff'
    Write-Host '       patch -p1 --binary < <DSH_BACKUP_DIR>/dsh2-work/patch.diff'
    Write-Host '       ... (same order as this script)'
    Write-Host '     Manual apply skips the checksum, repo-isolation and post-step checks.'
    Write-Host '  3. fc /b only compares bytes; it cannot apply a patch.'
    exit 4
}
Write-Host ("git: {0}" -f $git.Source)
$script:GitCeiling = Assert-GitRepoIsolation -Root $basePath

# Package sanity (advisory only; hashes are the real gate).
$pkgPath = Join-Path $basePath 'package.json'
if (Test-Path -LiteralPath $pkgPath) {
    try {
        $pkg = Get-Content -LiteralPath $pkgPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($pkg.name -ne '@michengai/dsh-im-connect') {
            Write-Host ("WARNING: package name is '{0}', expected '@michengai/dsh-im-connect'." -f $pkg.name) -ForegroundColor Yellow
        }
        Write-Host ("package: {0}@{1}" -f $pkg.name, $pkg.version)
    }
    catch {
        Write-Host 'WARNING: package.json could not be parsed; continuing with hash checks.' -ForegroundColor Yellow
    }
}

# Select steps.
$targetIndex = -1
for ($i = 0; $i -lt $script:Steps.Count; $i++) {
    if ($script:Steps[$i].Stage -eq $To) { $targetIndex = $i; break }
}
if ($targetIndex -lt 0) {
    Write-Fail 2 "unknown -To value: $To"
}
if ($To -eq 'A2') {
    $selected = @($script:Steps[0])
}
else {
    $selected = @($script:Steps[1..$targetIndex])
}

# Base must be pristine 1.0.58 unless -Force.
$baseStatus = Get-StageStatus -Root $basePath -Stage '1.0.58'
if ($baseStatus.Failures.Count -gt 0) {
    if (-not $Force) {
        Write-Host ''
        Write-Host '-Base is not a pristine 1.0.58 copy:' -ForegroundColor Red
        foreach ($failure in $baseStatus.Failures) { Write-Host "  $failure" -ForegroundColor Red }
        Write-Fail 3 'use a fresh 1.0.58 copy, run rollback-patches.ps1 first, or pass -Force.'
    }
    Write-Host 'WARNING: -Force is set; pristine baseline check skipped.' -ForegroundColor Yellow
}

$skipChecksum = ($SkipPatchChecksum -or $Force)

# Patch-file checksum preflight: every patch is checked BEFORE the first apply,
# so a bad artifact can never leave -Base half-patched. Fail-closed by default.
$patchRows = New-Object System.Collections.Generic.List[object]
foreach ($step in $selected) {
    $patchPath = Join-Path (Join-Path $backupPath $step.WorkDir) $step.Patch
    if (-not (Test-Path -LiteralPath $patchPath)) {
        Write-Host ''
        Write-Fail 2 "patch file not found: $patchPath"
    }
    $patchRows.Add([pscustomobject]@{
        Step = $step
        Path = $patchPath
        Sha = Get-Sha256 -Path $patchPath
        Ok = $false
    })
}

$shaMismatches = @()
foreach ($row in $patchRows) {
    $row.Ok = ($row.Sha -eq $row.Step.PatchSha)
    if (-not $row.Ok) { $shaMismatches += $row }
}

if ($shaMismatches.Count -gt 0) {
    Write-Host ''
    if (-not $skipChecksum) {
        Write-Host 'Patch checksum mismatch (fail-closed; nothing was applied):' -ForegroundColor Red
        foreach ($row in $shaMismatches) {
            Write-Host ("  {0}/{1}" -f $row.Step.WorkDir, $row.Step.Patch)
            Write-Host ("    expected {0}" -f $row.Step.PatchSha)
            Write-Host ("    actual   {0}" -f $row.Sha)
        }
        Write-Fail 2 'a patch that differs from the measured artifact may modify files outside the tracked set. Re-acquire the original patch (MIGRATION.md 1.1), or for local debugging only pass -SkipPatchChecksum (or -Force).'
    }
    Write-Host 'WARNING: patch checksum mismatch IGNORED because -SkipPatchChecksum/-Force was passed:' -ForegroundColor Yellow
    foreach ($row in $shaMismatches) {
        Write-Host ("  {0}/{1}" -f $row.Step.WorkDir, $row.Step.Patch)
        Write-Host ("    expected {0}" -f $row.Step.PatchSha)
        Write-Host ("    actual   {0}" -f $row.Sha)
    }
    Write-Host '         Debugging only. The per-step "no unexpected files" check stays active.' -ForegroundColor Yellow
}

Write-Host ''
Write-Host ("Plan: {0} step(s)" -f $selected.Count)
$stepNumber = 0
foreach ($row in $patchRows) {
    $stepNumber++
    $step = $row.Step
    $mark = 'OK'
    if (-not $row.Ok) { $mark = 'MISMATCH-SKIPPED' }
    Write-Host ("  [{0}/{1}] {2}  <- {3}/{4}" -f $stepNumber, $selected.Count, $step.Stage, $step.WorkDir, $step.Patch)
    Write-Host ("         {0}" -f $step.Note)
    Write-Host ("         patch sha256: {0} [{1}]" -f $row.Sha, $mark)
    Write-Host ("         may touch: {0}" -f ($step.Files -join ', '))

    if (-not $DryRun) {
        $lastGood = '1.0.58'
        if ($stepNumber -gt 1) { $lastGood = $selected[$stepNumber - 2].Stage }

        $check = Invoke-GitApply -PatchPath $row.Path -Check
        if ($check.ExitCode -ne 0) {
            if ($check.Output) { Write-Host $check.Output -ForegroundColor Red }
            Write-RollbackHint -LastGoodStage $lastGood
            Write-Fail 5 "git apply --check rejected $($step.Stage) (exit $($check.ExitCode))."
        }

        $before = Get-TreeSnapshot -Root $basePath
        $apply = Invoke-GitApply -PatchPath $row.Path
        if ($apply.ExitCode -ne 0) {
            if ($apply.Output) { Write-Host $apply.Output -ForegroundColor Red }
            Write-RollbackHint -LastGoodStage $lastGood
            Write-Fail 5 "git apply failed for $($step.Stage) (exit $($apply.ExitCode))."
        }
        $after = Get-TreeSnapshot -Root $basePath

        $status = Get-StageStatus -Root $basePath -Stage $step.Stage
        $delta = @(Get-TreeDelta -Before $before -After $after)
        $unexpected = @()
        foreach ($entry in $delta) {
            if ($step.Files -notcontains $entry.Path) {
                $unexpected += [pscustomobject]@{ Op = $entry.Op; Path = $entry.Path }
            }
        }
        if ($status.Failures.Count -gt 0 -or $unexpected.Count -gt 0) {
            Write-Host ''
            Write-Host "Post-step verification failed for $($step.Stage):" -ForegroundColor Red
            foreach ($failure in $status.Failures) { Write-Host "  $failure" -ForegroundColor Red }
            foreach ($entry in $unexpected) {
                Write-Host ("  unexpected change outside {0}: {1} {2}" -f $step.Stage, $entry.Op, $entry.Path) -ForegroundColor Red
            }
            Write-VerifyFailureHint -StepStage $step.Stage -StepWorkDir $step.WorkDir -StepPatch $step.Patch -LastGoodStage $lastGood
            Write-Fail 6 "verification failed after $($step.Stage); -Base is NOT at $lastGood."
        }
        Write-Host ("         apply ok; 6/6 file hashes match {0}; {1} file(s) changed, all expected" -f $step.Stage, $delta.Count) -ForegroundColor Green
    }
}

if ($DryRun) {
    Write-Host ''
    Write-Host 'Dry run: no files were modified.'
    exit 0
}

Write-Host ''
Write-Host ("Replay complete: 1.0.58 -> {0}" -f $To) -ForegroundColor Green
Write-Host 'Final SHA-256:'
Write-StageHashes -Root $basePath -Stage $To
Write-Host ''
Write-Host 'Next: restart DSH so the new plugin code is loaded.'
exit 0
