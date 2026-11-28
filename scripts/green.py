#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GitHub / Gitee 双平台自动打卡提交脚本(零依赖,Python 3.9+)。

它做的事:
  1. 按"今天的随机次数"往 data/checkin-log.md 追加打卡记录并提交,
     提交时间随机落在当天 08:00~23:30(北京时间),让贡献墙看起来自然;
  2. --backfill N 可把最近 N 天一次性回填(提交日期回写,适合新仓库开荒);
  3. 结束后把当前分支推送到 GitHub(origin)和 Gitee(用 GITEE_TOKEN 临时拼 URL,
     不把令牌写进 .git/config)。

环境变量(都可以不填,走默认值):
  GIT_NAME / GIT_EMAIL   提交者身份。GIT_EMAIL 必须同时绑定在 GitHub 和 Gitee
                         账号上,贡献图才会双端点亮。
  MIN_COMMITS/MAX_COMMITS 有提交的日期里,单日目标次数的上下限(默认 1~5,加权随机)
  HARD_DAILY_CAP         单日提交总数硬上限,防止手动+定时重复堆提交(默认 8)
  SKIP_RATIO             工作日空缺概率(默认 0.2 ≈ 20% 的日子完全没有提交)
  WEEKEND_SKIP_RATIO     周末空缺概率(默认 0.45,周末更容易"休息")
  CHECKIN_SEED           随机种子,默认 "auto-green-v1";固定种子保证同一天多次
                         运行结果一致 —— 空缺日全天真的空缺,而不是每跑一次掷一次骰子
  PUSH_REMOTES           空格分隔的推送目标,默认 "origin gitee"
  GITEE_TOKEN            Gitee 私人令牌(勾选 projects 权限)
  GITEE_REPO_URL         Gitee 仓库,支持 "用户名/仓库名" 或完整 https 地址
  DRY_RUN                1 = 只生成提交不推送(本地试跑)

用法:
  python scripts/green.py                 # 只做今天(按当天目标补齐)
  python scripts/green.py --backfill 90   # 回填最近 90 天(已打过卡的日期自动跳过)
