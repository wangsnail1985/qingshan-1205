# Office 文档套件接入与改造修改报告

- 日期：2026-12-20
- 分支：`test-office`
- 涉及范围：WordCraft 集成与界面改造、DeckCraft / GridCraft / PdfCraft 真实 WASM 应用接入、主题与中文化、File 功能区、按文件隔离的悬浮聊天
- 相关文档：
  - `docs/WordCraft接入与改造说明.md`
  - `docs/WordCraft接入问题清单与优化建议.md`（修订 1–14，含逐项修复与实测明细）
  - `docs/部署文档-Ubuntu公网-1216.md`

---

## 1. 背景与目标

本阶段工作围绕「文档」中心展开，目标是把四个文档编辑器接入 Octop 工作区，并与 AI 聊天协同：

1. **WordCraft**：接入真实 WordCraft 0.21.0 Web 应用，修复中文渲染、连接工作区文件，并改造其界面（隐藏无关入口、File 菜单改为功能区、悬浮聊天）。
2. **DeckCraft / GridCraft / PdfCraft**：同样接入 ArtCraft 官方开源 WASM 应用（而非自建表单/大纲编辑器），共享 `craft-web-host` 宿主桥接协议，实现工作区文件读写、AI 工具编辑、悬浮聊天协同。
3. **界面一致性**：界面中文化、隐藏 Home / Discord / About 等入口、DeckCraft/GridCraft 的 File 菜单改为功能区、深浅色跟随系统。
4. **悬浮聊天按文件隔离**：每打开一个文件自动新建空对话，输入框提示「仅操作当前显示的文件」，发送后才创建线程进入记录，对话与 AI 操作只针对当前显示的文件。

---

## 2. 最终架构

```
Octop Dashboard (React)
 ├─ /office          文档 Hub（专家选择栏 + Word / PPT / Excel / PDF 入口）
 ├─ /office/word     WordCraft（WordCraftEditor 或空白草稿）
 ├─ /office/deck     DeckCraft（CraftEditor 或空白草稿）
 ├─ /office/grid     GridCraft（CraftEditor 或空白草稿）
 ├─ /office/pdf      PdfCraft（CraftEditor 或空白草稿）
 └─ FloatingChat     同源 iframe 嵌入真实 ChatPage，按当前文件 docKey 重建对话
        │
        ├─ 工作区文件（绑定模式）：/office/<app>?agent=<id>&file=<path>
        │    └─ 宿主桥接：<app>:ready / open / save / dirty / failed
        │       ├─ 打开：iframe 内应用 ← 工作区文件字节
        │       ├─ 保存：POST 保存消息 → PUT /agents/{id}/workspace/binary（expected_sha256 乐观锁）
        │       └─ 轮询：1.5s stat 检查外部/AI 修改，自动重新打开或提示冲突
        │
        └─ 独立入口（无文件参数）：自动在 /.octop/untitled/<token>/ 创建未命名草稿
             （未命名.docx / .pptx / .xlsx / .pdf），以宿主桥接模式打开并绑定当前文件

后端
 ├─ /wordcraft/* /deckcraft/* /gridcraft/* /pdfcraft/*   静态 WASM 站点（同源、正确 MIME/缓存）
 ├─ /pdfcraft/blank.pdf, /pdfcraft/未命名.pdf            空白 A4 PDF（供独立入口旧回退）
 ├─ /api/office/documents                                工作区同类文件列表
 ├─ /api/office/document (GET/POST)                      套件文档检查/手动保存（sha256 409 + 快照）
 ├─ /api/office/document/new                             创建空白 pptx/xlsx/pdf
 ├─ /api/office/word/new                                 创建空白 docx
 └─ AI 工具：
      office_read_docx / office_update_docx / office_apply_edits /
      office_list_versions / office_restore_docx
      deck_read_pptx / deck_edit_pptx / grid_read_xlsx / grid_edit_xlsx /
      pdf_read_pdf / pdf_edit_pdf
```

---

## 3. 修改明细（按阶段）

### 3.1 WordCraft 接入与基础改造

