# Auto Green 自动打卡(GitHub + Gitee 双平台)

> 定时自动提交,让 GitHub 和 Gitee 个人主页的贡献墙持续点亮。
> 方案来源:参考了 [auto-green](https://github.com/LiangLliu/auto-green)、
> [AutoGreen](https://github.com/XiaoCaoAskedForHelp/AutoGreen)、
> [github-green](https://github.com/fundgao/github-green) 等开源项目的通用做法
> (CI 定时 + 自动 commit),在其基础上补齐了**双平台推送、历史回填、幂等防重、中文一键部署**。

## 原理

```
GitHub Actions 定时(北京 09:23 / 16:47 / 21:31,错峰)
        │  每次 1~3 次随机提交,单日上限 8 次
        ▼
scripts/green.py 往 data/checkin-log.md 追加一行打卡记录 → git commit(随机提交时间)
        │
        ├── push origin  → GitHub 贡献墙 ✓
        └── push gitee   → Gitee  贡献墙 ✓(用私人令牌临时拼 URL,令牌不落盘)
```

- **随机不规则模式**:工作日约 20% 完全空缺、周末约 45% 空缺;有提交的日子次数按加权随机
  (1~2 次最常见,偶尔 4~5 次),贡献墙不是整齐划一的"全绿",更像真人节奏;
- 提交时间随机落在当天 08:00~23:30,色块深浅更自然;
- 空缺/次数决策用"固定种子+日期"生成:同一天早中晚三次定时运行结果一致,
  空缺日真的全天空缺,不会反复掷骰子;
- 每天打卡让仓库始终有活动,可避免"60 天无活动定时工作流被停用"的问题;
- 脚本幂等:同一天重复运行不会无限堆提交。

## 目录结构

```
.github/workflows/auto-green.yml   # GitHub Actions 定时任务(主力方案)
gitee-go-pipeline.yml              # Gitee Go 流水线参考模板(可选,Gitee 侧执行)
scripts/green.py                   # 核心脚本:随机提交 / 回填 / 双平台推送
scripts/setup-github.ps1           # Windows 一键部署
scripts/setup.sh                   # Linux/服务器 一键部署
data/checkin-log.md                # 打卡日志(提交数据源,自动追加)
```

## 快速开始(推荐:一键部署)

前置准备:
1. `gh auth login` 登录 GitHub CLI(没有就先 `winget install GitHub.cli`);
2. 到 Gitee → 设置 → 私人令牌 → **生成新令牌**,勾选 `projects` 权限;
3. 确认一个 **同时绑定在 GitHub 和 Gitee 账号上的邮箱**(贡献图只统计邮箱匹配的提交)。

在本项目根目录打开 PowerShell(邮箱已内置默认值 `moujimeng61739@163.com`,
如需换邮箱用 `-GitEmail` 覆盖;该邮箱必须同时绑定在 GitHub 和 Gitee 账号上):

```powershell
.\scripts\setup-github.ps1 `
    -GiteeToken "gpt_xxxxxxxx" `
    -Backfill 60
```

脚本会自动完成:建 GitHub 仓库 → 建 Gitee 仓库 → 本地回填 60 天随机历史(含空缺日)→ 推送双平台 → 写入 4 个 Secrets。
结束后手动跑一次验证:仓库 → **Actions → Auto Green 自动打卡 → Run workflow**。

## 手动部署(不用脚本)

1. 在 GitHub 建一个仓库(**建议公开**,公开仓库 Actions 免费不限时长),Gitee 建同名空仓库(不要勾选初始化 README);
2. 推送本项目全部文件到两个平台;
3. 在 GitHub 仓库 **Settings → Secrets and variables → Actions** 添加 4 个 Secrets:

| Secret | 值 | 说明 |
|---|---|---|
| `CHECKIN_GIT_NAME` | 你的昵称 | 提交者显示名 |
| `CHECKIN_GIT_EMAIL` | 双端都绑定的邮箱 | **必须**,否则贡献墙不亮 |
| `GITEE_TOKEN` | Gitee 私人令牌 | 勾选 `projects` 权限 |
| `GITEE_REPO_URL` | `gitee用户名/仓库名` | 推送目标 |

4. 到 Actions 页面手动触发一次 `Run workflow`,确认变绿。

## 常用操作

```bash
# 本地试跑(只生成提交,不推送)
python scripts/green.py

# 回填最近 90 天(默认就带约 20%/45% 的空缺日;已打过卡的日期自动跳过,可放心重复执行)
python scripts/green.py --backfill 90

# 调节"空缺比例":0 = 全绿,0.5 = 一半日子空缺(周末概率用 WEEKEND_SKIP_RATIO)
python scripts/green.py --backfill 90 --skip-ratio 0.1
```

想调整提交密度:改 workflow 里的 `min`/`max` 输入,或环境变量 `MIN_COMMITS`/`MAX_COMMITS`/`HARD_DAILY_CAP`。

## Gitee 侧方案(可选)

主力方案(GitHub Actions 定时跑、推送双平台)**不需要 Gitee CI**,Gitee 只是被推送的目标。
如果你想让任务直接跑在 Gitee 上:

1. Gitee 仓库 → 流水线 → 新建流水线,定时触发 + Shell 步骤执行 `python3 scripts/green.py`,完整模板见 `gitee-go-pipeline.yml`;
2. 注意 Gitee Go 免费额度为**每仓库 200 分钟构建时长**,每天 1 次够用,但额度用完流水线会停;
3. Gitee 侧执行时,把参数设置里配机密参数,并在 Gitee 仓库再加一条推送 GitHub 的令牌(GitHub → Settings → Developer settings → Fine-grained PAT)。

## 注意事项

- **时区**:GitHub cron 是 UTC;Actions 定时有 0~60 分钟延迟,偶发漏跑,第二天会正常;
- **邮箱不匹配**是最常见的"不亮"原因:提交邮箱必须绑定在对应平台账号上;
- 回填的提交**当天推送当天生效**,贡献墙按提交日期点亮历史格子;
- Gitee 仓库如果创建时自带了 README,脚本会自动强制覆盖一次(打卡仓库以本仓库为唯一数据源);
- 贡献墙只反映"提交次数",是自我激励和习惯养成的工具,**它不能代表真实工作量**,
  请不要把它用于简历造假等场合。

## 常见问题

**Q: 手动触发后没变绿?**
先看 Actions 运行日志:报 `未配置提交者邮箱` → 检查 `CHECKIN_GIT_EMAIL`;推送报 401 → Gitee 令牌没勾 `projects` 或已过期。

**Q: 隔了两个月突然停了?**
GitHub 会在仓库 60 天无活动后停用定时工作流。本方案每天自动提交,正常不会触发;万一停用了,去 Actions 页面手动 Run 一次即可重新启用。

**Q: 想换个提交内容?**
改 `scripts/green.py` 里的 `MESSAGES` 列表,或提交时把打卡日志改成别的数据文件。
