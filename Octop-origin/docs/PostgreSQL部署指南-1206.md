# PostgreSQL 部署指南（单机 30 人规模）

> 日期：2026-12-06 · 适用：qingshan-1205（Coxwork/octop 应用）
> 背景：合并仓库根 `docs/性能评估报告.md` 指出控制面 SQLite 单连接全局锁、内容面纯 Python
> 全表向量检索是 30 人并发的两个串行堵点。本指南说明如何把控制面与知识库内容面切到
> PostgreSQL（+ pgvector），以及切换后的运维要点。
> 前提：**新服务器直接 PG 起步**，不涉及历史数据搬迁（本文不覆盖 SQLite→PG 迁移）。

---

## 1. 为什么切（收益）

| 堵点 | SQLite 现状 | PostgreSQL 之后 |
|---|---|---|
| 控制面 | 单连接 + 全局 RLock，任何慢查询让全场排队；写事务 `BEGIN IMMEDIATE` 忙碌时可能 busy | `psycopg_pool` 连接池（默认 1~8，可配），行级锁，慢查询不再阻塞他人 |
| 向量检索 | 纯 Python 全表余弦，受 GIL 串行，内存峰值 ∝ 库大小 | 余弦在 PG 服务端 C 实现、可并行；词面检索走 `ILIKE`；不再占 Python 线程 |
| 标题树 / 图谱 / 原文件 | 每库 sidecar 文件（`index.sqlite` / `graph.sqlite` / 本地 docs） | 统一进 PG 表（`knowledge_page_nodes` / `knowledge_graph_*` / `knowledge_files`），备份与权限一致 |
| 备份 | 拷文件 | `pg_dump`（`infra/backup/pg_dump.py` 已有实现） |

## 2. 部署（单机 30 人）

```bash
cd Octop-origin
OCTOP_DEFAULT_PASSWORD='<8+ 字符，含字母和数字>' \
OCTOP_PG_PASSWORD='<强密码>' \
  docker compose -f deploy/docker/docker-compose.server.yml up -d
```

`deploy/docker/docker-compose.server.yml` 是本次新增的单机组合：应用 + `pgvector/pgvector:pg16`，
应用 `depends_on: postgres: service_healthy`，控制面 schema 由应用首次启动时的迁移自动创建
（28 个 `NNN_*.pg.sql`），`CREATE EXTENSION vector` 由 `postgres/init-vector.sql` 在首个数据卷初始化时执行。

可选 `deploy/docker/.env`（仅 Compose 插值用）：

| 变量 | 默认 | 说明 |
|---|---|---|
| `OCTOP_PORT` | 8088 | 对外端口 |
| `OCTOP_DEFAULT_PASSWORD` | 空 | 管理员初始密码（必填，否则走 setup 向导） |
| `OCTOP_PG_USER` / `OCTOP_PG_PASSWORD` / `OCTOP_PG_DB` | octop | PG 凭据 |
| `OCTOP_DATABASE_POOL_MIN` / `OCTOP_DATABASE_POOL_MAX` | 1 / 16 | **本次新增**：控制面连接池（见 §4） |
| `OCTOP_DATA` | `~/.octop` | 应用数据卷（非数据库状态：工作区、记忆、日志） |

首次启动后访问 `http://<服务器>:8088`，用 `OCTOP_ADMIN_USERNAME`（默认 admin）+ 初始密码登录。

## 3. 验证清单

1. `docker compose -f deploy/docker/docker-compose.server.yml ps` 两个服务均 healthy；
2. `GET /api/health` 返回 200；
3. 建一个知识库 → 上传一个 md → 文档状态到 `ready` → 检索能命中并带引用（验证向量/标题树/原文件都落在 PG）；
4. `docker exec octop-postgres psql -U octop -d octop -c "\dt knowledge_*"` 能看到
   `knowledge_chunks` / `knowledge_page_nodes` / `knowledge_graph_*` / `knowledge_files`；
5. 迁移版本：`SELECT version FROM _schema_version` 应为最新（当前 28）。

## 4. 连接池（本次新增的可配置项）

`PostgresPool` 之前固定 `min_size=1, max_size=8`（`infra/db/pool.py`）。30 人的短小控制面查询
用默认值足够；但**长事务（大导出、报表）会占满连接形成新的排队点**。现在可通过以下任一方式调整
（上限 64，且要求 `1 <= min <= max`）：

```bash
# 环境变量
OCTOP_DATABASE_POOL_MIN=2 OCTOP_DATABASE_POOL_MAX=24
# 或 config.json
{"database": {"driver": "postgresql", "host": "...", "database": "octop", "user": "octop",
              "pool_min_size": 2, "pool_max_size": 24}}
```

经验值：每 10 个并发用户约 4~8 个连接起步；出现 `pool timeout` 再加。**不要**把池开得过大——
每个连接是一个 PG 后端进程。

## 5. 备份与运维

- 数据库：`pg_dump`（`infra/backup/pg_dump.py` 已实现），建议每日定时 + 保留 7 份；
  恢复用 `psql` 导入到同名库后重启应用（迁移会自动补齐）。
- 非数据库状态：仍需备份 `OCTOP_DATA` 数据卷（工作区文件、账号级记忆存储、日志）。
- PG 容器是新的故障域：数据卷 `octop_pgdata` 必须挂载；升级镜像前先 dump。
- 升级应用镜像时无需手动迁移——迁移器只增不改，双轨 SQL（SQLite/PG）成对维护。

## 6. 已知限制与取舍

- **内容面未复用连接池**：控制面走 `psycopg_pool`（可配，见 §4），但知识库内容面
  （`pg_index.py` / `page_index.py` / `graph_store.py` / `file_store.py`）每次操作都
  `psycopg.connect(...)` 新建连接。一轮检索会开 4~6 个短连接（向量、词面、标题树、图谱、
  原文件）。30 人规模（每秒数个连接）对 PG 无压力，但**连接建立开销仍在**，且连接数不受
  `OCTOP_DATABASE_POOL_MAX` 约束。后续优化方向：内容面复用控制面连接池（一处改动，
  需 PG 集成测试护航）。
- **没有 ANN 索引（刻意不做）**：向量表 `public.knowledge_chunks` 是**所有知识库共用一张表**，
  查询带 `WHERE kb_id = ?` 过滤。若只在 `embedding` 上建 HNSW，PG 会把 `kb_id` 当后置过滤，
  在多库场景下**可能返回不足 k 条**（pgvector 需 `hnsw.iterative_scan` 才能缓解）。因此当前
  保持服务端全扫：万~十万级 chunk 的 C 实现余弦足够快；真到更大规模，正确做法是
  **按库分表或部分索引**，属后续工作，不是"补一行 SQL"。
- **PG 集成测试此前是 CI 盲区**：本次已在 `.github/workflows/ci.yml` 增加 `postgresql` job
  （pgvector service + `pytest -m postgresql`）。本机没有 Docker/PG，**该 job 尚未在本地实跑**，
  首次在 CI 上运行时如有个别用例失败需按实际环境校准。
- 单进程约束不变：应用仍是 `workers=1`，PG 消除了串行点但不改变该约束；不要用多 worker。
- 桌面（Electron）形态继续走 SQLite，本指南只适用于服务器部署。

## 7. 回退

把 `OCTOP_DATABASE_DRIVER` 去掉（或改回 `sqlite`）并重启即可回到 SQLite——但**数据不会自动搬回**，
回退只适用于"新实例尚未产生重要数据"或"从备份恢复"的场景。