| 主题 | 修改内容 | 提交 |
| --- | --- | --- |
| 真实应用托管 | 同源 `/wordcraft/*` 静态站点（WASM MIME/缓存/路径围栏）；`?host=parent` 宿主桥接 | `257b781d` 等 |
| 中文字体 | 下载 Noto Sans SC 到 `vendor/wordcraft-web/fonts/` 并写入 IndexedDB `wordcraft/fonts`，解决中文方框 | `24690717` |
| 界面清理 | 移除 28px 状态栏；隐藏 Discord/共享/引文/开发工具/Paragraph Tools/About；右上角用户图标、搜索框、帮助框隐藏 | `24690717`、`e83d520e` |
| 悬浮聊天 | 嵌入真实 ChatPage；顶部专家选择 + 返回工作区 + 折叠按钮；中间折叠对话过程区；底部复用原聊天输入框；独立 office 线程；深浅色同步 | `3fb499cb`、`c93e6ef9`、`1f218f88` |
| File 菜单功能区 | 点击 File 不再打开原生 Backstage，改为自定义顶部功能区（新建/打开/信息/恢复/保存/另存为/打印/导出/关闭/选项）；自检兜底关闭原生 Backstage | `04c5f1ed`、`7a20334c` |
| 工作区绑定 | 聊天绑定当前显示的 WordCraft 文档；非绑定文档给出提示并可切回；新建改为创建工作区文件 | `d857a4cd` |
| 文档 Hub 与入口 | 导航 Office → 文档；文档首页应用入口；工作区入口改为「AI辅助编辑」，按文档类型分流 | `e83d520e`、`f9fdb32f` |
| 多格式 AI 编辑 | AI 文档工具支持 WordCraft 可打开的 odt/rtf/html/md/tex/txt（doc 只读） | `f6b3a368` |
| 问题清单第一梯队 | 乐观锁 `base_sha256`；rewrite 丢格式警告（默认 append）；遮罩 pointer-events:none + 宽度降级 + 画布取色；超链接重复修复；提示注入去重；部署预检面板 + 字体/资源脚本 | `7d68b872` |
| 问题清单第二梯队 | 文件标签自检降级；悬浮聊天独立线程；统一轮询调度器（后台降频）；`.doc` 双语提示 | `7a20334c` |
| 问题清单第三梯队 | `office_apply_edits` 保真段落编辑（图片/页眉/批注保留）；`.office-history` 自动快照 + 列表/恢复；office 分组文案；pytest；空白 WordCraft 页悬浮聊天 | `f6d36b91` |
| 问题清单全文 | 新增并修订 1–13 版（§9a–§9i 记录各轮修复与验证） | `0164b1f5`、`80012e6e` 等 |

### 3.2 套件应用初版与迭代（后被真实应用取代）

| 主题 | 修改内容 | 提交 |
| --- | --- | --- |
| 套件初版 | 六 AI 工具（deck/grid/pdf）、`/api/office/document`、三个自建编辑器页（大纲/网格/表格） | `878bb2c7` |
| 入口与编辑能力修复 | 文件选择器 + 新建空白文档；Deck 画布形状/几何/增删页；Grid 样式/行列；PDF 查找替换/保留页；修复幻灯片复制 | `e2274c65` |

> 说明：用户随后指出 PdfCraft 应呈现官方应用界面；自建编辑器前端已被真实 ArtCraft 应用取代并删除，后端 `suite.py`/`suite_tools.py` 及 `/api/office/document*` 保留给 AI 工具和 API 使用。

### 3.3 真实 ArtCraft 应用接入（DeckCraft / GridCraft / PdfCraft）

- **静态托管**（`src/octop/api/routers/office.py`）：通用化托管 `/wordcraft`、`/deckcraft`、`/gridcraft`、`/pdfcraft`；支持 `OCTOP_<APP>_WEB_DIR`、`OCTOP_HOME/<app>-web`、`vendor/<app>-web`；`.wasm` 返回 `application/wasm`，哈希资源长缓存，`index.html` 与 OCR `models/` 不缓存；PdfCraft 增加 COOP/nosniff；新增空白 PDF 路由。
- **资源获取**：新增 `scripts/fetch-craft-web.sh`（支持 wordcraft/deckcraft/gridcraft/pdfcraft 与 `--bundle`）；DeckCraft 额外下载 Noto Sans SC 字体。
- **前端宿主桥接**：新增 `CraftEditor.tsx`（镜像 `WordCraftEditor`）：
  - iframe `?host=parent&author=`，桥接 `<app>:ready/open/save/dirty/failed`；
  - 保存走 `PUT /agents/{id}/workspace/binary`（`expected_sha256` 冲突横幅）；
  - 1.5s stat 轮询，AI/外部修改自动重开或冲突提示；
  - 注册 `office_document` 聊天上下文；支持另存为切换绑定；
  - DeckCraft 就绪后先通过 `font.add` 注入 Noto Sans SC，再打开演示文稿（中文不显示方框）。
- **入口页面**（`CraftPages.tsx`）：`/office/deck|grid|pdf` 独立入口与 `?agent=&file=` 绑定入口；挂载悬浮聊天；删除旧 `SuiteEditors.tsx`/`officeDoc.ts`。
- **提交**：`60b667c6`。

