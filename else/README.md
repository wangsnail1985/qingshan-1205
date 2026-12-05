# else/ — 无法归类的文件

## 规则

1. 只放「既不是源码、测试、配置、文档、运行数据、构建产物，又暂时不能删」的东西。
2. 每个文件必须在下面的登记表里登记：来源、为什么无法归类、处置建议。
3. 不在 `else/` 里放业务代码；`else/` 不参与构建、打包与 CI。
4. 新增文件若无法归类，先放这里并登记，不得散落在仓库根。

## 已归入

| 文件 | 来源 | 为什么无法归类 | 处置建议 |
|------|------|----------------|----------|
| `PKG-INFO` | 上游 octop-harness 仓库根（sdist 产物，被 git 跟踪） | 它是 README + 项目元数据的重复产物，既不是源码也不是文档；上游 harness 仍然跟踪它，直接删除会在下次合并上游时复活 | 保留在 `else/`；若确认不再与上游 harness 合并，可删除 |

## 待处理（位于 `Octop-origin/` 内，受 subtree 锚点约束，暂不移动）

| 文件 | 规模 | 现状 | 建议 |
|------|------|------|------|
| `Octop-origin/kb-modify.patch` | 31MB，被跟踪 | kb 分支相对基线 `87999e0c` 的全量补丁，属于生成物 | P2 决定：迁到根 `else/`，或改为不提交、只保留生成命令 |
| `Octop-origin/docs/pr-assets/`、`Octop-origin/docs/pr-evidence/` | 3 张截图 | 上游 kb 分支同样包含 | 保持原位 |
| `Octop-origin/docs/user-guide.html`、`Octop-origin/docs/octop-introduction.html` | 2.6MB / 36KB | 导出的网页，不是 Markdown 源 | 保持原位 |
