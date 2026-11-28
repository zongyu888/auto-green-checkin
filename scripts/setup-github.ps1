<#
  一键部署 GitHub + Gitee 双平台自动打卡仓库。

  用法(在本项目根目录打开 PowerShell 执行):
    .\scripts\setup-github.ps1 `
        -GitName  "你的GitHub昵称" `
        -GitEmail "两个账号都绑定过的邮箱" `
        -GiteeToken "gitee私人令牌(勾选 projects 权限)" `
        -Backfill 30

  可选参数:
    -Repo       GitHub 仓库名(默认 auto-green-checkin;脚本自动取 gh 登录用户)
    -GiteeRepo  Gitee 仓库名(默认与 Repo 同名)
    -Private    建私有仓库(默认公开,公开仓库 Actions 免费无限时长)
    -NoBackfill 不回填历史,只从今天开始

  前置:
    1. 已安装 gh 并执行过 gh auth login(需要 repo + workflow 权限);
    2. 有一个 Gitee 私人令牌:Gitee → 设置 → 私人令牌 → 新建,勾选 projects;
    3. GitEmail 必须同时绑定在 GitHub 和 Gitee 账号上(贡献图才双端点亮)。

  脚本流程:
    初始化 git → 本地回填历史提交 → 建 GitHub 仓库并推送 → 建 Gitee 仓库并推送
    → 写入 4 个 Actions Secrets → 可选触发一次 workflow 验证。
#>
[CmdletBinding()]
param(
  [string]$Repo = "auto-green-checkin",
  [string]$GiteeRepo = "",
  [string]$GitName = "",
  # 默认使用已确认的邮箱;前提:该邮箱同时绑定在 GitHub 和 Gitee 账号上
  [string]$GitEmail = "moujimeng61739@163.com",
  [string]$GiteeToken = "",
  [int]$Backfill = 30,
  [switch]$Private,
  [switch]$NoBackfill
)

# PS 5.1 下原生命令(git/gh)的 stderr 遇 Stop 会打断脚本,沿用 aiven 项目的做法:
$ErrorActionPreference = "Continue"
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }
$root = Split-Path -Parent $PSScriptRoot

function Fail([string]$msg) { Write-Host "[失败] $msg" -ForegroundColor Red; exit 1 }
function Ok([string]$msg) { Write-Host "[完成] $msg" -ForegroundColor Green }

if (-not $GitEmail) { Fail "必须传 -GitEmail(需同时绑定 GitHub 和 Gitee 账号)" }
if (-not $GitName)  { $GitName = ($GitEmail -split '@')[0]; Write-Host "[提示] 未传 -GitName,使用 $GitName" }
if (-not $GiteeToken) { $GiteeToken = $env:GITEE_TOKEN }
if (-not $GiteeToken) { Fail "必须传 -GiteeToken 或设置环境变量 GITEE_TOKEN(Gitee 私人令牌,勾选 projects)" }

# ---------- 0) 工具检查 ----------
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { Fail "未安装 gh CLI,请先安装并 gh auth login" }
gh auth status 2>$null
if ($LASTEXITCODE -ne 0) { Fail "gh 未登录,请先执行 gh auth login" }

