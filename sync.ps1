<#
.SYNOPSIS
    把 fee_attribution 的 Python 源码（含测试）同步进 npm 插件包。

.DESCRIPTION
    插件的 python/fee_attribution/ 是源码副本，改完逻辑必须同步再发版，否则线上包仍是旧代码。
    默认对比后复制；-Check 只比较不写入，有差异时退出码 1（适合发版前卡一道）。

.EXAMPLE
    pwsh -File sync.ps1
    pwsh -File sync.ps1 -Check
#>
[CmdletBinding()]
param(
    [string]$Source = 'D:\trae_projects\smart_quant\fee_attribution',
    [string]$Dest = '',
    [switch]$Check
)

$ErrorActionPreference = 'Stop'

if (-not $Dest) {
    $scriptDir = Split-Path -Parent $PSCommandPath
    $Dest = Join-Path $scriptDir 'python\fee_attribution'
}

if (-not (Test-Path -LiteralPath $Source)) {
    Write-Host "源目录不存在: $Source" -ForegroundColor Red
    exit 2
}
if (-not (Test-Path -LiteralPath $Dest)) {
    if ($Check) { Write-Host "目标目录不存在: $Dest" -ForegroundColor Red; exit 2 }
    New-Item -ItemType Directory -Force -Path $Dest | Out-Null
}

# 同步范围：包根目录 *.py + tests/*.py（测试进包，CI 才能跑回归）
$pairs = @()
Get-ChildItem -LiteralPath $Source -Filter '*.py' -File | ForEach-Object {
    $pairs += [pscustomobject]@{ Rel = $_.Name; Full = $_.FullName }
}
$testSrc = Join-Path $Source 'tests'
if (Test-Path -LiteralPath $testSrc) {
    Get-ChildItem -LiteralPath $testSrc -Filter '*.py' -File | ForEach-Object {
        $pairs += [pscustomobject]@{ Rel = "tests\$($_.Name)"; Full = $_.FullName }
    }
}

# 样例交割单：测试会读它，必须一起同步
$samplesSrc = Join-Path $Source 'samples'
if (Test-Path -LiteralPath $samplesSrc) {
    Get-ChildItem -LiteralPath $samplesSrc -File | ForEach-Object {
        $pairs += [pscustomobject]@{ Rel = "samples\$($_.Name)"; Full = $_.FullName }
    }
}

if ($pairs.Count -eq 0) {
    Write-Host "源目录没有 .py 文件: $Source" -ForegroundColor Red
    exit 2
}

function Get-FileSha([string]$p) {
    if (-not (Test-Path -LiteralPath $p)) { return $null }
    (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash
}

$added = @(); $updated = @(); $same = @()
foreach ($f in $pairs) {
    $target = Join-Path $Dest $f.Rel
    $targetDir = Split-Path -Parent $target
    if (-not (Test-Path -LiteralPath $targetDir)) {
        if ($Check) { $added += $f.Rel; continue }
        New-Item -ItemType Directory -Force -Path $targetDir | Out-Null
    }
    $srcHash = Get-FileSha $f.Full
    $dstHash = Get-FileSha $target
    if ($null -eq $dstHash) {
        $added += $f.Rel
        if (-not $Check) { Copy-Item -LiteralPath $f.Full -Destination $target -Force }
    } elseif ($dstHash -ne $srcHash) {
        $updated += $f.Rel
        if (-not $Check) { Copy-Item -LiteralPath $f.Full -Destination $target -Force }
    } else {
        $same += $f.Rel
    }
}

# 目标里多出来的 .py 通常是改名/删除后留下的孤儿，只报告不自动删
$orphans = @()
$srcRels = $pairs.Rel
Get-ChildItem -LiteralPath $Dest -Filter '*.py' -File -Recurse -ErrorAction SilentlyContinue | ForEach-Object {
    $rel = $_.FullName.Substring($Dest.Length).TrimStart('\')
    if ($srcRels -notcontains $rel) { $orphans += $rel }
}

$mode = if ($Check) { '只检查' } else { '已同步' }
Write-Host ""
Write-Host "== $mode ==" -ForegroundColor Cyan
Write-Host "  源  : $Source"
Write-Host "  目标: $Dest"
Write-Host "  文件: 共 $($pairs.Count) 个 | 新增 $($added.Count) | 更新 $($updated.Count) | 未变 $($same.Count)"
if ($added.Count)   { Write-Host "  新增: $($added -join ', ')" }
if ($updated.Count) { Write-Host "  更新: $($updated -join ', ')" }
if ($orphans.Count) { Write-Host "  孤儿（目标多出来的，需人工确认）: $($orphans -join ', ')" -ForegroundColor Yellow }

$dirty = ($added.Count + $updated.Count) -gt 0
if ($Check) {
    if ($dirty) {
        Write-Host ""
        Write-Host "有差异：去掉 -Check 再跑一次即可同步。" -ForegroundColor Yellow
        exit 1
    }
    Write-Host ""
    Write-Host "一致，可以发版。" -ForegroundColor Green
    exit 0
}

Write-Host ""
Write-Host "下一步：preflight.ps1 检查通过后 npm version patch" -ForegroundColor Green