### 3.4 主题、中文界面、隐藏入口与 File 功能区

| 主题 | 最终实现 | 提交 |
| --- | --- | --- |
| 深浅色跟随系统 | 宿主偏好保持 `system`；`CraftEditor`/`CraftPages` 把宿主解析出的明暗推给应用：DeckCraft `view.dark {on}`、GridCraft `view.darkMode {on}`；PdfCraft 配置 `theme` 直接写为宿主解析的 `light`/`dark`（`prepareCraftStorage`，首次无配置写入最小配置）；遮罩同源取色 | `253e8539`、`05454b46`、`0a016573` |
| GridCraft 中文 | 启动调用 `app.language.set {language:"zh"}`，预写 `gridcraft.ui.language="zh"` | `99e91346` |
| PdfCraft 中文 | 配置 `language = "auto"` 在中文环境显示中文（菜单/欢迎页/工具侧栏） | — |
| DeckCraft 中文重建 | 上游 v0.20.0 Release 未嵌入多语言目录且 zh-hans 无 `deckcraft.tsv`；从源码（main，0.20.0）启用 `zh-hans` 并生成 660 条中文目录（复用 201 + 人工翻译 459），用 Rust/trunk 重建 wasm 部署到 `vendor/deckcraft-web`；启动调用 `app.language {language:"zh-hans"}` | `383e6f94` |
| 隐藏 Home / Discord / About | DeckCraft：`app.qat {remove:"app.home"}` + 拦截原生 Backstage（Home/About/Discord 入口消失）；GridCraft：Home 位置遮罩 + 拦截 Backstage；PdfCraft：遮罩 Home / Discord / `帮助(H)`（含 About）；WordCraft 沿用既有隐藏 | `99e91346`、`383e6f94` |
| File 菜单改为功能区 | 新增 `craftFileRibbon.ts`：拦截 File 点击 + 300ms 自检关闭原生 Backstage，渲染中文标签条 + 分组命令（文件操作/文档/输出/设置）；支持 DeckCraft/GridCraft 标签切换、信息弹窗、文件打开、另存副本、打印、导出、关闭、选项 | `99e91346` |
| PdfCraft 默认空白 PDF | 新增 `/pdfcraft/blank.pdf`、`/pdfcraft/未命名.pdf`（A4 空白 PDF）；独立 `/office/pdf` 打开「未命名.pdf」空白文档并隐藏 Home 欢迎页；移除欢迎页 Discord 横幅遮罩，仅保留 home/discord/help-menu 三块遮罩 | `383e6f94` |

### 3.5 悬浮聊天按当前文件隔离对话

| 主题 | 实现 | 提交 |
| --- | --- | --- |
| 按文件新建对话 | `FloatingChat` 新增 `docKey`（Office 页传入 `file:<路径>` 或 `untitled:<app>`）；`scopeKey = agent:docKey` 变化时重挂聊天 iframe（src 固定 `/chat/<agent>?embed=1&officeEmbed=1`），不再复用旧 `octop:office-thread:<agentId>` 线程 | `3c5ed88e` |
| 发送后才进入记录 | 空对话停在 `officeEmbed=1` 状态（不跳首选会话、不发 `POST /threads`）；首次发送时 `useChatSend` 才 `createSession()` 建服务端线程并导航到 `/chat/<agent>/<threadId>` | `3c5ed88e` |
| 输入框提示 | `ChatInput` 新增 `placeholder` 属性；Office 悬浮聊天设为「仅操作当前显示的文件」；`officeEmbed` 在 ChatPage 内用 ref 锁存，发送后线程页仍保留提示 | `3c5ed88e` |
| 只操作当前文件 | 每次发送由 `getActiveWordCraftDoc()` 注入 `office_document`（实测 payload 当前文件路径）；切换文件后新对话携带新路径 | `3c5ed88e` |
| 未命名独立页真实草稿 | `/office/word|deck|grid|pdf` 无文件参数且有专家时，在 `/.octop/untitled/<token>/` 创建空白 `未命名.docx/.pptx/.xlsx/.pdf`，用宿主桥接模式绑定打开（AI 工具可实际读写、保存回工作区）；每次打开新 token/新对话；新增 `POST /api/office/word/new` | `3c5ed88e` |

---

## 4. 关键文件清单

