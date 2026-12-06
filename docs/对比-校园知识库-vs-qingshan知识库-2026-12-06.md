# 校园知识库（school-kb）与 qingshan-1205 知识库对比分析

> 日期：2026-12-06
> 对比对象：
> - **校园知识库** = `D:\kb-octop-1130`（school-kb · 校级知识库/智慧校园数据底座，独立服务，端口 8100，版本 202.4.2，当前分支 `school-kb-1206`）
> - **qingshan-1205 知识库** = `D:\qingshan-1205\Octop-origin\src\octop\infra\knowledge\`（Coxwork/octop 应用内的知识库子系统，端口 8088）
>
> 结论先行：**两者是同源代码分化后的两个产品形态**。检索核心（锚点解析、CJK bigram 词面、RRF 融合、标题树、图谱、引用标记）几乎逐文件同构；分化后 school-kb 走"评测驱动"路线，修掉了 qingshan 仍存在的两个检索质量缺陷（无答案不拒答、H1 抢占条款），并补齐了评测框架、批量嵌入、重排双路由三项工程能力。qingshan 在产品广度（智能体、IM、桌面、连接器）和部分深度（本地 OCR/本地嵌入、精确计数工具）上反向领先。

---

## 1. 同源与分化（问题 1 的考证）

### 1.1 同源的直接证据

| 证据 | school-kb 侧 | qingshan 侧 |
|---|---|---|
| 引用线标记 | `kb/knowledge/retrieval/citations.py:10` `CITATIONS_MARKER_PREFIX = "<!--octop-kb-citations:"`，注释明言"wire format kept for stored chunks" | `infra/knowledge/citations.py` 同一标记；前端两侧都是 `parseKnowledgeCitations.ts` 同一正则 |
| 旧 schema 名 | `kb/db/file_store.py` `_LEGACY_TABLES = (("octop_knowledge","files",…),…)` 兼容旧 octop 库表名 | qingshan 即 octop 本尊 |
| 解析单元模型 | `parse.Page(no, anchor, text)`，锚点 `§2.1` / `¶N` / 物理页码 / `§表名 第N-M行` | `infra/knowledge/parse.py` 完全相同的 Page 模型与锚点体系 |
| 分块与融合 | `chunk.py` 800/120、块不跨锚点；`fuse.py` RRF k=60 + `dedupe_key=(doc_id, page\|anchor\|chunk_id)` 防碎窗口刷票 | 逐行同构 |
| 词面检索 | `lexicon.py` ASCII 词 + CJK 2-gram，coverage 0.30 地板，锚点命中 ×2 | 同一套算法；qingshan `lexicon.py:17` 注释还标明参数来自"kb-test 实测" |
| 其它同构件 | tree.py / page_index.py / graph.py / graph_extract.py / graph_store.py / ocr.py（含同一个 `_OCR_REFUSAL_RE` 拒答正则）/ factroute.py / rerank.py / retrieval_mode basic/advanced / MAX_BASES_PER_OWNER=20 / 每库默认 100 文档 | 全部一一对应 |

### 1.2 分化的 git 脉络（school-kb 仓库首提交起）

```
d829b38 feat: kb-octop-1130 独立知识库服务首个版本      ← 从 octop 系知识库抽出为独立服务
23b7309 release: school-kb-202 品牌更名与规范化整理
db6de3f refactor(school-kb-202): 清除 Octop 遗留
7f691d9 security: 修复部门作用域跨校越权读取            ← 多租户化后必须补的安全课
91661d6 feat(202.3): 检索评测框架 + 30 条校园评测集 + 首次基线（25/30）
ee07c88 fix(202.4): 修复评测发现的无答案拒答与 H1 抢占条款位置（→30/30）
b0d1544 feat(202.4.1): 接入公开集评测（T2Ranking-1w）+ 批量索引与远程重试
61c20df refactor(202.4.2): 按职责分包、清理死代码
```

qingshan-1205 这边（Octop-origin subtree，锚点 octop-qingshan-kb）保持的是 octop 应用主线，知识库作为子系统随应用演进（组授权、专家绑定、IM 网关、知识库设置迁模型页等）。

### 1.3 分化的动因与各自的取舍

| | school-kb（校级场景） | qingshan-1205（小团队办公政务） |
|---|---|---|
| 产品形态 | **纯知识库独立服务**：无对话 UI，通过 MCP 标准接口向外部智能体平台输出检索工具 | **完整智能体平台**：聊天、专家（agent 模板）、IM 网关、桌面壳，知识库是子系统 |
| 组织假设 | 多租户：多所学校 × 部门两级组织，身份由外部 OIDC 签发，本地无密码无注册 | 单租户小团队：本机账户体系（密码/OIDC/LDAP/MFA/邀请制），库按用户归属 |
| 部署假设 | 服务器部署，PG 可选、SQLite 默认，`.env` 配置五类模型角色 | 桌面（Electron sidecar）+ 服务器双形态，模型配置走 settings 表 + 模型页 UI |
| 演进重心 | 检索质量可测量化（评测集 + 基线门禁）、多租户权限安全 | 产品广度与智能体集成（工具注入、专家默认库、default_open、外部连接器） |

顺带说明：`D:\kb-test-1128`（kb-service，PageIndex+自研向量双引擎需求文档 v4）是这个家族的第三个兄弟——qingshan `lexicon.py` 注释里的"kb-test 实测"常数即出自它的实验。本文不展开。

---

## 2. 功能对比

### 2.1 各自特点总表

| 功能域 | school-kb | qingshan-1205 | 评注 |
|---|---|---|---|
| 建库配额 | 每用户 20 库、每库默认 100/上限 10000 文档、单文件 100MB | 相同（`service.py:36`、`max_documents`） | 同源 |
| 库范围语义 | `personal/school/department` 三级 + 个人库四档 `share_scope`（本部门/全校/老师/学生） | `owner/shared/all/department` + 任意组授权（`resource_group_grant`） | 模型不同，见 §4 |
| 上传格式 | txt/md/rst/yaml/jsonl/json/html/csv/tsv/pdf/doc/wps/docx/pptx/xls/xlsx/xlsm/png/jpg/webp | 白名单完全一致（`service.py:42-67`） | 同源 |
| 解析 | pypdf / python-docx（altChunk 展开）/ python-pptx（备注）/ openpyxl / xlrd / firecrawl-anydoc / HTML / CSV 行块 | 完全同构（`parse.py`），另 GB18030 兜底两侧一致 | 同源 |
| OCR | **纯远程视觉模型**（Qwen-VL/GPT-4o）+ 拒答检测 + pymupdf 运行时自装 | **双后端：本地 rapidocr+onnxruntime / 远程视觉模型**（`ocr.py` 419 行） | **qingshan 更强**：离线可用 |
| 嵌入 | 仅远程 OpenAI 兼容 `/embeddings`（`.env` 配置） | **onnx 本地 fastembed / remote 双后端**（`embed.py`+`gate.py`） | **qingshan 更强** |
| 网页抓取/URL 导入 | 无 | 无 | **两边都缺** |
| 批量导入 | **`index_documents_batch`：整批 chunk 合并成一次远程 embedding 请求（约 7 倍提速）+ 跳过 ready 断点续跑**（`ingest/jobs.py`） | 无批量入口，前端逐文件上传；嵌入 ≤20 条/请求逐片 | **school-kb 优** |
| 文档操作 | 文件夹树/重命名/移动（跨库复用 chunks）/在线编辑 md/txt/分块预览/重建索引 | 全部一致 + 文本在线创建 | 同源 |
| 检索 | 四路召回（向量/词面/标题树/图谱）→ RRF → 事实型置顶 → rerank → 引用 | 同构；差异见 §3 检索细节 | 核心同源，school-kb 后期修了 2 个缺陷 |
| 检索模式 | 库级 `basic/advanced` | 相同，且聊天时每库可选 | 同源 |
| 精确计数工具 | 无 | **`count_occurrences`**（树节点不重叠→精确，近似时标 `approximate`，`tools.py`） | **qingshan 独有** |
| 智能体对接 | 仅 MCP 单工具 `search_knowledge`（外部智能体平台用 API Key 调） | LangChain 工具注入 + hint 中间件（无库时隐藏工具）+ MCP 网关（ACP agent）+ 专家绑定库 + default_open 自动注入 | **qingshan 独有**（平台属性决定） |
| 外部知识源连接器 | 无 | RAGFlow / 腾讯 ima / 语雀（`connectors/catalog.json`） | **qingshan 独有** |
| 图谱可视化 | `KnowledgeGraphModal.tsx`（710 行）力导布局 + 实体详情 | 同名组件同构 + beta 测试 | 同源 |
| 管理端 UI | 单页知识库管理（3459 行）+ 能力抽屉（923 行） | 知识库页（3522 行）+ 模型页 knowledge tab（1060 行）+ 聊天选库弹层 | qingshan 面更宽 |
| i18n | 前端 448 键 + 后端 `tr()` 迷你实现 | 后端 i18n 双语包（引用/前言/prompt 成对）+ 前端 locales | qingshan 更系统 |

### 2.2 功能层结论

- **检索主链路两边是同一套代码**，school-kb 没有功能上的"新引擎"，它的新增都在**质量保证手段**（评测、阈值、批量）。
- qingshan 的功能缺口主要是**批量/自动化入口**（批量嵌入、无 URL/zip 导入）——后者两边都缺，如果要补建议两边参考同一设计。
- qingshan 在离线能力（本地 OCR/本地嵌入）上显著优于 school-kb，这是 school-kb 面向"有网服务器"的取舍，不是技术落后；**不要反向照搬 school-kb 的纯远程配置**。

---

## 3. 技术对比

### 3.1 架构与存储

| 维度 | school-kb | qingshan-1205 | 评注 |
|---|---|---|---|
| 分层契约 | AGENTS.md 明文单向依赖：`routers → auth → db/repos → db`；`knowledge/service → retrieval/ingest/storage/graph`；路由只调 Service；前端 `index.tsx` 只放状态与 JSX | knowledge/ 内四层：纯算法（chunk/lexicon/fuse/tree/citations/factroute）→ 存储驱动（index/pg_index/page_index/graph_store/blobs/plane）→ 领域服务（service/jobs/retrieve/graph/ocr/embed/rerank/gate/params）→ 对接口（tools/hint/mcp_gateway/default_open） | 两边分层都干净；school-kb 的约束写进了协作契约，qingshan 靠惯例 |
| 双数据库 | SQLite 默认 + `KB_DATABASE_URL` 切 PG；**`pool.py` 用 `?`→`%s` 连接代理让 repo 只写一套 SQL**；`BEGIN IMMEDIATE`（注释论证避免 SQLITE_BUSY_SNAPSHOT）；Windows `synchronous=NORMAL`；posix 0600 | 同为双栈；`plane.py` 统一切换，`page_index._sql` 连占位符都适配；repo 层规避 LIKE 大小写差异（删目录用 `substr`） | 同级；school-kb 的 pool 代理抽象略整洁，Windows pragma 细节值得抄 |
| 向量索引 | SQLite：每库 `index.sqlite` float32 blob 暴力余弦；PG：pgvector cosine | 完全同构（`index.py:181` 全表取出行内余弦；`pg_index.py` pgvector） | 同源同短板：**两边 SQLite 路径都是全表扫描** |
| 原文存储 | 本地目录 + PG BYTEA 双写，PG 为 source of truth，读时 `ensure_local` | 同构（`blobs.py`，经 harness PostgresBackend） | 同源 |
| 迁移 | 编号迁移 001-005，每编号 SQLite/PG 两份，只增不改 | 编号双轨 001-028，sidecar 内另有轻量自迁移 | qingshan 更长更成熟 |
| 后台任务 | 进程内 `Semaphore(1)` + `run_in_executor`；状态机落库；**启动时 `resume_pending_index_jobs` 接线，但 `resume_pending_graph_jobs` 定义了没接线（缺口）** | 同构，且 **`server.py:697` 把索引与图谱两个 resume 都接线了** | **qingshan 更完整**；school-kb 图谱续跑有未接线的 bug |
| 部署 | `uv run school-kb`；无 Docker/CI（pgvector init 脚本被引用但不在仓库） | Electron sidecar + docker/helm/k8s/fnos + CI workflows | qingshan 完胜（产品形态需要） |
| 死代码 | **`kb/api/routers/knowledge_bases.py`（1376 行单体）被同名包遮蔽成死文件**；`python-pptx` 懒导入但未进 pyproject 依赖 | 未见同类问题 | school-kb 需自清 |

### 3.2 检索链路细节（school-kb 分叉后的实质改进，重点）

四路召回→RRF→事实置顶→rerank→引用的骨架两边同构。**school-kb 在分叉后改了四处，qingshan 都没有**（已逐条在 qingshan 源码复核确认缺失）：

1. **双层相似度阈值（拒答能力）** — school-kb `config.py:88-93` + `retrieve.py:166-174`：
   - 库级 `KB_RETRIEVAL_MIN_SIMILARITY=0.58`：该库最高分不足即判定"库不覆盖"，**返回空而非硬凑引用**；
   - 命中级 `KB_RETRIEVAL_MIN_HIT_SIMILARITY=0.45`：低于地板的单条命中被丢弃，防止多主题问题里第二主题被弱命中稀释；
   - 库级判据同时接受词面/树命中，避免只看向量分。
   - 来源：202.3 基线评测发现"无答案仍返回引用"（拒答 0/3），202.4 修复后 30/30。
   - **qingshan 现状**：`retrieve.py` 无任何相似度阈值（grep 无命中），任意问题都会返回Top-K + 引用，宁滥勿缺。
2. **首个 H1 不生成检索单元** — school-kb `parse.py _markdown_pages`（L132-169）+ 回归测试 `test_parse_anchors.py`：文档标题会"抢占"第一个条款的位置（`§1` 锚点落到文档标题上），导致引用错位。qingshan `parse.py` 的 markdown 分支无此处理（grep 确认），存在同样的引用错位风险。
3. **Rerank 双路由自适应** — school-kb `rerank.py`：先试 OpenAI 形状 `/rerank`，404 视为"路由答复"自动切百炼/DeepScope 原生路由 `/api/v1/services/rerank/text-rerank/text-rerank`，按 base_url 缓存生效形状（每网关只探测一次），传输错误退避重试 3×1.5s。**qingshan `rerank.py` 只有 OpenAI 单形状**（注释列了 SiliconFlow/vLLM/TEI），失败直接回退向量序——qingshan 的用户同样在用国内网关（qwen 系 preset）， rerank 一旦配在百炼系网关上就会静默失效，这是一个隐性功能缺失。
4. **批量嵌入 + 断点续跑** — school-kb `ingest/jobs.py index_documents_batch`：整批文档的 chunk 合并成一次远程 embedding 请求（官方 benchmark 约 7 倍提速），跳过已 ready 文档天然断点续跑。**qingshan `embed.py` 固定 ≤20 条/请求逐片调用**，整库重建时慢且对远程接口压力大。

另外一处 school-kb 的设计优点（两边都有实现但 school-kb 说明更自觉）：
- **"评的就是用户看到的"引用链**：评测 `metrics.py: parse_citations` 与前端 `parseKnowledgeCitations.ts` 读同一个 `<!--octop-kb-citations:-->` 标记，评测分数与用户所见引用同源——这让评测结果可以直接约束产品行为。

### 3.3 评测体系（school-kb 独有，qingshan 完全缺失）

- 指标纯函数 `kb/knowledge/evaluation/metrics.py`：recall@k、MRR、anchor_hit（多文档要求全命中）、拒答判定（`answers=false` 的用例 pass=无引用）。
- 业务层 30 条校园评测集（`eval/campus_eval.jsonl`：锚点 18/多跳 4/计数 3/表格 2/拒答 3）+ 语料 4 份，`scripts/eval_retrieval.py --min-pass N` 非零退出码作为**发版门禁**。
- 公开集层：T2Ranking-1w 分层抽样 100 条 + 3000 干扰段，recall@8 0.89 / MRR@8 0.97（`docs/evaluation/T2RANKING_REPORT.md`）。
- 基线纪律：`docs/evaluation/BASELINE.md` 记录 25/30→30/30 与**"换嵌入模型必须重新标定阈值"**的警告。
- qingshan 现状：检索质量常数全部来自代码注释里的"kb-test 实测"（`lexicon.py:17`、`page_index.py:24`），**没有可复跑的评测集**，改动检索参数无回归网。

---

## 4. 权限对比

### 4.1 模型对照

| 维度 | school-kb | qingshan-1205 |
|---|---|---|
| 身份来源 | 外部 OIDC（RS256 本地验 JWT + userinfo 回填），本地只存镜像行；dev-login 在配置 OIDC 后自动禁用 | 本机账户：密码/OAuth/OIDC/LDAP/MFA(TOTP/WebAuthn)/邀请制；JWT + 改密/改 MFA 吊销旧 token |
| 组织模型 | `users` 镜像行带 `role/school_id/school_name/departments_json`（一人多部门）；**不做组织表**，组织即身份属性 | 无组织层级；用户 + 用户组（`user_group`/`user_group_member`） |
| 角色体系 | 四角色矩阵：system_admin / school_admin（本校部门库只读）/ dept_admin / dept_user（**纯只读消费者，不可建库**） | `is_admin` 直通 + 权限键（`knowledge_bases` 与 `knowledge_settings` 两个独立键） |
| 库可见性 | 唯一出口 `KnowledgeRepo.list_visible(user_id)`：单条纯 SQL（刻意不用方言 JSON 函数）四大子句——自有 / 同校校级库 / 同校同部门库（school_id 双重守卫防跨校同号部门）/ 个人库按四档 share_scope + 成员表 | `list_visible` = `(owner=? OR shared=1) AND 组授权 SQL`；组授权可收窄或维持受众；`visibility: all/groups/owner/department` |
| 个人库共享 | 四档：department / school / role_manager("老师") / role_staff("学生") | shared 布尔 + 组授权（表达力更强但无"按角色档位"快捷语义） |
| 服务间身份 | MCP API Key：sha256 落库、明文仅签发一次、`bound_type(system/school/department)` 绑定组织范围、`resolve_key_scope` 单出口、`last_used_at` 审计 | MCP 会话 token 携带 `knowledge_scope`（user_id/is_admin/kb_ids/locale），面向内部 ACP agent |
| 检索过滤 | **先过滤后检索**：`selected_ids ∩ visible_bases` 之外的库不打开索引直接跳过（两边机制相同，qingshan `retrieve.py:102-109` 同构） | 同左 |
| default_open | **已移除**（5c8e86a，产品决策：校级场景不需要） | 保留：owner 的 default_open 库每轮自动注入；共享库只对创建者生效 |
| 专家绑定 | 无专家概念 | 专家 profile 绑 `knowledge_base_ids`，绑定时按操作者可见集校验；与账号级记忆不同，**库不随账号自动共享** |

### 4.2 评注

- **两边是两套各自自洽的模型**：school-kb 的"组织即身份属性 + 四角色 + 库挂组织"适合多租户校级；qingshan 的"用户+组+权限键"适合单租户小团队且表达力上限更高（任意组）。**不建议把组织模型搬进 qingshan**，除非产品要扩展为多机构。
- school-kb 值得借鉴的是**工程纪律**而非模型本身：
  1. **权限判定单出口**——可见性只有 `list_visible` 与 `resolve_key_scope` 两个口子，写进 AGENTS.md 契约；qingshan 的可见性逻辑分散在 `repos/knowledge.py`、`users/groups.py`、`api/deps.py` 三处。
  2. **越权回归网**——`test_role_matrix.py` 24 例 + `test_cross_school_dept.py` 5 例，专门钉住"部门 id 跨校可重复"这类多租户经典越权（有对应的 security 提交）。qingshan 组授权的等价矩阵测试（组禁用后授权是否即时失效、共享+组收窄的组合态）覆盖较散。
  3. **个人库四档 share_scope** 提供了"共享给部门/共享给某类角色"的快捷语义——办公政务场景同样会有"共享给部门同事 / 共享给领导层"的诉求，qingshan 目前要靠先建组再授权，操作重。
- **密钥保护两边同级不同路**：school-kb 走"密钥零落库"（DB 只存环境变量名，读取时解析，有专测开库验证）；qingshan 走 Fernet sealed repo。无需互相搬。

---

## 5. 测试对比

### 5.1 规模与结构

| | school-kb | qingshan-1205 |
|---|---|---|
| 后端用例 | **81 个 / 12 文件**，全部离线秒级 | 单元 **约 239 个 / 26 文件**（knowledge 单独目录，与源码一一对应）+ API 集成 40 例 + repo/gateway/users 外围 + PG 集成（需环境变量） |
| 覆盖重心 | 权限矩阵（24 例）> 评测指标（15 例）> E2E 流程（6 例）> 阈值/解析/重排传输/跨校越权/模型配置/批量嵌入/前端伺服 | 解析 26 / ACL 35 / 图谱 23 / OCR 18 / rerank 14 / jobs 11 / 词面 9 / 工具与中间件 13 …… 按模块铺满 |
| fixture 风格 | 每测独立 tmp 数据目录 + 全新 app；**确定性假嵌入（sha256 32 维）同时 patch `embed/retrieve/jobs` 三处导入绑定**；阈值置 0；**pytest 下自动忽略本地 `.env`**（永不碰真实密钥） | 真 SQLite + 跑迁移 + `monkeypatch.setenv OCTOP_HOME`（伪集成）；monkeypatch 替换 `embed_knowledge_texts`；httpx mock；langgraph configurable 用 `var_child_runnable_config` |
| 无网络手段 | 假嵌入 / stub index / `httpx.MockTransport` + patch `time.sleep` | 同类手段 |
| live 标记 | 无 live 用例（评测脚本走真模型但不算测试） | `live` 标记存在但**知识库无 live 端到端用例**（`tests/live/` 无 KB）；PG 测试默认不跑 |
| 前端测试 | 无 vitest；tsc + eslint + 人工清单 | **约 59 用例 / 13 文件**覆盖知识库前端（引用解析/深链/文件夹/图谱布局/预览） |
| CI | **无任何 CI 配置**（人工清单代替；检索改动要求跑评测 ≥30/30 并说明原因） | 有 CI（docker/helm/fnos/desktop），但 `ci.yml` 只跑后端 make 三目标，**前端 vitest/tsc 无独立 CI 步骤** |

### 5.2 评注

- **单元测试 qingshan 明显更厚**（239 vs 81，且前端有测试）。school-kb 的优势不在量，在**两层结构**：
  1. 单测管"管线通不通"（假嵌入下分数无意义，只验 plumbing）；
  2. 评测管"检索质量好不好"（真模型、真分数、发版门禁）——qingshan 完全缺第 2 层。
- 两边共同的盲区：**都没有"上传→索引→真实检索→LLM 回答"的 live 端到端用例**；都没有前端 CI 强制（school-kb 无 CI，qingshan CI 不跑前端）。
- school-kb 的 conftest 三件套（假嵌入确定性向量 / 阈值置零 / pytest 屏蔽 .env）是干净的小基建，qingshan 可低成本对齐（尤其"pytest 下忽略 `.env`"能防测试误读真实模型配置）。

---

## 6. qingshan-1205 修改建议

> 排序原则：先搬"已被评测验证过的修复"（低成本高确定性），再搬"质量保障基建"（一次性投入长期收益），权限层只搬工程纪律不搬模型。每条给出 school-kb 证据文件与 qingshan 落点。

### P0 — 直接照搬（改动小、收益确定）

| # | 建议 | school-kb 证据 | qingshan 落点 | 说明 |
|---|---|---|---|---|
| 1 | **双层相似度拒答阈值**：库级 0.58（最高分不足→返回空，宁拒答不硬凑）+ 命中级 0.45（地板丢弱命中）；库级判据同时接受词面/树命中 | `config.py:88-93`、`retrieve.py:166-174`、`test_retrieval_threshold.py` | `infra/knowledge/retrieve.py`、`params.py`（settings 键暴露） | qingshan 目前无答案也会输出引用，办公政务场景"编造制度条款"风险更高。**阈值必须随嵌入模型重新标定**（school-kb BASELINE.md 明文警告）——所以建议与 #5 评测集一起落地 |
| 2 | **首个 H1 不生成检索单元**（防文档标题抢占 `§1` 锚点导致引用错位） | `parse.py _markdown_pages`、`test_parse_anchors.py` | `infra/knowledge/parse.py` markdown 分支 + 单测 | 纯解析期修复，零风险 |
| 3 | **Rerank 双路由自适应**：OpenAI 形状 404 → 自动切百炼原生路由，按 base_url 缓存形状，传输退避重试 3×1.5s | `rerank.py`、`test_rerank_transport.py` | `infra/knowledge/rerank.py` | qingshan 用户就在用国内网关（qwen 系 preset），当前 rerank 配百炼系网关会静默失效回退向量序 |
| 4 | **批量嵌入**：整批文档 chunk 合并一次远程请求（约 7 倍提速）+ 跳过 ready 断点续跑 | `ingest/jobs.py index_documents_batch`、`test_batch_index.py` | `infra/knowledge/jobs.py`、`embed.py`（当前 ≤20 条/请求逐片） | 整库重建/换嵌入模型场景收益最大 |

### P1 — 价值高、需要一点设计

| # | 建议 | school-kb 证据 | qingshan 落点 | 说明 |
|---|---|---|---|---|
| 5 | **检索评测框架**：指标纯函数（recall@k/MRR/anchor_hit/拒答判定）+ JSONL 用例集 + `eval_retrieval.py --min-pass` 发版门禁 + 公开集抽样 | `kb/knowledge/evaluation/`、`scripts/eval_retrieval.py`、`eval/`、`docs/evaluation/` | 新建 `infra/knowledge/evaluation/` + `Octop-origin/tests/unit/knowledge/test_eval_*.py` + 脚本 | **这是 #1/#2/#3 的前提**——它们都是评测跑出来的。用例集应构造**办公政务场景**条目（制度条款/文号/页码/计数/应拒答），语料可从 `.octop-data` 真实库脱敏抽样。单测层用假嵌入只验管线，真分数靠脚本+真模型 |
| 6 | **权限矩阵回归网**：把可见性判定收敛为"单出口"认知，并补集中式权限矩阵测试（组禁用/授权收窄/共享×组组合/部门可见性解析） | `test_role_matrix.py`（24 例）、`test_cross_school_dept.py`、AGENTS.md §4"两个出口"契约 | `Octop-origin/tests/unit/knowledge/` 新增 `test_visibility_matrix.py`；文档可在根 docs 记一句"可见性唯一出口 list_visible" | 不改模型，只补测试网与纪律 |
| 7 | **个人库四档 share_scope 快捷语义**（部门/角色档位一键共享） | `migration 003_personal_share`、`repos/knowledge.py:311-322` | `knowledge_bases` 表 + `list_visible` + 前端可见范围表单 | 表达力上 qingshan 的组授权更强，但"共享给部门同事/领导层"的高频操作目前要先建组。**按产品路线决定**：若近期有多角色诉求再做 |
| 8 | **MCP 工具描述动态注入可见库目录**（名称截 80/描述截 160），并考虑给 MCP 凭证加组织/范围绑定 + `last_used_at` 审计 | `kb/knowledge/mcp/tools.py format_search_knowledge_description`、`apikeys.py`、`ApiKeyRepo` | `infra/knowledge/mcp_gateway.py`、`api/routers/internal_mcp.py` | 让外部 agent 不用猜库名，检索命中率高一截 |

### P2 — 基建对齐（顺手做）

| # | 建议 | school-kb 证据 | 说明 |
|---|---|---|---|
| 9 | conftest 三件套：pytest 下忽略 `.env`、确定性假嵌入一次 patch 三处、阈值置零专测 | `tests/conftest.py`、`model_config.resolve_env_file` | 防测试误读真实模型配置；qingshan 已有 monkeypatch 风格，对齐成本低 |
| 10 | SQLite 池细节：`BEGIN IMMEDIATE`、Windows `synchronous=NORMAL`、posix 0600 | `kb/db/pool.py` 注释有完整论证 | qingshan `SqlitePool` 可对照补齐 |
| 11 | 前端测试进 CI | —（school-kb 也没有） | 两边共同盲区，qingshan 有 CI 框架，加一步 `npx tsc -b && npm run test` 即可 |

### 不建议照搬（反向清单）

- **纯远程 OCR / 移除本地 ONNX 嵌入 / 移除 default_open**：是 school-kb 的服务器产品取舍，qingshan 的离线能力（本地 rapidocr、本地 fastembed）反而是优势。
- **school/department 组织模型与 OIDC-only 身份**：与办公政务单租户场景不匹配；qingshan 的组授权表达力更高。
- **`.env` 五角色模型配置**：qingshan 已有 settings 表 + 模型页 UI，更适合桌面产品，不要退回环境变量。
- school-kb 自身待修的缺陷也不要跟着抄：`resume_pending_graph_jobs` 未接线启动（qingshan 已接线）、被包遮蔽的 1376 行死模块、`python-pptx` 未进依赖。

---

## 7. 一句话总结

**检索引擎是同一台机器；school-kb 给它装了仪表盘（评测）并据此调了三个参数（拒答阈值、H1 锚点、重排路由），qingshan 给它装了整辆车（智能体/IM/桌面）。当前最划算的动作是把 school-kb 那三处被评测验证过的修复和评测框架搬回 qingshan，权限与产品形态各走各的路。**

---

*证据均来自两侧仓库实读（文件:行号可直接核对）；qingshan 侧四项缺失已用 grep 在 `Octop-origin/src/octop/infra/knowledge/` 复核确认。*
