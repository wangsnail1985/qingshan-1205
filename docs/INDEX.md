# 文档索引

原则：**一个主题只有一份权威文档**，其余是历史、方案或运维说明。找不到方向时先看本文，再看根 `AGENTS.md`。

## 1. 跨包文档（`docs/`）

| 文档 | 内容 | 什么时候读 |
|------|------|-----------|
| `docs/INDEX.md` | 本文 | 找文档时 |
| `docs/用户使用手册.md` | **面向全体用户的操作手册**：账号与权限、知识库/技能/专家、记忆、聊天对话 | 培训新用户、回答「这个功能怎么用 / 谁能改」 |
| `docs/记忆模块说明.md` | 记忆模块的**现状**说明（跨 harness 与应用两侧） | 改记忆相关代码前 |
| `docs/专家记忆说明.md` | 专家工作区文件、账号级记忆的关系与实测结论（问答式） | 搞不清工作区文件是否生效、专家之间记忆是否共享时 |
| `docs/性能评估报告.md` | 容量评估（30 人 / 32 核 64G / SQLite 口径，2026-12-06） | 想了解 30 人场景的瓶颈排序与优化路线图 |
| `docs/性能评估报告-100并发-2026-12-08.md` | 容量评估（100 人 / 112 核 256G / PostgreSQL 口径，2026-12-08） | **服务器选型与上线前评估**；含 chat worker=4 硬阻塞、网关配额、PG `max_connections` 风险 |
| `docs/七问体检报告.md` | 平台体检（2026-12-11）：并发堵点/横向扩展/安全/专家 API 化/记忆共享/计费/鉴权打通 | 决定「改什么、怎么改」；在两份性能报告之外补齐安全、对外能力与计费鉴权 |
| `docs/上游同步评估-1225.md` | **上游同步评估（2026-12-25）**：`TencentCloud/Octop` v1.0.3b7 → v1.0.3 差距实测（347 提交 / 1724 文件）、9 个新功能方向、306 个冲突热点、harness 回合要求与改进清单、迁移编号撞车、P0/P1/P2 落地顺序 | 决定「要不要跟上上游、跟哪些、怎么跟」；移植前的必读 |
| `docs/上游同步方案-1225.md` | **上游同步更新方案（2026-12-25）**：harness 发布三步、应用侧上游回合 P0/P1/P2 分批方案、**权限体系保留口径（上游用户组模型不引入、只取安全修复）**、每批验收口径与回滚方案 | 执行上游同步时按此推进；权限相关取舍的裁决依据 |
| `docs/arm-1227-r2镜像发布报告-20261227.md` | **arm-1227（r2）arm64 镜像发布报告（2026-12-27）**：政务外网服务器扫描件 PDF 解析失败的最小补丁版（`v1216.20261227-arm64-r2`）——5 个提交、构建/验证记录、政务服务器现状与升级步骤 | 给政务外网 arm64 服务器升级、或排查知识库 OCR 问题时 |
| `docs/plans/结构梳理计划-v3.md` | 仓库结构梳理计划（实测数据 + 分阶段步骤 + 红线） | 想知道目录为什么长这样 |
| `docs/upstream/octop-harness/README.md` | 上游 octop-harness 原始 README 归档 | 需要上游用法细节时 |

## 2. 应用文档（`Octop-origin/docs/`）

**我们的定制文档（中文）**

| 文档 | 内容 |
|------|------|
| `需求文档-1202.md` | 定制需求背景 |
| `代码结构说明-1202.md` | 定制分支代码结构、落点索引、待完善事项 —— **结构问题的权威文档** |
| `使用说明-1202.md` | 部署与运维使用说明 |
| `修改记录-1202.md` | 定制变更流水 —— **变更历史的权威文档**，按 §x.y 追加 |
| `评估.md` | 评估记录 |
| `账号级记忆改造方案.md` | 账号级记忆的**设计方案**（历史方案；现状见 `docs/记忆模块说明.md`） |

**上游英文文档**：`acp.md`、`agent-*.md`、`api.md`、`architecture.md`、`bridge.md`、`cli.md`、`cluster_CN.md`、`configuration.md`、`connectors*.md`、`expert-*.md`、`ldap.md`、`magpie.md`、`memory-slim.md`、`octop-ui-payload-offload.md`、`personas.md`、`plugin-*.md`、`private-market.md`、`projects.md`、`skill-market.md`、`telegram.md`、`user-guide.md`，以及 `adr/001~003`。

另有非 Markdown 资产：`assets/`（文档配图）、`pr-assets/`、`pr-evidence/`（PR 截图）、`user-guide.html`（2.6MB 导出网页）、`octop-introduction.html`。

## 3. 包级文档

| 文档 | 归属 |
|------|------|
| `README.md`（根） | 合并项目总览 |
| `AGENTS.md`（根） | AI 导航总图 |
| `CHANGELOG.md`（根） | harness 包变更日志 |
| `Octop-origin/AGENTS.md` | 应用侧协作规范（上游文档，英文） |
| `Octop-origin/README.md`、`README_CN.md` | 应用上游 README |
| `Octop-origin/CHANGELOG.md` | 应用变更日志 |
| `Octop-origin/CONTRIBUTING.md`、`SECURITY.md` | 上游贡献与安全说明 |
| `else/README.md` | 无法归类文件的登记与规则 |

## 4. 「记忆」主题有五份文档，分工如下

| 文档 | 角色 |
|------|------|
| `docs/记忆模块说明.md` | **现状**：代码实际怎么工作 —— 改代码前读这份 |
| `docs/专家记忆说明.md` | **问答**：工作区文件与账号级记忆的关系、实测结论与操作建议 |
| `Octop-origin/docs/账号级记忆改造方案.md` | **方案**：当初怎么设计、为什么 —— 追溯决策时读 |
| `Octop-origin/docs/memory-slim.md` | **运维**：怎么在线整理 `memory.sqlite` |
| `Octop-origin/docs/修改记录-1202.md` §10–12 | **变更流水**：每次改了什么、验证结果、遗留问题 |

## 5. 同名文件陷阱

仓库里有多处同名文件/目录，含义完全不同，对照表见根 `AGENTS.md` §3。