**后端**
- `src/octop/api/routers/office.py`：四个 ArtCraft 应用静态托管、空白 PDF 路由
- `src/octop/api/routers/office_suite.py`：`/api/office/documents`、`/api/office/document`（GET/POST）、`/api/office/document/new`、`/api/office/word/new`
- `src/octop/infra/office/suite.py`、`suite_tools.py`：Deck/Grid/PDF 检查与编辑核心、六 AI 工具、`suite_blank`
- `src/octop/infra/office/tools.py`、`history.py`、`formats.py`、`middleware.py`：WordCraft AI 工具、快照历史、多格式转换、文档上下文提示
- `src/octop/infra/agents/manager.py`、`settings/tool_catalog.py`、`threads/artifact.py`：套件工具注册/分组/产物收集

**前端**
- `dashboard/src/components/CraftEditor.tsx`、`WordCraftEditor.tsx`：应用 iframe 与宿主桥接、轮询、冲突、主题、字体注入
- `dashboard/src/pages/Office/CraftPages.tsx`、`Office/index.tsx`：文档 Hub、四应用入口、未命名草稿创建、悬浮聊天挂载
- `dashboard/src/pages/Office/FloatingChat.tsx`：悬浮聊天外框、按 `docKey` 重建对话、专家选择、折叠
- `dashboard/src/utils/craftApps.ts`、`craftFileRibbon.ts`、`craftUiTweaks.ts`、`wordcraftBootstrap.ts`、`wordcraftUiTweaks.ts`、`wordcraftFileRibbon.ts`、`wordcraftScheduler.ts`：应用设置、主题、File 功能区、遮罩、字体/偏好、调度器
- `dashboard/src/pages/Chat/index.tsx`、`components/ChatInput.tsx`、`hooks/chatStore.ts`、`hooks/useChatSend.ts`：embed 模式、placeholder、office_document 注入、懒创建线程
- `dashboard/src/api/modules/officeDoc.ts`：新建未命名文档 API 封装

**脚本 / 文档**
- `scripts/fetch-wordcraft-web.sh`、`scripts/fetch-craft-web.sh`
- `docs/WordCraft接入与改造说明.md`、`docs/WordCraft接入问题清单与优化建议.md`、本报告

---

## 5. 验证记录

- **后端测试**：`tests/unit/infra/office` 16 passed（含 suite_tools 11 + office_tools 5）；`tests/unit/utils/test_doc_edit.py` 8 passed（合计 24 passed）。
- **前端检查**：`npx tsc -b --force` 通过；`BUILD_FAST=1 npx vite build` 成功。
- **浏览器实测（IAB）**：
  - WordCraft：中文正常渲染；File 功能区；文档绑定/冲突横幅；AI 写入回读；悬浮聊天主题同步。
  - 真实应用：PdfCraft 官方界面 + 工作区 PDF 打开与 Ctrl+S 写回；GridCraft 中文/数据查看；DeckCraft 中文界面（文件/主页/插入/…/视图、功能区中文）+ 幻灯片保存写回；DeckCraft `font.add` 中文字体生效。
  - 隐藏/功能区：DeckCraft QAT Home 移除、自定义中文 File 功能区、标签切换；GridCraft 中文 + Home 遮罩 + 文件功能区；PdfCraft Home/Discord/Help 遮罩与空白「未命名.pdf」默认打开。
  - 主题：宿主浅色时 PdfCraft 浅色（顶栏/侧栏白底，遮罩为白色无缝）；宿主深色时 DeckCraft `brightness=dark`、PdfCraft 深色、悬浮聊天深色；GridCraft `view.darkMode` 状态同步。
  - 按文件对话：打开 `hint-test.pdf` → 新空对话 + placeholder「仅操作当前显示的文件」+ 线程数不变；切换 `sample-pdf.pdf` → 重建空对话、activeDoc 更新；发送「你好」→ 线程数 +1、URL 跳 `thr_...`、placeholder 保留；WebSocket payload `office_document="/hint-test.pdf"`；独立 `/office/word|deck|grid|pdf` 均创建 `.octop/untitled/<token>/未命名.*` 草稿并绑定宿主桥接。
  - 测试产生的线程与草稿已清理。
- **服务运维**：后端改动通过 `schtasks /run /TN OctopStart` 重启（服务监听 `0.0.0.0:8088`）；前端产物读盘生效，旧标签页需强刷两次。

---

## 6. 已知限制与后续建议

