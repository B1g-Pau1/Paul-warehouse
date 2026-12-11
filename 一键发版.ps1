param(
  [string]$Message = ""
)
$ErrorActionPreference = "Stop"
$ws = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ws

$git = (Get-Command git -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
if (-not $git) { $git = "C:\Program Files\Git\cmd\git.exe" }
if (-not (Test-Path $git)) { throw "未找到 Git，请先安装 Git。" }

Write-Host "[1/3] 运行自动化测试（确保无回归问题）..." -ForegroundColor Cyan
& "$ws\.venv\Scripts\python.exe" -m pytest "$ws\tests\test_parsers_and_api.py" -q
if ($LASTEXITCODE -ne 0) { throw "测试未通过，已中止发版！" }

Write-Host "[2/3] 提交代码变更（data/ 与 uploads/ 已自动忽略）..." -ForegroundColor Cyan
& $git add -A
$status = & $git status --porcelain
if (-not $status) {
  Write-Host "当前没有代码变更需要发布。" -ForegroundColor Yellow
  exit 0
}
if (-not $Message) {
  $Message = "update: 工作台功能更新 (" + (Get-Date -Format "yyyy-MM-dd HH:mm") + ")"
}
& $git commit -m $Message

Write-Host "[3/3] 推送到远程仓库（公司端将在 30 秒内自动热更新）..." -ForegroundColor Cyan
& $git push
if ($LASTEXITCODE -eq 0) {
  Write-Host "发版成功！公司电脑工作台即将自动拉取并切换至新版。" -ForegroundColor Green
}
