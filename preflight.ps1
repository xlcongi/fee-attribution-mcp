<#
.SYNOPSIS
    发布前本地预检：把 CI 才会暴露的问题提前到本地。

.DESCRIPTION
    检查项：
      1. package.json 元数据（repository / version / license / private）
      2. Python 副本与源码是否一致（调用 sync.ps1 -Check）
      3. workflow YAML：id-token 权限、无 registry-url、npm 与 Node 版本兼容
      4. npm pack 内容：文件数、必需文件、开发脚本不入包
      5. git 状态：工作区是否干净、tag 与版本是否一致

    全部通过退出码 0，有失败退出码 1。任何一项失败都不应该发版。

.EXAMPLE
    pwsh -File preflight.ps1
    pwsh -File preflight.ps1 -SkipNetwork
#>
[CmdletBinding()]
param(
    [string]$Path = '',
    [switch]$SkipNetwork
)

# 用 Continue：npm/git 会把进度和警告写到 stderr，Stop 会把它们当成脚本致命错误
$ErrorActionPreference = 'Continue'

if (-not $Path) {
    $Path = Split-Path -Parent $PSCommandPath
}
if (-not (Test-Path -LiteralPath $Path)) {
    Write-Host "目录不存在: $Path" -ForegroundColor Red
    exit 2
}

$failures = @()
$warnings = @()

function Pass([string]$msg) { Write-Host "  [OK]   $msg" -ForegroundColor Green }
function Fail([string]$msg) { $script:failures += $msg; Write-Host "  [FAIL] $msg" -ForegroundColor Red }
function Warn([string]$msg) { $script:warnings += $msg; Write-Host "  [WARN] $msg" -ForegroundColor Yellow }
function Section([string]$t) { Write-Host ""; Write-Host "== $t ==" -ForegroundColor Cyan }

# ---------- 1. package.json ----------
Section "package.json"

$pkgPath = Join-Path $Path 'package.json'
if (-not (Test-Path -LiteralPath $pkgPath)) {
    Fail "找不到 package.json"
    Write-Host "`n无法继续。" -ForegroundColor Red
    exit 1
}

$pkg = Get-Content -LiteralPath $pkgPath -Raw -Encoding UTF8 | ConvertFrom-Json

if ($pkg.name) { Pass "name: $($pkg.name)" } else { Fail "缺少 name" }
if ($pkg.version) { Pass "version: $($pkg.version)" } else { Fail "缺少 version" }
if ($pkg.license) { Pass "license: $($pkg.license)" } else { Warn "缺少 license 字段" }

if ($pkg.PSObject.Properties.Name -contains 'private' -and $pkg.private) {
    Fail "private=true，npm 会拒绝发布"
} else {
    Pass "未设置 private"
}

if ($pkg.repository -and $pkg.repository.url) {
    Pass "repository: $($pkg.repository.url)"
    if ($pkg.repository.url -notmatch 'github\.com') {
        Warn "repository 不是 GitHub 地址，--provenance 可能失败"
    }
} else {
    Fail "缺少 repository 字段 —— npm publish --provenance 会拒绝发布"
}

# ---------- 2. Python 副本一致性 ----------
Section "Python 源码同步"

$syncScript = Join-Path $Path 'sync.ps1'
if (Test-Path -LiteralPath $syncScript) {
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $syncScript -Check 2>&1
    if ($LASTEXITCODE -eq 0) {
        Pass "python/fee_attribution 与源码一致"
    } else {
        Fail "python 副本与源码有差异 —— 先跑 sync.ps1"
        $out | Select-Object -Last 6 | ForEach-Object { Write-Host "         $_" -ForegroundColor DarkGray }
    }
} else {
    Warn "找不到 sync.ps1，跳过一致性检查"
}

$pyDir = Join-Path $Path 'python\fee_attribution'
$pyCount = @(Get-ChildItem -LiteralPath $pyDir -Filter '*.py' -File -ErrorAction SilentlyContinue).Count
if ($pyCount -ge 10) { Pass "python 文件数: $pyCount" } else { Fail "python 文件数只有 $pyCount（应 >= 10）" }