1. **DeckCraft 中文覆盖度**：自建 zh-hans 目录 660 条覆盖核心菜单/功能；main 分支晚于词库的新增文案（如侧栏 `+ New Slide`、状态栏 `Slide 1 of 2` 的 `status.slideCount` 上下文、校对语言 `English (United States)`）仍回落英文。后续补齐 craft-i18n `zh-hans/deckcraft.tsv` 新键并重建即可。
2. **DeckCraft 重建产物不随 git 分发**：`vendor/deckcraft-web` 被 `.gitignore` 忽略；部署到其它服务器需携带本次重建目录（或按本报告流程重建），其余三套件同理需放置 `vendor/<app>-web` 或 `OCTOP_HOME/<app>-web`。
3. **GridCraft 深色 Web 构建**：命令/状态已同步（`view.darkMode` 返回 `{on:true}`、`gridcraft.ui.dark=true`），但当前 0.20.0 Web 构建画布未重绘为深色（上游限制）。
4. **PDF 文本编辑**：PdfCraft 自身支持批注/页面级编辑；AI 工具 `pdf_edit_pdf` 支持删页/旋转/合并/重排/仅保留/文本层替换与 add_text，PDF 复杂排版字体替换可能偏移。
5. **旧格式**：`.ppt`/`.xls` 由 python-pptx/openpyxl 无法直接解析，会返回明确的另存为提示；`.doc` 仍为 WordCraft 只读导入并在 UI 提示另存为 `.docx`。
6. **未命名草稿清理**：独立入口在 `.octop/untitled/<token>/` 生成空白草稿，不会自动删除（隐藏目录，避免误删用户编辑内容）；可在后续增加"空草稿自动清理"策略。
7. **主题联动时机**：PdfCraft 主题通过挂载前写配置生效，切换宿主外观后需重新打开/刷新 PdfCraft 页面才更新（其 Web 控件通道主题命令不可靠）。
8. **部署 nginx**：需为四个应用配置 `application/wasm` MIME、`.wasm/.js/.html` gzip、`index.html` no-cache；PdfCraft `models/`（OCR 模型）需保留并支持重新验证；静态站点体积较大，需确认磁盘/带宽。

---

## 7. 提交记录

| 提交 | 说明 |
| --- | --- |
| `3fb499cb` | 悬浮聊天嵌入原聊天页并默认折叠输入区；主题显式跟随应用/系统 |
| `24690717` | 移除 WordCraft 状态栏；内置中文字体；隐藏 Discord/多余标签/共享/Paragraph Tools/关于 |
| `c93e6ef9` | 悬浮聊天顶部专家选择+返回工作区+折叠按钮，底部复用聊天输入框 |
| `04c5f1ed` | WordCraft 文件标签改为功能区 |
| `d857a4cd` | 聊天仅绑定当前 WordCraft 文档；新建改为创建工作区文件；非绑定提示/切回 |
| `e83d520e` | 导航 Office → 文档；文档首页应用入口；Word 空白文档；隐藏右上搜索/头像 |
| `f9fdb32f` | 工作区入口改为 AI辅助编辑，按文档类型进入四个应用 |
| `f6b3a368` | AI 文档工具支持 WordCraft 全格式（doc 只读） |
| `1f218f88` | 修复悬浮聊天深色文字不可见与浅色不同步 |
| `7d68b872` | 第一梯队：乐观锁/rewrite 警告、遮罩鲁棒性、超链接、提示去重、部署预检 |
| `7a20334c` | 第二梯队：File 标签自检降级、独立线程、调度器、.doc 提示 |
| `f6d36b91` | 第三梯队：office_apply_edits、快照恢复、分组文案、pytest、空白页聊天 |
| `878bb2c7` | 接入 DeckCraft/GridCraft/PdfCraft（初版六工具与端点/编辑器） |
| `e2274c65` | 套件入口修复与常规编辑能力升级（后被真实应用取代前端） |
| `60b667c6` | 接入真实 DeckCraft/GridCraft/PdfCraft WASM 应用（通用托管 + host 桥接 + 字体注入） |
| `253e8539` | 深浅色跟随系统——嵌入应用主题同步 |
| `99e91346` | 套件界面中文化、隐藏 Home/Discord/About、Deck/Grid 文件菜单改为功能区 |
| `383e6f94` | DeckCraft 中文重建启用 zh-hans；PdfCraft 默认打开空白 PDF 并隐藏首页 |
| `05454b46` | PdfCraft 遮罩配色修复白色方块 |
| `0a016573` | PdfCraft 主题改为跟随宿主解析模式（修复浅色系统下仍深色） |
| `3c5ed88e` | 悬浮聊天按当前文件新建对话；未命名独立页绑定工作区草稿 |

---

*本报告基于代码走查、单元测试与浏览器自动化实测整理；更细的逐项根因、修复前后对比与验证记录见 `docs/WordCraft接入问题清单与优化建议.md` 修订 1–14。*
