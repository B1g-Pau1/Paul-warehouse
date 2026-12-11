$ErrorActionPreference = "Stop"
$ws = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ws

$git = (Get-Command git -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
if (-not $git) { $git = "C:\Program Files\Git\cmd\git.exe" }
if (-not (Test-Path $git)) { throw "未找到 Git，请先安装 Git。" }

Write-Host "=== 绑定并推送到 Git 远程仓库 ===" -ForegroundColor Cyan
$existingUrl = (& $git remote get-url origin 2>$null)
if ($existingUrl) {
  Write-Host "当前已绑定远程仓库：$existingUrl" -ForegroundColor Green
  $inputUrl = Read-Host "直接按回车立即推送到该仓库（如需更换地址，请粘贴新地址）"
  $remoteUrl = $inputUrl.Trim()
  if ($remoteUrl) {
    & $git remote set-url origin $remoteUrl
  }
} else {
  $remoteUrl = (Read-Host "请粘贴仓库 HTTPS 地址（如 https://github.com/B1g-Pau1/Paul-warehouse.git）").Trim()
  if (-not $remoteUrl) { throw "仓库地址不能为空" }
  & $git remote add origin $remoteUrl
}

$branch = (& $git rev-parse --abbrev-ref HEAD).Trim()
if (-not $branch -or $branch -eq "HEAD") { $branch = "main" }

Write-Host "`n正在推送当前代码到 origin/$branch（若弹出 GitHub/Gitee 登录窗，点击授权即可，后续自动记住密码）..." -ForegroundColor Cyan
& $git push -u origin $branch
if ($LASTEXITCODE -eq 0) {
  Write-Host "`n推送成功！此后另一台电脑 push 更新后，本机工作台会在 30 秒内自动拉取并生效。" -ForegroundColor Green
} else {
  throw "推送失败，请检查网络、仓库地址或账号授权。"
}
Read-Host "按回车键退出"
