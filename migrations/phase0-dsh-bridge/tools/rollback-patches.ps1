#requires -Version 5.1
<#
.SYNOPSIS
    Roll the DSH im-connect patch chain back to pristine 1.0.58.

.DESCRIPTION
    Applies the patches in reverse order with:
        git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -R -p1
    and verifies, after every step:
      1. the SHA-256 of six tracked files at the previous checkpoint;
      2. that the step changed NOTHING under -Base outside that step's known
         file list.
    The final state must be byte-identical to 1.0.58, with lib/engine/peer-mesh.js
    absent.

    Patch artifacts are fail-closed: the SHA-256 of every patch file is checked
    BEFORE the first reverse apply, and a mismatch aborts with exit 2. Local
    debugging can bypass the check with -SkipPatchChecksum (or -Force).

    git is invoked directly (no shell); GIT_CEILING_DIRECTORIES is set to the
    parent of -Base and a foreign work tree above -Base aborts the run, so a
    copy inside another repository can never rewrite that repository.

    This script never deletes state files. See the reminder printed at the end:
    1.0.58 does not load peer-mesh-state.json and will NOT rewrite
    auto_relay_enabled to false by itself, so run /relay off first.

.PARAMETER Base
    Directory containing the patched plugin copy (modified in place). It must
    not live inside another git work tree.

.PARAMETER BackupRoot
    Directory containing the patch work directories (a2d-work, dsh1c-work, ...).

.PARAMETER From
    Current checkpoint to roll back from. Default: DSH-2f.

.PARAMETER DryRun
    Validate the current state, print the reverse plan, do not modify files.

.PARAMETER Force
    Skip the current-state hash check AND the patch-checksum check. Controlled
    recovery / debugging only.

.PARAMETER SkipPatchChecksum
    Skip the patch-file SHA-256 check (local debugging only). The per-step
    "no unexpected files" check remains active either way.

.EXAMPLE
    pwsh -NoProfile -File ./tools/rollback-patches.ps1 -Base <PLUGIN_COPY> -BackupRoot <DSH_BACKUP_DIR> -From DSH-2f

.NOTES
    Exit codes:
      0  rollback completed and the baseline hashes matched
      2  usage / path / patch file problem / patch checksum mismatch
         (fail-closed) / foreign git work tree above -Base
      3  -Base does not match the expected -From state (use -Force to override)
      4  git not found
      5  git apply -R rejected a patch
      6  post-step verification failed (hashes or unexpected file changes)
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Base,
    [Parameter(Mandatory = $true)][string]$BackupRoot,
    [ValidateSet('A2', 'DSH-1c', 'DSH-2', 'DSH-2b', 'DSH-2c', 'DSH-2d', 'DSH-2e', 'DSH-2f')]
    [string]$From = 'DSH-2f',
    [switch]$DryRun,
    [switch]$Force,
    [switch]$SkipPatchChecksum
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