if (Get-Command py -ErrorAction SilentlyContinue) {
    # 语法检查：用 ast.parse，不产生 __pycache__
    $pyFiles = @(Get-ChildItem -LiteralPath $pyDir -Filter '*.py' -File -Recurse)
    $args = $pyFiles | ForEach-Object { $_.FullName }
    $check = & py -3 -c "import ast,sys,io
bad=[]
for f in sys.argv[1:]:
    try:
        ast.parse(io.open(f,encoding='utf-8').read())
    except SyntaxError as e:
        bad.append(f'{f}: {e.msg} line {e.lineno}')
print(chr(10).join(bad) if bad else 'OK')" @args 2>&1
    if ($LASTEXITCODE -eq 0 -and ($check -join '') -eq 'OK') {
        Pass "python 语法检查通过（$($pyFiles.Count) 个文件）"
    } else {
        Fail "python 语法检查失败: $($check -join ' ')"
    }

    # 单元测试（源码副本自带）
    $testsDir = Join-Path $pyDir 'tests'
    if (Test-Path -LiteralPath $testsDir) {
        Push-Location (Join-Path $Path 'python')
        try {
            $env:PYTHONPATH = (Join-Path $Path 'python')
            $t = & py -3 -m pytest fee_attribution\tests -q 2>&1
            if ($LASTEXITCODE -eq 0) {
                $summary = ($t | Select-Object -Last 1)
                Pass "单元测试通过: $summary"
            } elseif ($t -match 'No module named pytest') {
                Warn "未安装 pytest，跳过单元测试（pip install pytest）"
            } else {
                Fail "单元测试失败: $(($t | Select-Object -Last 3) -join ' ')"
            }
        } finally {
            Pop-Location
        }
    } else {
        Warn "python/fee_attribution/tests 不存在，先跑 sync.ps1"
    }
} else {
    Warn "找不到 py 启动器，跳过语法与测试检查"
}

# ---------- 3. workflow ----------
Section "GitHub Actions workflow"

$wfPath = Join-Path $Path '.github\workflows\publish.yml'
if (-not (Test-Path -LiteralPath $wfPath)) {
    Fail "找不到 .github/workflows/publish.yml"
} else {
    Pass "workflow 文件存在"
    $wf = Get-Content -LiteralPath $wfPath -Raw -Encoding UTF8
    # 去掉注释行，避免把注释里提到的 registry-url / npm@latest 当成真实配置
    $wfCode = ($wf -split "`n" | Where-Object { $_ -notmatch '^\s*#' }) -join "`n"

    if ($wfCode -match 'id-token:\s*write') { Pass "permissions: id-token write（OIDC 必需）" } else { Fail "缺少 id-token: write，OIDC 发布必失败" }
    if ($wfCode -match 'contents:\s*read') { Pass "permissions: contents read" } else { Warn "缺少 contents: read" }

    if ($wfCode -match 'registry-url') {
        Fail "包含 registry-url —— 会写入空 _authToken，干扰 OIDC 发布"
    } else {
        Pass "未使用 registry-url（OIDC 场景正确）"
    }

    if ($wfCode -match 'provenance') { Pass "启用了 provenance" }

    # npm 与 Node 版本兼容
    $npmMajor = $null
    if ($wfCode -match 'npm@(1[0-9]|[0-9]+)') { $npmMajor = [int]$Matches[1] }
    $nodeMajor = $null
    if ($wfCode -match "node-version:\s*'?(\d+)") { $nodeMajor = [int]$Matches[1] }

    if ($npmMajor -and $nodeMajor) {
        Pass "workflow 声明: node $nodeMajor.x + npm@$npmMajor"
        # npm 12 需要 Node ^22.22.2；npm 11 需要 Node ^20.17
        if ($npmMajor -ge 12 -and $nodeMajor -lt 22) {
            Fail "npm@$npmMajor 需要 Node >= 22.22.2，但 workflow 用 Node $nodeMajor"
        } elseif ($npmMajor -eq 11 -and $nodeMajor -lt 20) {
            Fail "npm@$npmMajor 需要 Node >= 20.17，但 workflow 用 Node $nodeMajor"
        } else {
            Pass "版本组合兼容"
        }
    } else {
        Warn "未能从 workflow 解析出 npm/Node 版本，跳过兼容性检查"
    }
    if ($wf -match 'npm install -g npm@latest') {
        Fail "使用 npm@latest —— 会随上游升级跳到 npm 12（要 Node 22.22+），固定大版本更稳"
    }
}

