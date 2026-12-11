$ErrorActionPreference = "Stop"
$ws = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ws

$py = Join-Path $ws ".venv\Scripts\python.exe"
$pyi = Join-Path $ws ".venv\Scripts\pyinstaller.exe"

Write-Host "[1/3] 生成图标..."
& $py (Join-Path $ws "desktop\make_icon.py")

Write-Host "[2/3] PyInstaller 打包桌面端 EXE..."
& $pyi `
  --noconfirm `
  --clean `
  --onefile `
  --windowed `
  --icon (Join-Path $ws "desktop\icon.ico") `
  --name "恩顿采购跟单工作台" `
  --paths $ws `
  --collect-submodules "app" `
  --add-data "static;static" `
  --add-data "desktop\icon.ico;desktop" `
  --hidden-import "multipart" `
  --hidden-import "python_multipart" `
  --hidden-import "xlrd" `
  --hidden-import "openpyxl" `
  --hidden-import "pypdf" `
  --hidden-import "httpx" `
  --hidden-import "anyio._backends._asyncio" `
  --hidden-import "uvicorn.logging" `
  --hidden-import "uvicorn.loops" `
  --hidden-import "uvicorn.loops.auto" `
  --hidden-import "uvicorn.protocols" `
  --hidden-import "uvicorn.protocols.http" `
  --hidden-import "uvicorn.protocols.http.auto" `
  --hidden-import "uvicorn.lifespan" `
  --hidden-import "uvicorn.lifespan.on" `
  --hidden-import "pystray._win32" `
  --hidden-import "PIL._tkinter_finder" `
  (Join-Path $ws "desktop\launcher.py")

Write-Host "[3/3] 清理构建中间缓存..."
if (Test-Path (Join-Path $ws "build")) { Remove-Item -Recurse -Force (Join-Path $ws "build") }
Get-ChildItem $ws -Filter "*.spec" | Remove-Item -Force -ErrorAction SilentlyContinue

$exePath = Join-Path $ws "dist\恩顿采购跟单工作台.exe"
if (Test-Path $exePath) {
  Write-Host "打包成功：$exePath"
} else {
  throw "打包失败，未找到输出 exe"
}