# Reverse steps. Files = the only paths this step may touch under -Base.
$script:Steps = @(
    [pscustomobject]@{ Stage = 'A2';     Pre = '1.0.58'; WorkDir = 'a2d-work';   Patch = 'patch-full-vs-baseline.diff'; PatchSha = '4EB1BBF9FFB1E3E9B3EEAB61DC20C916EF94B684EBA6A27F2D48A7A1E7E2C2B3'; Files = @('lib/channels/feishu.js', 'lib/engine/gateway.js') }
    [pscustomobject]@{ Stage = 'DSH-1c'; Pre = '1.0.58'; WorkDir = 'dsh1c-work'; Patch = 'patch-full-vs-baseline.diff'; PatchSha = 'A75EA3610B2D0759B99AB582A428C9C80143D77EC36EF2B624651688D88FFBBC'; Files = @('lib/channels/feishu.js', 'lib/engine/gateway.js', 'lib/engine/peer-mesh.js') }
    [pscustomobject]@{ Stage = 'DSH-2';  Pre = 'DSH-1c'; WorkDir = 'dsh2-work';  Patch = 'patch.diff'; PatchSha = '4E2F05CAA581FEDB50ECA90AA5BB08AA9C2A6DDC7ED5ED588F1C70C29C080B7C'; Files = @('lib/engine/peer-mesh.js', 'lib/engine/router.js', 'lib/engine/gateway.js', 'lib/index.js') }
    [pscustomobject]@{ Stage = 'DSH-2b'; Pre = 'DSH-2';  WorkDir = 'dsh2b-work'; Patch = 'patch.diff'; PatchSha = '93B2D7CC2DE4FC4EF542CEE982F7D17D59625BD570DAB0006735E13C941FF135'; Files = @('lib/engine/chat-commands.js', 'lib/engine/gateway.js', 'lib/engine/peer-mesh.js', 'lib/engine/router.js') }
    [pscustomobject]@{ Stage = 'DSH-2c'; Pre = 'DSH-2b'; WorkDir = 'dsh2c-work'; Patch = 'patch.diff'; PatchSha = '0D5ED7230F22DF9EFC8AE0C6C558CEB69480FE1634DDD9BD100313B86F7032C9'; Files = @('lib/engine/chat-commands.js', 'lib/engine/gateway.js', 'lib/engine/peer-mesh.js', 'lib/engine/router.js') }
    [pscustomobject]@{ Stage = 'DSH-2d'; Pre = 'DSH-2c'; WorkDir = 'dsh2d-work'; Patch = 'patch.diff'; PatchSha = '512252E53A1D0A555F2D892440A3F9EACD552F142BC79F4BA60C3012A05A916A'; Files = @('lib/engine/gateway.js', 'lib/engine/peer-mesh.js', 'lib/engine/router.js') }
    [pscustomobject]@{ Stage = 'DSH-2e'; Pre = 'DSH-2d'; WorkDir = 'dsh2e-work'; Patch = 'patch.diff'; PatchSha = 'A7E0C95E29916757327A01D61D60B62A33A17148A65B630ED0E8561E158B3024'; Files = @('lib/engine/gateway.js', 'lib/engine/peer-mesh.js', 'lib/engine/router.js') }
    [pscustomobject]@{ Stage = 'DSH-2f'; Pre = 'DSH-2e'; WorkDir = 'dsh2f-work'; Patch = 'patch.diff'; PatchSha = '851F43D83DABC7569C7D52CBFDB8316A5A4F61E1ED37142264D7913E88F75D33'; Files = @('lib/engine/router.js') }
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
    if ($null -eq $expected) { throw "unknown stage: $Stage" }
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
            Write-Fail 2 ("git resolved a work tree above -Base:`n    top-level: {0}`n    -Base:     {1}`nrefusing to run: reversing patches here would rewrite files outside -Base. Move the copy out of that work tree, or make -Base itself the repository root." -f $top, $Root)
        }
        Write-Host ("git: -Base is a git work tree root ({0}); patches apply inside it." -f $top)
    }
    else {
        Write-Host 'git: no enclosing work tree visible from -Base (good).'
    }
    return $ceiling
}

function Invoke-GitApplyReverse {
    param([string]$PatchPath, [switch]$Check)
    $arguments = @(
        '-c', 'core.autocrlf=false',
        '-c', 'core.eol=lf',
        '-c', 'core.symlinks=false',
        'apply', '-p1', '--whitespace=nowarn', '-R'
    )
    if ($Check) { $arguments += '--check' }
    $arguments += $PatchPath
    return Invoke-Git -Root $script:BasePath -Ceiling $script:GitCeiling -Arguments $arguments
}

function Write-CurrentHashes {
    param([string]$Root)
    foreach ($relative in $script:FileList) {
        $full = Get-RelativeFullPath -Root $Root -Relative $relative
        if (Test-Path -LiteralPath $full) {
            $actual = Get-Sha256 -Path $full
        }
        else {
            $actual = '<absent>'
        }
        Write-Host ("  {0,-31} {1}" -f $relative, $actual)
    }
}

