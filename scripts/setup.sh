#!/usr/bin/env bash
# 一键部署 GitHub + Gitee 双平台自动打卡仓库(Linux/服务器版,与 setup-github.ps1 等效)
#
# 用法:
#   GITEE_TOKEN=gitee私人令牌 ./scripts/setup.sh \
#     -r 用户名/auto-green-checkin \
#     -n "你的昵称" \
#     -e "两个账号都绑定过的邮箱" \
#     -b 30          # 回填最近 30 天
#
# 前置: 已安装 git、gh(且 gh auth login)、python3,并有 Gitee 私人令牌(勾选 projects)。
set -euo pipefail

REPO=""; GIT_NAME=""; GIT_EMAIL="moujimeng61739@163.com"; BACKFILL=30
GITEE_TOKEN="${GITEE_TOKEN:-}"
while getopts "r:n:e:b:h" opt; do
  case "$opt" in
    r) REPO="$OPTARG" ;;
    n) GIT_NAME="$OPTARG" ;;
    e) GIT_EMAIL="$OPTARG" ;;
    b) BACKFILL="$OPTARG" ;;
    *) echo "用法: $0 -r 用户名/仓库名 -n 昵称 -e 邮箱 [-b 回填天数]"; exit 1 ;;
  esac
done

command -v gh >/dev/null || { echo "[失败] 请先安装 gh 并 gh auth login"; exit 1; }
[ -n "$GIT_EMAIL" ] || { echo "[失败] 必须传 -e(邮箱需同时绑定 GitHub 和 Gitee)"; exit 1; }
[ -n "$GITEE_TOKEN" ] || { echo "[失败] 请通过环境变量 GITEE_TOKEN 传入 Gitee 私人令牌"; exit 1; }
[ -n "$GIT_NAME" ] || GIT_NAME="${GIT_EMAIL%%@*}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
GH_USER="$(gh api user --jq .login)"
REPO="${REPO:-$GH_USER/auto-green-checkin}"
REPO_NAME="${REPO##*/}"
VISIBILITY_ARG="--public"   # 需要 -Private 时手动改成 --private

cd "$ROOT"

# 1) 初始化 + 首次提交(白名单)
[ -d .git ] || git init -b main
git add .github scripts data .gitignore README.md gitee-go-pipeline.yml 2>/dev/null || true
git -c user.name="$GIT_NAME" -c user.email="$GIT_EMAIL" \
    commit -m "init: 双平台自动打卡仓库" --no-verify || true

# 2) 本地回填历史
if [ "$BACKFILL" -gt 0 ]; then
  echo "[进行] 本地回填最近 $BACKFILL 天..."
  GIT_NAME="$GIT_NAME" GIT_EMAIL="$GIT_EMAIL" DRY_RUN=1 \
    python3 scripts/green.py --backfill "$BACKFILL" --min 2 --max 4
fi

# 3) GitHub 仓库 + 推送
gh repo view "$REPO" >/dev/null 2>&1 || gh repo create "$REPO_NAME" $VISIBILITY_ARG --source . --push
gh repo view "$REPO" >/dev/null 2>&1 || { echo "[失败] GitHub 仓库创建/推送失败"; exit 1; }
echo "[完成] GitHub: https://github.com/$REPO"

# 4) Gitee 仓库 + 推送
GITEE_USER="$(curl -s "https://gitee.com/api/v5/user?access_token=$GITEE_TOKEN" | python3 -c 'import sys,json;print(json.load(sys.stdin)["login"])')"
curl -s -X POST "https://gitee.com/api/v5/user/repos" \
  -d "access_token=$GITEE_TOKEN" -d "name=$REPO_NAME" -d "auto_init=false" \
  -d "description=GitHub+Gitee 双平台自动打卡提交" >/dev/null
git push "https://oauth2:$GITEE_TOKEN@gitee.com/$GITEE_USER/$REPO_NAME.git" main:main
echo "[完成] Gitee: https://gitee.com/$GITEE_USER/$REPO_NAME"

# 5) Secrets
printf '%s' "$GIT_NAME"      | gh secret set CHECKIN_GIT_NAME -R "$REPO"
printf '%s' "$GIT_EMAIL"     | gh secret set CHECKIN_GIT_EMAIL -R "$REPO"
printf '%s' "$GITEE_TOKEN"   | gh secret set GITEE_TOKEN -R "$REPO"
printf '%s' "$GITEE_USER/$REPO_NAME" | gh secret set GITEE_REPO_URL -R "$REPO"
echo "[完成] Secrets 已写入,部署结束!"
echo "  手动验证: GitHub 仓库 → Actions → Auto Green 自动打卡 → Run workflow"
