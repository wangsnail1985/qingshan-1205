# AGENTS.md — AI 导航总图

本文件是 AI 代理在本仓库的**唯一入口**。顺序：先读本文 → 再读 `docs/INDEX.md` → 按需下钻到具体文件。

## 1. 仓库是什么

**一个 git 仓库、两个 Python 包**：

| 包 | 位置 | 角色 |
|----|------|------|
| `octop-harness` | 仓库根（`pyproject.toml` + `src/octop_harness/`） | Agent 运行时库：工具、技能、后端、中间件、记忆。**被应用按版本 pin** |
| `octop`（Coxwork） | `Octop-origin/` | 产品：FastAPI 后端 + React 前端 + Electron 桌面壳 + 部署 |

依赖方向（禁止反向）：`Octop-origin/dashboard` → `Octop-origin/src/octop/api` → `infra` → `octop-harness`。

## 2. 目录地图

```
├─ AGENTS.md            本文
├─ README.md            项目总览与快速开始
├─ pyproject.toml       octop-harness 包的 pyproject（不是应用的）
├─ CHANGELOG.md         harness 包变更日志
├─ src/octop_harness/   harness 源码（541 文件）
├─ tests/               harness 测试
├─ docs/                跨包文档：INDEX.md、记忆模块说明.md、plans/、upstream/
├─ else/                无法归类的文件（规则与登记见 else/README.md）
├─ Octop-origin/        应用（git subtree，锚点 = octop-qingshan-kb；内部结构不要动）
├─ .octop-data/         运行数据（gitignore；OCTOP_HOME 指向这里）
└─ .zcode/              工作区工具（gitignore）
```

## 3. 命名陷阱对照表（最容易搞错的地方）

| 名字 | 实际是什么 | 备注 |
|------|-----------|------|
| `Octop-origin/` | 应用源码目录 | **不是** git remote |
| `octop-origin` | git remote → `wangsnail1985/Octop-origin` | 分支 `octop-qingshan-kb` |
| `octop` | Python 包名 / CLI（`octop.exe run`，另有 `coxwork` 入口） | 装在 `Octop-origin/.venv` |
| `octop-harness` | PyPI 包名 = 仓库根 `pyproject.toml` = `src/octop_harness` | 应用按 tag pin 它 |
| `AGENTS.md` ×3 | 根（本文，导航）／`Octop-origin/AGENTS.md`（应用协作规范）／`src/octop_harness/builtin/md_files/{en,zh}/AGENTS.md`（**运行时提示词模板，不是仓库文档**） | 别把模板当规范改 |
| `docs/` ×2 | 根 = 跨包文档；`Octop-origin/docs` = 应用文档 | |
| `tests/` ×2 | 根 = harness 测试；`Octop-origin/tests` = 应用测试 | |
| `pyproject.toml` ×2 | 根 = harness；`Octop-origin/` = 应用 | |
| `CHANGELOG.md` ×2、`LICENSE` ×4 | 分属不同包 / 分发单元 | 内容相同属正常 |

## 4. 应用代码在哪（领域 → 目录）

`Octop-origin/src/octop/` 顶层只有四个包：`api/`（HTTP 适配层）、`cli/`、`i18n/`、`infra/`（领域层），外加 `config.py`、`launch.py`。

`infra/` 下是 **30 个平铺的领域目录**，按主题分组：

| 主题 | 目录 |
|------|------|
| 智能体 | `agents`（专家/子智能体/技能/记忆）、`agent_mcp`、`skills`、`market` |
| 知识库 | `knowledge`（解析/分块/索引/词面/融合/标题树/图谱/OCR） |
| 用户与权限 | `users`、`auth`、`crypto` |
| 通道与集成 | `gateway`、`bridge`、`connectors`、`cloud`、`control` |
| 数据与基础设施 | `db`、`backend`、`backup`、`migration`、`history`、`metrics`、`setup` |
| 其它 | `proactive`、`cron`、`voice`、`text_assist`、`utils`、`errors.py`、`app_config.py`、`server.py`、`desktop.py` |

前端：`Octop-origin/dashboard/src/{api,pages,components,locales,layouts}`；构建产物写到 `Octop-origin/src/octop/dashboard/`。