# exit 6 while reversing: the step was partially/fully reversed into -Base.
function Write-ReverseFailureHint {
    param([string]$StepStage, [string]$StepPre, [string]$StepWorkDir, [string]$StepPatch)
    $patchPath = Join-Path (Join-Path $script:BackupPath $StepWorkDir) $StepPatch
    Write-Host ''
    Write-Host '==================================================================' -ForegroundColor Yellow
    Write-Host ("VERIFICATION FAILED after reversing step {0}" -f $StepStage) -ForegroundColor Yellow
    Write-Host 'The reverse patch was applied to -Base but the result is not the' -ForegroundColor Yellow
    Write-Host ("expected state {0}: -Base is now PARTIALLY or COMPLETELY modified." -f $StepPre) -ForegroundColor Yellow
    Write-Host ("Do not assume the checkpoint you started from ({0}) is on disk." -f $StepStage) -ForegroundColor Yellow
    Write-Host '==================================================================' -ForegroundColor Yellow
    Write-Host ''
    Write-Host 'Inspect the real state first:'
    Write-Host ('  pwsh -NoProfile -File <REPO>/tools/verify-install.ps1 -PluginDir "{0}" -Expected {1}' -f $script:BasePath, $StepStage)
    Write-Host ''
    Write-Host 'Recovery A (recommended): replace -Base with a clean 1.0.58 copy.'
    Write-Host '  Copy-Item -Recurse <IM_1_0_58_COPY> <PLUGIN_COPY>'
    Write-Host ''
    Write-Host ('Recovery B (only if this reverse applied completely): re-apply step {0} forward,' -f $StepStage)
    Write-Host 'then re-run the rollback from the same checkpoint:'
    Write-Host '  Push-Location <PLUGIN_COPY>'
    Write-Host ('  git -c core.autocrlf=false -c core.eol=lf -c core.symlinks=false apply -p1 "{0}"' -f $patchPath)
    Write-Host '  Pop-Location'
    Write-Host ('  pwsh -NoProfile -File <REPO>/tools/rollback-patches.ps1 -Base "{0}" -BackupRoot "{1}" -From {2}' -f $script:BasePath, $script:BackupPath, $StepStage)
    Write-Host ''
    Write-Host 'If "git apply" rejects the patch, the reverse was only partial: use recovery A.'
}

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------
Write-Host '== rollback-patches: ' -NoNewline
Write-Host $From -NoNewline
Write-Host ' -> 1.0.58'

if (-not (Test-Path -LiteralPath $Base)) {
    Write-Fail 2 "-Base is not a directory: $Base"
}
try { $basePath = (Resolve-Path -LiteralPath $Base).ProviderPath }
catch { Write-Fail 2 "cannot resolve -Base: $Base" }
if (-not (Test-Path -LiteralPath $BackupRoot)) {
    Write-Fail 2 "-BackupRoot is not a directory: $BackupRoot"
}
try { $backupPath = (Resolve-Path -LiteralPath $BackupRoot).ProviderPath }
catch { Write-Fail 2 "cannot resolve -BackupRoot: $BackupRoot" }
if (-not (Test-Path -LiteralPath (Join-Path $basePath 'lib/index.js'))) {
    Write-Fail 2 "-Base does not look like an im-connect package (missing lib/index.js): $basePath"
}

$script:BasePath = $basePath
$script:BackupPath = $backupPath

$git = Get-Command git -CommandType Application -ErrorAction SilentlyContinue
if ($null -eq $git) {
    Write-Host 'git was not found on PATH. Install Git for Windows (or portable git) and re-run.' -ForegroundColor Red
    Write-Host 'Manual fallback (bash / Git Bash): cd <PLUGIN_COPY>; git -c core.autocrlf=false -c core.eol=lf apply -R -p1 <patch> (reverse order).'
    exit 4
}
Write-Host ("git: {0}" -f $git.Source)
$script:GitCeiling = Assert-GitRepoIsolation -Root $basePath