# ---------- 3b. 启动脚本 ----------
Section "启动脚本 cordis.patch.yml"

$patchPath = Join-Path $Path 'cordis.patch.yml'
if (-not (Test-Path -LiteralPath $patchPath)) {
    Fail "找不到 cordis.patch.yml"
} else {
    $patch = Get-Content -LiteralPath $patchPath -Raw -Encoding UTF8
    Pass "cordis.patch.yml 存在"

    if ($patch -match 'command:\s*py') {
        Pass "启动命令用 py（避开 python.cmd 包装导致的 Connection closed）"
    } else {
        Fail "启动命令不是 py：PATH 里的 python 若是 .cmd 包装会启动失败"
    }

    if ($patch -match 'missing dependency') {
        Pass "含 mcp 依赖缺失的友好提示"
    } else {
        Warn "启动脚本没有依赖缺失提示，用户只会看到 Connection closed"
    }

    if ($patch -match 'node_modules' -and $patch -match 'python') {
        Pass "运行时可定位包内 python 目录"
    } else {
        Fail "启动脚本无法定位包内 python 目录"
    }
}



Push-Location $Path
try {
    $packJson = npm pack --dry-run --json 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $packJson) {
        Fail "npm pack --dry-run 失败"
    } else {
        $info = ($packJson | ConvertFrom-Json)[0]
        $names = @($info.files | ForEach-Object { $_.path })
        Pass "打包文件数: $($names.Count)，体积 $([math]::Round($info.size / 1KB, 1)) KB"

        foreach ($required in @('package.json', 'cordis.patch.yml', 'README.md', 'LICENSE')) {
            if ($names -contains $required) { Pass "包含 $required" } else { Fail "缺少 $required" }
        }
        $pyInPack = @($names | Where-Object { $_ -like 'python/fee_attribution/*.py' }).Count
        if ($pyInPack -ge 10) { Pass "包内含 python 文件: $pyInPack" } else { Fail "包内 python 文件只有 $pyInPack" }

        if ($names -contains 'sync.ps1' -or $names -contains 'preflight.ps1') {
            Fail "开发脚本被打进包里，检查 files 白名单"
        } else {
            Pass "开发脚本已排除"
        }
    }
} finally {
    Pop-Location
}

# ---------- 5. git ----------
Section "git 状态"

Push-Location $Path
try {
    $branch = (git rev-parse --abbrev-ref HEAD 2>&1)
    if ($LASTEXITCODE -eq 0) { Pass "分支: $branch" } else { Warn "不是 git 仓库或无法读取分支" }

    $dirty = (git status --porcelain 2>&1)
    if (-not $dirty) { Pass "工作区干净" } else { Warn "工作区有未提交改动（发版前应先提交）" }

    $tagVersion = $null
    $tags = (git tag --points-at HEAD 2>&1)
    if ($tags) {
        $tagVersion = ($tags -split "`n" | Where-Object { $_ -match '^v\d' } | Select-Object -First 1)
        if ($tagVersion) {
            $expected = "v$($pkg.version)"
            if ($tagVersion.Trim() -eq $expected) { Pass "HEAD tag $tagVersion 与版本一致" } else { Warn "HEAD tag 是 $tagVersion，但版本是 $($pkg.version)" }
        }
    } else {
        Pass "HEAD 无 tag（发版时会新建）"
    }
} finally {
    Pop-Location
}

# ---------- 汇总 ----------
Write-Host ""
Write-Host ("=" * 52) -ForegroundColor DarkGray
if ($failures.Count -eq 0) {
    Write-Host " 预检通过" -ForegroundColor Green
    if ($warnings.Count -gt 0) {
        Write-Host " 有 $($warnings.Count) 条警告（不阻塞）" -ForegroundColor Yellow
        foreach ($w in $warnings) { Write-Host "   - $w" -ForegroundColor Yellow }
    }
    Write-Host " 下一步：npm version patch; git push --follow-tags" -ForegroundColor Green
    exit 0
} else {
    Write-Host " 预检失败：$($failures.Count) 项" -ForegroundColor Red
    foreach ($f in $failures) { Write-Host "   - $f" -ForegroundColor Red }
    Write-Host " 修完再发版。" -ForegroundColor Red
    exit 1
}