# ---------- 1) 初始化本地仓库 + 首次提交 ----------
Push-Location $root
try {
  if (-not (Test-Path ".git")) {
    git init -b main 2>$null
    if (-not (Test-Path ".git")) { Fail "git init 失败" }
  }
  # 白名单提交,避免误带上级目录的敏感文件
  $files = @(".github", "scripts", "data", ".gitignore", "README.md", "gitee-go-pipeline.yml") |
    Where-Object { Test-Path (Join-Path $root $_) }
  git add @files
  git -c user.name="$GitName" -c user.email="$GitEmail" `
      commit -m "init: 双平台自动打卡仓库" 2>$null
  if (-not (git rev-parse HEAD 2>$null)) { Fail "首次提交失败" }
  Ok "本地仓库就绪($((git rev-list --count HEAD)) 个提交)"

  # ---------- 2) 本地回填历史 ----------
  if (-not $NoBackfill -and $Backfill -gt 0) {
    Write-Host "[进行] 本地回填最近 $Backfill 天的打卡提交..."
    $env:GIT_NAME = $GitName; $env:GIT_EMAIL = $GitEmail; $env:DRY_RUN = "1"
    python "$root\scripts\green.py" --backfill $Backfill --min 2 --max 4
    Remove-Item Env:DRY_RUN
    if ($LASTEXITCODE -ne 0) { Fail "回填失败,请检查上方报错" }
    Ok "回填完成,共 $((git rev-list --count HEAD)) 个提交"
  }

  # ---------- 3) 建 GitHub 仓库并推送 ----------
  $ghUser = gh api user --jq .login
  if (-not $ghUser) { Fail "获取 GitHub 用户名失败" }
  $visibility = @(); if ($Private) { $visibility = @("--private") } else { $visibility = @("--public") }
  gh repo view "$ghUser/$Repo" 2>$null
  if ($LASTEXITCODE -ne 0) {
    gh repo create $Repo @visibility --source . --push
    if ($LASTEXITCODE -ne 0) { Fail "创建 GitHub 仓库失败(同名仓库已存在可改 -Repo 参数)" }
  } else {
    Write-Host "[提示] GitHub 仓库已存在,直接使用"
    git remote remove origin 2>$null
    git remote add origin "https://github.com/$ghUser/$Repo.git"
    git push -u origin main
  }
  Ok "GitHub 仓库: https://github.com/$ghUser/$Repo"

  # ---------- 4) 建 Gitee 仓库并推送 ----------
  $giteeUser = (Invoke-RestMethod -Uri "https://gitee.com/api/v5/user?access_token=$GiteeToken").login
  if (-not $giteeUser) { Fail "获取 Gitee 用户名失败,请检查令牌" }
  if (-not $GiteeRepo) { $GiteeRepo = $Repo }
  $body = @{
    access_token = $GiteeToken
    name         = $GiteeRepo
    private      = [bool]$Private
    auto_init    = $false
    description  = "GitHub+Gitee 双平台自动打卡提交"
  }
  try {
    Invoke-RestMethod -Method Post -Uri "https://gitee.com/api/v5/user/repos" -Body $body | Out-Null
    Write-Host "[提示] Gitee 仓库已创建"
  } catch {
    Write-Host "[提示] Gitee 仓库创建跳过(多半是同名仓库已存在,继续用现有仓库)"
  }
  git remote remove gitee-tmp 2>$null
  git push "https://oauth2:$GiteeToken@gitee.com/$giteeUser/$GiteeRepo.git" main:main
  if ($LASTEXITCODE -ne 0) { Fail "推送 Gitee 失败(若提示 non-fast-forward,删除 Gitee 上同名仓库后重跑本脚本)" }
  Ok "Gitee 仓库: https://gitee.com/$giteeUser/$GiteeRepo"

  # ---------- 5) 写入 Actions Secrets ----------
  "CHECKIN_GIT_NAME=$GitName", "CHECKIN_GIT_EMAIL=$GitEmail" |
    ForEach-Object { $k, $v = $_ -split '=', 2; $v | gh secret set $k -R "$ghUser/$Repo" }
  $GiteeToken | gh secret set GITEE_TOKEN -R "$ghUser/$Repo"
  "$giteeUser/$GiteeRepo" | gh secret set GITEE_REPO_URL -R "$ghUser/$Repo"
  Ok "4 个 Secrets 已写入 GitHub 仓库"

  Write-Host ""
  Ok "全部完成!贡献墙今天开始自动点亮。"
  Write-Host "  - 手动验证: GitHub 仓库 → Actions → Auto Green 自动打卡 → Run workflow"
  Write-Host "  - 效果查看: https://github.com/$ghUser (个人主页贡献墙)"
  Write-Host "              https://gitee.com/$giteeUser (Gitee 个人主页)"
} finally {
  Pop-Location
}
