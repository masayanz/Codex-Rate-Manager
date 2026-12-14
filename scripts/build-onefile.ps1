$ErrorActionPreference = 'Stop'

# このスクリプトは「1ファイルEXEを作ることだけ」を目的とする。
# 依存関係のインストール、pytest、distの退避は行わない。

Set-Location (Split-Path $PSScriptRoot -Parent)

$python = [IO.Path]::GetFullPath((Join-Path (Get-Location) '.venv\Scripts\python.exe'))
if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
    throw ".venv の Python が見つかりません: $python`n先に通常のセットアップまたは build.ps1 を実行してください。"
}

# アプリケーションアイコンはビルド時に必要なので生成する。
$iconScript = Join-Path (Get-Location) 'scripts\generate_icon.py'
if (Test-Path -LiteralPath $iconScript -PathType Leaf) {
    & $python $iconScript
    if ($LASTEXITCODE -ne 0) {
        throw 'アプリケーションアイコンの生成に失敗しました。'
    }
}

$workspacePath = [IO.Path]::GetFullPath((Get-Location).Path)
$distPath = Join-Path $workspacePath 'dist'
$buildPath = Join-Path $workspacePath 'build'
$specPath = Join-Path $workspacePath 'CodexRateManager.spec'

if (!(Test-Path -LiteralPath $specPath -PathType Leaf)) {
    throw "PyInstaller spec が見つかりません: $specPath"
}

# 既存のビルド成果物を削除する。
# CodexRateManager.exe を起動中の場合は削除に失敗するので、先に完全終了すること。
if (Test-Path -LiteralPath $buildPath) {
    Remove-Item -LiteralPath $buildPath -Recurse -Force
}
if (Test-Path -LiteralPath $distPath) {
    try {
        Remove-Item -LiteralPath $distPath -Recurse -Force
    }
    catch {
        throw 'distを削除できません。Codex Rate Managerをタスクトレイの「終了」から完全終了してから再実行してください。'
    }
}
New-Item -ItemType Directory -Path $distPath -Force | Out-Null

# Python 3.12 等が PATH に混入して PyInstaller が誤った DLL を拾うのを防ぐ。
$oldPath = $env:PATH
$exitCode = 1

try {
    $pythonDir = Split-Path ((& $python -c "import sys; print(sys._base_executable)").Trim())
    $venvScripts = Split-Path $python

    $env:PATH = (
        $venvScripts,
        $pythonDir,
        "$env:SystemRoot\System32",
        $env:SystemRoot,
        "$env:SystemRoot\System32\Wbem"
    ) -join ';'

    Write-Host '=== Codex Rate Manager ONEFILE build ==='
    Write-Host ('Python      : ' + (& $python -c "import sys; print(sys.version)").Trim())
    Write-Host ('PyInstaller : ' + (& $python -c "import PyInstaller; print(PyInstaller.__version__)").Trim())
    Write-Host ''

    # CodexRateManager.spec 側の EXE(onefile) 定義を使用する。
    & $python -m PyInstaller --noconfirm --clean $specPath
    $exitCode = $LASTEXITCODE
}
finally {
    $env:PATH = $oldPath
}

if ($exitCode -ne 0) {
    throw "EXEの生成に失敗しました。PyInstaller exit code: $exitCode"
}

$exePath = Join-Path $distPath 'CodexRateManager.exe'
if (!(Test-Path -LiteralPath $exePath -PathType Leaf)) {
    throw "1ファイルEXEが見つかりません: $exePath"
}

# 「純粋に1ファイル」であることを確認する。
$distItems = @(Get-ChildItem -LiteralPath $distPath -Force)
if ($distItems.Count -ne 1 -or
    $distItems[0].PSIsContainer -or
    $distItems[0].Name -ne 'CodexRateManager.exe') {
    $names = ($distItems | ForEach-Object { $_.Name }) -join ', '
    throw "dist が1ファイル構成ではありません。現在の内容: $names"
}

$sizeMB = [Math]::Round((Get-Item -LiteralPath $exePath).Length / 1MB, 1)

Write-Host ''
Write-Host '========================================'
Write-Host '  ONEFILE EXE build completed'
Write-Host '========================================'
Write-Host "生成先 : $exePath"
Write-Host "サイズ : $sizeMB MB"