**定制落点的详细索引见 `Octop-origin/docs/代码结构说明-1202.md` §3。**

## 5. 常用命令

```bash
# 后端环境 / 前端 / 启动
cd Octop-origin && python -m uv sync
cd Octop-origin/dashboard && npm ci && npm run build
export OCTOP_HOME='D:\qingshan-1205\.octop-data' && Octop-origin/.venv/Scripts/octop.exe run   # 8088

# 测试
cd Octop-origin && python -m uv run pytest -m "not live"
cd Octop-origin/dashboard && npx tsc -b
python -m pytest                      # 仓库根 = harness 测试

# 同步 kb 分支（Octop-origin 是 subtree）
git fetch octop-origin octop-qingshan-kb && git merge -X subtree=Octop-origin FETCH_HEAD

# 重生成 kb 全量补丁（基线 87999e0c）
git diff 87999e0c HEAD:Octop-origin --binary -- ':(exclude)kb-modify.patch' > Octop-origin/kb-modify.patch
```

GitHub 直连会被重置：必须 `export HTTPS_PROXY=http://127.0.0.1:10792`，并设 `GCM_INTERACTIVE=never`、`GIT_TERMINAL_PROMPT=0`。

## 6. 生成物清单（禁止手改）

| 路径 | 由谁生成 |
|------|---------|
| `Octop-origin/src/octop/dashboard/**` | `cd Octop-origin/dashboard && npm run build` |
| `Octop-origin/kb-modify.patch` | 上面的 `git diff 87999e0c …` 命令 |
| `else/PKG-INFO` | sdist 元数据（README + 项目元数据的重复） |
| `Octop-origin/uv.lock` | `python -m uv sync` / `uv lock` |
| `.octop-data/agents/*/.octop/_builtin_skills/**` | 运行时从 harness `builtin/skills` 拷贝 |
| `.octop-data/**` 其余 | 应用运行时数据（数据库、用户、知识库、日志、浏览器配置） |

## 7. 搜索禁区（约 10 万文件）

| 目录 | 文件数 |
|------|--------|
| `Octop-origin/.venv/` | 38,410 |
| `Octop-origin/dashboard/node_modules/` | 61,369 |
| `.octop-data/` | 1,247 |
| `Octop-origin/src/octop/dashboard/`（构建产物） | 674 |

用 `git grep`、`rg`（尊重 `.gitignore`），或显式排除。**不要在仓库根做无排除的 `grep -r .`。**

## 8. 红线

1. **不要重排 `Octop-origin/` 内部结构**：它是 subtree 锚点，且 Makefile、vite、CI workflows、helm、fnos 打包全部以它自身为根写相对路径。
2. **不要提交或删除 `.octop-data/`**：含真实密钥与用户数据。
3. **不要手改生成物**（见 §6）。
4. **改 `src/octop_harness` 不会自动生效**：应用跑的是 pin 版本，见 §9。
5. **antd `prefixCls="octop"`**：任何 CSS 覆盖必须用 `:global(.octop-*)` + `!important`；`ant-*` 选择器永远不匹配。
6. 前端改动**不需要**重启后端（静态文件按请求从磁盘读）；PWA 缓存可能需要二次刷新。
7. 只改与任务相关的行，不要顺手清理无关代码。

## 9. 当前状态与待办

- 应用 pin `octop-harness @ v1.0.11-qingshan.3`（GitHub），装在 `Octop-origin/.venv`；仓库里的 `src/octop_harness` 带有**未提交、未发布**的账号级记忆 WIP。发布步骤见 `Octop-origin/docs/修改记录-1202.md` 末尾。
- **待办 P2**：把应用改为使用本地 `src/octop_harness`（editable），消除 venv 里的副本，让 harness 改动即时生效。
- **待办 P2**：`kb-modify.patch` 的归档方式（迁入 `else/` 或改为不提交）。
- 结构梳理计划与实测数据：`docs/plans/结构梳理计划-v3.md`。

## 10. 相关入口

`docs/INDEX.md`（文档地图）· `Octop-origin/AGENTS.md`（应用协作规范）· `else/README.md`（无法归类文件）
