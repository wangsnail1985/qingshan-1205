# qingshan-1205 — 青山政务智能体平台（合并仓库）

本仓库是**一个 git 仓库、两个 Python 包**：

| 包 | 位置 | 角色 |
|----|------|------|
| `octop-harness` | 仓库根（`pyproject.toml` + `src/octop_harness/`） | Agent 运行时库：工具、技能、后端、中间件、记忆。**被应用按版本 pin** |
| `octop`（Coxwork） | `Octop-origin/` | 产品：FastAPI 后端 + React 前端 + Electron 桌面壳 + 部署 |

依赖方向（禁止反向）：`Octop-origin/dashboard` → `Octop-origin/src/octop/api` → `infra` → `octop-harness`

> **给 AI 代理：先读 [AGENTS.md](AGENTS.md)，再读 [docs/INDEX.md](docs/INDEX.md)。**
> 本文只讲「这是什么」和「怎么跑起来」。

## 目录速览

```
├─ AGENTS.md             AI 入口：仓库地图、命名陷阱、命令、生成物清单、红线
├─ README.md             本文
├─ pyproject.toml        ← 这是 octop-harness 包的 pyproject，不是应用的
├─ CHANGELOG.md          harness 包的变更日志
├─ src/octop_harness/    harness 源码
├─ tests/                harness 测试
├─ docs/                 跨包文档（INDEX.md、记忆模块说明.md、plans/、upstream/）
├─ else/                 无法归类的文件（见 else/README.md）
├─ Octop-origin/         应用（git subtree，锚点 = octop-qingshan-kb 分支；内部结构不要动）
├─ .octop-data/          运行数据（已 gitignore；OCTOP_HOME 指向这里）
└─ .zcode/               工作区工具（已 gitignore）
```

## 快速开始

```bash
# 1. 后端环境（Octop-origin 自带 venv 与 uv.lock）
cd Octop-origin && python -m uv sync

# 2. 前端（产物写入 ../src/octop/dashboard，后端按请求从磁盘读，无需重启）
cd Octop-origin/dashboard && npm ci && npm run build

# 3. 启动：OCTOP_HOME 必须是环境变量，应用不读 .env 文件
export OCTOP_HOME='D:\qingshan-1205\.octop-data'
Octop-origin/.venv/Scripts/octop.exe run          # http://127.0.0.1:8088
```

测试：

```bash
cd Octop-origin && python -m uv run pytest -m "not live"    # 应用后端
cd Octop-origin/dashboard && npx tsc -b                     # 前端类型检查
python -m pytest                                             # 仓库根 = harness 测试
```

## 上游与同步

| 远程 | 地址 | 用途 |
|------|------|------|
| `origin` | `wangsnail1985/octop-harness` | harness 上游（分支 `master`） |
| `octop-origin` | `wangsnail1985/Octop-origin` | 应用上游（分支 `octop-qingshan-kb`） |
| `qingshan-1205` | `wangsnail1985/qingshan-1205` | 本合并仓库（分支 `main`） |

```bash
# 同步 kb 分支代码（Octop-origin 是 subtree）
git fetch octop-origin octop-qingshan-kb && git merge -X subtree=Octop-origin FETCH_HEAD

# 重生成 kb 全量补丁（基线 87999e0c）
git diff 87999e0c HEAD:Octop-origin --binary -- ':(exclude)kb-modify.patch' > Octop-origin/kb-modify.patch
```

GitHub 直连会被重置，必须走代理：`export HTTPS_PROXY=http://127.0.0.1:10792`，并设 `GCM_INTERACTIVE=never`、`GIT_TERMINAL_PROMPT=0`。

## 当前必须知道的三件事

1. **应用运行的是 pin 版本的 harness**（GitHub `v1.0.11-qingshan.3`，装在 `Octop-origin/.venv` 里），**不是**仓库里的 `src/octop_harness`。改 harness 源码后必须重新安装才生效。
2. **`Octop-origin/` 是 subtree 锚点**，内部目录结构不要重排（Makefile、vite、CI、helm、fnos 全部以它自身为根写相对路径）。
3. **`.octop-data/` 是运行数据**（含真实密钥与用户数据），已 gitignore：不要提交、不要删除。

## 许可

MIT，见 [LICENSE](LICENSE)。`Octop-origin/` 与 `Octop-origin/fnos/` 各自带一份相同文本的 LICENSE，属于不同分发单元。

上游 octop-harness 的原始 README 归档在 [docs/upstream/octop-harness/README.md](docs/upstream/octop-harness/README.md)。