"""
import argparse
import os
import random
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CST = timezone(timedelta(hours=8))  # 统一用北京时间生成提交时间
LOG_FILE = Path("data/checkin-log.md")

# 有提交的日子里,单日次数的加权分布(对应 1,2,3,... 次):
# 1~2 次最常见,5 次以上很少 —— 避免每天次数雷同,贡献墙深浅更自然
COUNT_WEIGHTS = [40, 25, 15, 10, 6, 4, 2, 2, 1, 1, 1, 1]

MESSAGES = [
    "每日打卡:保持提交习惯",
    "打卡 a commit a day keeps idleness away",
    "例行签到,顺手同步记录",
    "今日份提交已到账",
    "维护:更新打卡日志",
    "checkpoint:日常同步",
    "chore: 每日打卡记录",
    "签到打卡,持续推进",
    "记录今天的一次签到",
    "routine: daily check-in",
    "日常提交,勿念",
    "打卡!今天也在坚持",
]


def log(msg: str) -> None:
    print(msg, flush=True)


def git(*args, env_extra=None, check=True):
    """执行一条 git 命令;check=False 时只返回结果不抛错(用于探测)。"""
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    r = subprocess.run(["git", *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    if check and r.returncode != 0:
        err = (r.stderr or r.stdout or "").strip()
        raise RuntimeError(f"git {' '.join(args)} 失败: {err}")
    return r


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def ensure_identity() -> None:
    """保证提交归属到本人账号:优先用环境变量,其次沿用仓库现有配置。"""
    name = os.environ.get("GIT_NAME", "").strip()
    email = os.environ.get("GIT_EMAIL", "").strip()
    if name:
        git("config", "user.name", name)
    if email:
        git("config", "user.email", email)
    cur_name = git("config", "user.name", check=False).stdout.strip()
    cur_email = git("config", "user.email", check=False).stdout.strip()
    if not cur_email:
        raise RuntimeError(
            "未配置提交者邮箱(环境变量 GIT_EMAIL 或 git config user.email)。"
            "没有邮箱的提交不会计入任何平台的贡献图。"
        )
    log(f"提交身份: {cur_name or '?'} <{cur_email}>")


def count_commits_on(date_str: str) -> int:
    """按日志行前缀统计某天的打卡次数,保证脚本重复执行是幂等的。"""
    if not LOG_FILE.exists():
        return 0
    prefix = f"- {date_str} "
    with LOG_FILE.open("r", encoding="utf-8") as f:
        return sum(1 for line in f if line.startswith(prefix))


def random_times(day: datetime, n: int, now: datetime) -> list:
    """生成某天 n 个升序的随机提交时刻(默认窗口 08:00~23:30;今天不超过当前时刻)。"""
    if n <= 0:
        return []
    start = day.replace(hour=8, minute=0, second=0, microsecond=0)
    end = day.replace(hour=23, minute=30, second=0, microsecond=0)
    if day.date() == now.date():
        if now < start:                      # 凌晨触发的定时任务:窗口改到 00:05~当前
            start = day.replace(hour=0, minute=5, second=0, microsecond=0)
        end = min(end, now - timedelta(minutes=1))
    if end <= start:
        # 凌晨刚过、可用窗口不足 1 分钟:只做 1 次,时间取当前时刻前 1 分钟
        # (剩余目标由当天后续的定时运行自动补齐)
        return [max(now - timedelta(minutes=1), day.replace(hour=0, minute=0))]
    total = int((end - start).total_seconds())
    picks = sorted(random.sample(range(0, total), k=min(n, total)))
    return [start + timedelta(seconds=p) for p in picks]


def make_commit(at: datetime, message: str, seq: int) -> None:
    """追加一行打卡日志,并把 author/committer 时间都固定到指定时刻。"""
    iso = at.isoformat(timespec="seconds")
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(f"- {at:%Y-%m-%d %H:%M} 第 {seq} 次打卡 · {message}\n")
    path = str(LOG_FILE).replace("\\", "/")
    git("add", path)
    # 贡献图统计的是提交时间,author/committer 两个日期都要回写
    git("commit", "-m", message, "--no-verify",
        env_extra={"GIT_AUTHOR_DATE": iso, "GIT_COMMITTER_DATE": iso})


def plan_for_date(day: datetime, lo: int, hi: int, skip_override=None) -> int:
    """为某天规划一个"稳定"的目标提交数(0 = 该天空缺)。

    用 固定种子+日期 做伪随机:同一天无论脚本跑多少次(早中晚三次定时、手动重跑),
    目标值都一致。这样空缺日会整天空缺,而不是三次运行各掷一次骰子。
    """
    seed = os.environ.get("CHECKIN_SEED", "auto-green-v1")
    rng = random.Random(f"{seed}|{day:%Y-%m-%d}")
    if skip_override is not None:
        skip_p = skip_override
    else:
        skip_p = (_float_env("WEEKEND_SKIP_RATIO", 0.45) if day.weekday() >= 5
                  else _float_env("SKIP_RATIO", 0.2))
    if rng.random() < skip_p:
        return 0
    lo, hi = max(lo, 1), max(hi, max(lo, 1))
    span = hi - lo + 1
    weights = COUNT_WEIGHTS[:span]
    if len(weights) < span:
        weights += [1] * (span - len(weights))
    return rng.choices(range(lo, hi + 1), weights=weights, k=1)[0]


def checkin_day(day: datetime, now: datetime, lo: int, hi: int,
                skip_override, hard_cap: int, force: bool) -> int:
    """按当天目标补齐打卡提交,返回实际新增数。"""
    date_str = f"{day:%Y-%m-%d}"
    existing = count_commits_on(date_str)
    is_today = day.date() == now.date()
    target = plan_for_date(day, lo, hi, skip_override)
    if existing < target:
        n = min(target - existing, hard_cap - existing)
    elif force and is_today and existing < hard_cap:
        n = min(2, hard_cap - existing)      # 手动 --force-today:目标已满足也补 1~2 次
    else:
        if target == 0 and existing == 0:
            log(f"[空缺] {date_str} 随机休息日,不提交")
        else:
            log(f"[跳过] {date_str} 已达目标 {target} 次(现有 {existing})")
        return 0
    if n <= 0:
        return 0
    times = random_times(day, n, now)
    for i, t in enumerate(times, start=1):
        make_commit(t, random.choice(MESSAGES), existing + i)
    made = len(times)
    log(f"[完成] {date_str} 新增 {made} 次打卡提交(当天共 {existing + made})")
    return made


def push_all(dry_run: bool) -> None:
    remotes = os.environ.get("PUSH_REMOTES", "origin gitee").split()
    branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() or "main"
    if dry_run:
        log(f"[dry-run] 跳过推送(目标: {remotes or '无'},分支: {branch})")
        return
    pushed = 0
    for name in remotes:
        if name == "gitee":
            url = build_gitee_push_url()
            if not url:
                log("[跳过] 未配置 GITEE_TOKEN/GITEE_REPO_URL,本次只推 GitHub")
                continue
        elif name == "origin":
            url = None
            if git("remote", "get-url", "origin", check=False).returncode != 0:
                log("[跳过] 本地仓库没有 origin 远端(通常只在 CI 里需要推送)")
                continue
        else:
            log(f"[跳过] 未知推送目标: {name}")
            continue
        target = url if url else name
        host = "Gitee" if name == "gitee" else name
        try:
            git("push", target, f"HEAD:refs/heads/{branch}")
            log(f"[推送] {host} {branch} 完成")
            pushed += 1
        except RuntimeError as e:
            # Gitee 仓库若自带初始提交(README),普通推送会 non-fast-forward;
            # 打卡仓库以本仓库为唯一数据源,此时强制覆盖一次并明确记录
            if name == "gitee":
                log(f"[警告] 普通推送失败,尝试强制覆盖 Gitee: {e}")
                git("push", "--force", target, f"HEAD:refs/heads/{branch}")
                log(f"[推送] {host} {branch} 强制覆盖完成")
                pushed += 1
            else:
                raise
    log(f"共推送 {pushed} 个远端")


def build_gitee_push_url():
    """把 Gitee 私人令牌拼进临时推送 URL(仅存在于当次进程内存,不写进 .git/config)。"""
    token = os.environ.get("GITEE_TOKEN", "").strip()
    repo = os.environ.get("GITEE_REPO_URL", "").strip()
    if not token or not repo:
        return None
    if repo.startswith("http"):
        path = repo.rstrip("/").removeprefix("https://").removeprefix("http://")
    else:
        path = repo.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    return f"https://oauth2:{token}@gitee.com/{path}.git"


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

    ap = argparse.ArgumentParser(description="GitHub/Gitee 自动打卡提交")
    ap.add_argument("--backfill", type=int, default=0, help="回填最近 N 天(0 = 只做今天)")
    ap.add_argument("--min", dest="min_c", type=int, default=None)
    ap.add_argument("--max", dest="max_c", type=int, default=None)
    ap.add_argument("--skip-ratio", dest="skip_ratio", type=float, default=None,
                    help="覆盖空缺概率(0~1);不传则工作日 20%%、周末 45%%")
    ap.add_argument("--hard-cap", dest="hard_cap", type=int, default=None)
    ap.add_argument("--force-today", action="store_true", help="当天目标已满足仍补 1~2 次")
    ap.add_argument("--dry-run", action="store_true", help="只生成提交,不推送")
    args = ap.parse_args()

    lo = args.min_c if args.min_c is not None else _int_env("MIN_COMMITS", 1)
    hi = args.max_c if args.max_c is not None else _int_env("MAX_COMMITS", 5)
    if args.skip_ratio is not None:
        skip_override = args.skip_ratio
    elif "SKIP_RATIO" in os.environ:
        skip_override = _float_env("SKIP_RATIO", 0.2)
    else:
        skip_override = None      # 使用工作日/周末两套默认空缺概率
    hard_cap = args.hard_cap if args.hard_cap is not None else _int_env("HARD_DAILY_CAP", 8)

    if git("rev-parse", "--is-inside-work-tree", check=False).returncode != 0:
        raise RuntimeError("当前目录不是 git 仓库,请先 git init / 在仓库根目录运行")
    ensure_identity()

    now = datetime.now(CST)
    total = 0
    if args.backfill > 0:
        for i in range(args.backfill, 0, -1):   # 从最早的一天往今天补
            day = now - timedelta(days=i)
            total += checkin_day(day, now, lo, hi, skip_override, hard_cap, False)
    total += checkin_day(now, now, lo, hi, skip_override, hard_cap, args.force_today)

    log(f"本次共生成 {total} 次提交")
    if total > 0 or not args.dry_run:
        push_all(args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