$current = Get-StageStatus -Root $basePath -Stage $From
if ($current.Failures.Count -gt 0) {
    if (-not $Force) {
        Write-Host ''
        Write-Host ("-Base does not match the expected {0} state:" -f $From) -ForegroundColor Red
        foreach ($failure in $current.Failures) { Write-Host "  $failure" -ForegroundColor Red }
        Write-Host ''
        Write-Host 'Hash details:'
        Write-CurrentHashes -Root $basePath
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

$skipChecksum = ($SkipPatchChecksum -or $Force)

# Patch-file checksum preflight, before the first reverse apply.
$patchRows = New-Object System.Collections.Generic.List[object]
foreach ($step in $reverse) {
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
Write-Host ("Plan: {0} reverse step(s)" -f $reverse.Count)

$stepNumber = 0
foreach ($row in $patchRows) {
    $stepNumber++
    $step = $row.Step
    $mark = 'OK'
    if (-not $row.Ok) { $mark = 'MISMATCH-SKIPPED' }
    Write-Host ("  [{0}/{1}] -{2}  <- {3}/{4}" -f $stepNumber, $reverse.Count, $step.Stage, $step.WorkDir, $step.Patch)
    Write-Host ("         patch sha256: {0} [{1}]" -f $row.Sha, $mark)
    Write-Host ("         may touch: {0}" -f ($step.Files -join ', '))

    if (-not $DryRun) {
        $check = Invoke-GitApplyReverse -PatchPath $row.Path -Check
        if ($check.ExitCode -ne 0) {
            if ($check.Output) { Write-Host $check.Output -ForegroundColor Red }
            Write-Fail 5 "git apply -R --check rejected $($step.Stage) (exit $($check.ExitCode)); nothing was modified."
        }

        $before = Get-TreeSnapshot -Root $basePath
        $apply = Invoke-GitApplyReverse -PatchPath $row.Path
        if ($apply.ExitCode -ne 0) {
            if ($apply.Output) { Write-Host $apply.Output -ForegroundColor Red }
            Write-Fail 5 "git apply -R failed for $($step.Stage) (exit $($apply.ExitCode)); nothing was modified."
        }
        $after = Get-TreeSnapshot -Root $basePath

        $status = Get-StageStatus -Root $basePath -Stage $step.Pre
        $delta = @(Get-TreeDelta -Before $before -After $after)
        $unexpected = @()
        foreach ($entry in $delta) {
            if ($step.Files -notcontains $entry.Path) {
                $unexpected += [pscustomobject]@{ Op = $entry.Op; Path = $entry.Path }
            }
        }
        if ($status.Failures.Count -gt 0 -or $unexpected.Count -gt 0) {
            Write-Host ''
            Write-Host ("Post-step verification failed; expected state {0}:" -f $step.Pre) -ForegroundColor Red
            foreach ($failure in $status.Failures) { Write-Host "  $failure" -ForegroundColor Red }
            foreach ($entry in $unexpected) {
                Write-Host ("  unexpected change outside -{0}: {1} {2}" -f $step.Stage, $entry.Op, $entry.Path) -ForegroundColor Red
            }
            Write-ReverseFailureHint -StepStage $step.Stage -StepPre $step.Pre -StepWorkDir $step.WorkDir -StepPatch $step.Patch
            Write-Fail 6 "verification failed after reversing $($step.Stage); -Base is not at $($step.Pre)."
        }
        Write-Host ("         reverse ok; 6/6 file hashes match {0}; {1} file(s) changed, all expected" -f $step.Pre, $delta.Count) -ForegroundColor Green
    }
}

if ($DryRun) {
    Write-Host ''
    Write-Host 'Dry run: no files were modified.'
    exit 0
}

$final = Get-StageStatus -Root $basePath -Stage '1.0.58'
if ($final.Failures.Count -gt 0) {
    Write-Host ''
    Write-Host 'Final baseline verification failed:' -ForegroundColor Red
    foreach ($failure in $final.Failures) { Write-Host "  $failure" -ForegroundColor Red }
    Write-Host ''
    Write-Host 'The reverse chain completed but -Base is not byte-identical to 1.0.58.'
    Write-Host 'Restore -Base from a pristine 1.0.58 copy instead of patching it further.'
    exit 6
}

Write-Host ''
Write-Host 'Rollback complete: pristine 1.0.58 hashes verified; lib/engine/peer-mesh.js is absent.' -ForegroundColor Green
Write-Host ''
Write-Host 'Manual follow-up (state is never deleted by this script):'
Write-Host '  1. Restart DSH so the old plugin code is loaded.'
Write-Host '  2. 1.0.58 does not read peer-mesh-state.json: it does NOT load the file'
Write-Host '     and it does NOT rewrite auto_relay_enabled to false by itself.'
Write-Host '     Run /relay off (and /relay reset per peer chat) BEFORE rolling back;'
Write-Host '     otherwise the stale state file stays on disk until you delete it.'
Write-Host '  3. State lives under <DSH_STATE_DIR> (next to the plugin state):'
Write-Host '       peer-mesh.json        relay roster/config; delete only if you intend to drop relay configuration'
Write-Host '       peer-mesh-state.json  runtime flags; delete it (or set auto_relay_enabled=false) after rollback'
Write-Host '       sessions.json         peer records and history:<old> entries; old code can read it,'
Write-Host '                             but peer sessions become visible as ordinary sessions'
Write-Host '     Preferred order: /relay reset for each peer chat while DSH-2f is still loaded, then roll back.'
exit 0
