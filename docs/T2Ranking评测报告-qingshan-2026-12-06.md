# qingshan 知识库 T2Ranking 公开集评测报告

> 日期：2026-12-06 · 执行：ZCode（school-kb 对比改造后的验收评测）
> 评测对象：qingshan-1205 知识库检索链路（改造后工作树，未提交）
> 数据集：T2Ranking-1w 分层抽样 100 条查询 + 3,461 段中文搜索片段语料（133 正例 + 3,000 干扰段，与 school-kb 用的完全同一份）
> 原始数据：`docs/t2ranking-eval-qingshan-2026-12-06.json`（开阈值，含逐用例明细）、`docs/t2ranking-eval-qingshan-no-threshold.json`（关阈值）

## 1. 评测设置

| 项 | 值 |
|---|---|
| 实例 | `OCTOP_HOME=D:\qingshan-1205\.octop-data`（与 8088 运行实例同一份数据） |
| 评测知识库 | `t2ranking-eval`（id `4P4K1S`，独立于业务库，仅管理员可见） |
| 语料 | 3,461 篇 passage（`Octop-origin/eval/t2ranking_corpus/`，gitignored） |
| 嵌入 | 远程 `qwen3.7-text-embedding-flash` @ maas.qianwenaiapi.com（实例现有配置） |
| 重排 | `qwen3.7-text-rerank` @ 同网关，usable=true（本次真实生效） |
| 模式 / k | basic / 8（零查询期 LLM） |
| 索引方式 | `index_documents_batch` 批量嵌入（本次新移植的能力），3,461 篇 0 失败；429 限流由新增的重试退避自动消化 |

## 2. 结果

| 配置 | pass | recall@8 | MRR@8 | 空引用（拒答）条数 |
|---|---|---|---|---|
| **qingshan + 拒答阈值（0.58/0.45）** | **97/100（97.0%）** | **0.893** | **0.970** | 1 |
| qingshan 关闭阈值（0/0 对照组） | 99/100（99.0%） | 0.934 | 0.985 | 0 |
| school-kb 基线（同数据集、同阈值） | 97/100（97.0%） | 0.89 | 0.97 | 1 |

**qingshan 与 school-kb 在同一公开集上得分完全持平，且 3 条失败用例逐条相同**（详见 §3）。

分组明细（开阈值）：

| 分组 | pass | recall | MRR |
|---|---|---|---|
| few-long | 14/16 | 0.812 | 0.875 |
| few-short | 15/16 | 0.875 | 0.938 |
| many-long | 16/16 | 0.922 | 1.000 |
| many-short | 18/18 | 0.930 | 1.000 |
| mid-long | 16/16 | 0.919 | 1.000 |
| mid-short | 18/18 | 0.894 | 1.000 |

## 3. 失败用例分析（与 school-kb 报告逐条一致）

| 用例 | 查询 | 现象 | 判断 |
|---|---|---|---|
| `t2r-11747` | `qqqq如何阴线` | 返回空引用 | 无意义字符串查询，语料无对应内容。0.58 库级门槛判"库不覆盖"→拒答。**这是门槛的预期行为，属正确拒答**（该查询在关阈值组返回 5,205 字符的"最不相关段落"硬凑引用） |
| `t2r-5748` | `万里学院webvpn毕业还可以` | 8 条引用无命中 | 缺"毕业"语境的复合口语问法；召回同主题（校园 webvpn）但不含答案 |
| `t2r-7738` | `缺血总负荷0.0@1是什么` | 8 条引用无命中 | 符号 `@1` 破坏嵌入语义，核心术语被稀释 |

短板集中在**术语/符号型查询**——是嵌入模型的已知边界，与融合、重排无关；改进方向是查询侧规范化（剥离符号、抽核心术语），不是继续调 RRF 常数。

## 4. 拒答门控的取舍（重要）

- 开阈值组的 -2 分全部来自门控的两类行为：① 对无答案问题拒答（基准把"正确拒答"也记为 fail，因为 T2Ranking 全部用例 `answers=true`）；② 丢掉低于 0.45 地板的弱命中（其中个别其实是对的正例，recall 0.893 vs 0.934 的差值主要在此）。
- **这在真实业务里是净收益**：办公政务场景下"库里没有的问题"远多于基准里的比例，没有门槛时系统会对无答案问题编造引用（上面 t2r-11747 在关阈值时的表现就是实例）。
- **换嵌入模型必须重新标定两个阈值**（settings 键 `knowledge_retrieval_min_similarity` / `knowledge_retrieval_min_hit_similarity`，0 = 关闭；`/capability` 端点已暴露）。标定方法：跑本评测 + 构造一组业务侧"应拒答"用例（可参照 school-kb `eval/campus_eval.jsonl` 的 reject 类目），在两组分数间选平衡点。
- 评测脚本支持不改库临时覆盖：`--min-similarity X --min-hit-similarity Y`。

## 5. 复现

```bash
export OCTOP_HOME='D:\qingshan-1205\.octop-data'
cd Octop-origin
# 语料首次入库（~4 分钟，含嵌入）
python scripts/eval_retrieval.py --seed --reset
# 跑评测（--json --verbose 落盘逐用例明细；--min-pass 0.9 可作发版门禁）
python scripts/eval_retrieval.py --k 8 --json --verbose > report.json
```

## 6. 遗留物与清理

- 评测库 `t2ranking-eval`（4P4K1S）保留在实例中便于复跑；不需要时在知识库页面删除即可（或 `KnowledgeService.delete_base`），它会连同索引/原文件一起清理。
- `Octop-origin/eval/t2ranking.jsonl`（100 条用例，随 git 提交）+ `eval/t2ranking_corpus/`（3,461 篇，已 gitignore，与 school-kb 同一份）。
- `test_eval_metrics.py` 的数据集完整性校验在语料缺失时自动 skip。
