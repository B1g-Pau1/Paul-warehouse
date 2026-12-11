$ErrorActionPreference = "Stop"
$ws = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ws

$git = (Get-Command git -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
if (-not $git) { $git = "C:\Program Files\Git\cmd\git.exe" }
if (-not (Test-Path $git)) { throw "未找到 Git，请先安装 Git。" }

Write-Host "=== 绑定 Git 私有仓库（Gitee / GitHub） ===" -ForegroundColor Cyan
Write-Host "请先在 Gitee 或 GitHub 创建一个【空私有仓库】，复制它的 HTTPS 地址（例如 https://gitee.com/你的账号/workbench.git）"
$remoteUrl = Read-Host "请粘贴仓库 HTTPS 地址"
$remoteUrl = $remoteUrl.Trim()
if (-not $remoteUrl) { throw "仓库地址不能为空" }

$existing = & $git remote 2>$null
if ($existing -contains "origin") {
  & $git remote set-url origin $remoteUrl
} else {
  & $git remote add origin $remoteUrl
}

$branch = (& $git rev-parse --abbrev-ref HEAD).Trim()
if (-not $branch -or $branch -eq "HEAD") { $branch = "main" }

Write-Host "正在推送当前代码到 origin/$branch（如弹出登录窗口，请按提示登录你的 Gitee/GitHub 账号）..."
& $git push -u origin $branch
if ($LASTEXITCODE -eq 0) {
  Write-Host "`n绑定并首次推送成功！此后另一台电脑 push 更新后，本机工作台会在 30 秒内自动拉取并生效。" -ForegroundColor Green
} else {
  throw "推送失败，请检查仓库地址或账号权限。"
}
Read-Host "按回车键退出"
