# WordCraft 接入问题清单与优化建议

- 日期：2026-12-19（修订 3：第一梯队修复完成——replace 保真、乐观锁、遮罩鲁棒性、超链接重复、提示去重、部署预检面板；修订 2 补记主题缺陷修复与部署缺口）
- 修订 4（2026-12-19）：第二梯队完成——文件标签自检降级（§2.3）、悬浮聊天独立线程（§4.1）、轮询合并降频（§5.1）、.doc 提示（§3.2）；§3.3/§3.4 按用户指示暂不处理
- 修订 5（2026-12-19）：第三梯队完成——office_apply_edits 保真段落编辑（§3.1）、快照+版本恢复（§1.3）、工具面板 office 分组文案（§6.3）、office 工具 pytest（§6.4）、§5.3 评估结论（子域不可行，维持同源）；另按用户要求：空白 WordCraft 页也显示悬浮聊天
- 修订 6（2026-12-20）：参考 WordCraft 架构接入 DeckCraft / GridCraft / PdfCraft（原 §3.3/§3.4 落地）——六个 AI 工具、/api/office/document 端点、三个套件编辑器页（含悬浮聊天），明细见 §9d
- 修订 7（2026-12-20）：修复套件从文档中心进入无文件卡加载中/无法新建问题（文件选择器 + 新建空白文档）；三个套件编辑器从大纲级 MVP 升级为可常规编辑（Deck 画布形状/文本框/位置尺寸/排序，Grid 公式栏/样式/行列/工作表，PDF 文本替换/保留页/重排），明细见 §9e
- 修订 8（2026-12-20）：纠正接入路线——DeckCraft / GridCraft / PdfCraft 是 ArtCraft 开源 Rust/WASM 应用（与 WordCraft 同一套 `craft-web-host` 桥接协议），改为直接托管三个真实 Web 构建并复用 `?host=parent` 桥接（而非自建轻量编辑器）；自建页面已移除，明细见 §9f
- 修订 9（2026-12-20）：深浅色随系统——嵌入式应用同步宿主解析出的系统明暗（DeckCraft `view.dark`、PdfCraft `view.theme.dark/light`、GridCraft `view.darkMode`），宿主偏好保持 `system`；明细见 §9f 末尾「主题同步」
- 修订 10（2026-12-20）：真实应用界面整理——GridCraft 界面强制中文（PdfCraft 已中文；DeckCraft 0.20.0 上游无中文资源，详见 §9g）；隐藏 Home / Discord / About；DeckCraft 与 GridCraft 的 File 菜单参考 WordCraft 改为顶部功能区（自定义 File Ribbon），明细见 §9g
- 修订 11（2026-12-20）：DeckCraft 源码重建中文化（补齐 zh-hans 目录并替换 vendor 构建，启动时 `app.language=zh-hans`）；PdfCraft 进入 `/office/pdf` 默认打开空白 PDF「未命名.pdf」并隐藏 Home 首页（移除欢迎页 Discord 遮罩），明细见 §9h
- 修订 12（2026-12-20）：修复 PdfCraft 遮罩色块不跟随系统的问题——顶栏遮罩取色改用系统 `prefers-color-scheme`（PdfCraft `theme="system"`），宿主手动设为浅色时不再出现白色方块
- 修订 13（2026-12-20）：修正 PdfCraft 深浅色彻底跟随宿主/系统解析结果——`prepareCraftStorage` 在 iframe 挂载前把 `pdfcraft/config.toml` 的 `theme` 直接写为宿主解析出的 `light`/`dark`（首次访问写入最小配置），遮罩同步使用同一宿主模式，修复系统浅色时 PdfCraft 仍深色 / 白色方块
- 修订 14（2026-12-20）：悬浮聊天按打开的文件划分对话——每打开/切换一个文件自动新建空对话（发送后才在服务端建线程进入记录），输入框提示「仅操作当前显示的文件」，发送自动携带当前文件 `office_document`；独立入口（未命名 docx/pptx/xlsx/pdf）自动在工作区 `.octop/untitled/<token>/` 建真实空白草稿并绑定宿主桥接，使 AI 可实际操作该未命名文件，明细见 §9i
- 修订 15（2026-12-20）：选区联动扩展到全部四个应用——GridCraft 读取选区（区域/统计/单元格值）、DeckCraft 读取选中形状/幻灯片（文本/名称/页标题）；PdfCraft 因 Web 控制通道不响应且选区绘制在 Canvas 上暂无法读取（降级为浏览器文本选层，通常为空，已记录为上游限制）；中间件选区提示从「WordCraft 文本改写」泛化为按文档类型给出对应写回工具，明细见 §9j
- 修订 16（2026-12-20）：修复「PDF 红框加字」事故链——① `add_text`/`replace_text` 中文改用**内嵌字体子集**（微软雅黑等，自动 subset），不再用非内嵌 `china-s`（PdfCraft 等查看器可能不渲染、anydoc 提取为乱码）；② `pdf_inspect` 文本提取改为 **PyMuPDF 优先**（anydoc 降为扫描件回退），`pdf_read_pdf` 不再把正确的中文读成乱码误导智能体；③ `pdf_inspect` 的 `pageDetails` 暴露**批注/形状**（rect/type/color/contents），用户在 PdfCraft 画好框并保存后智能体可定位框体坐标在其内加字，明细见 §9k
- 修订 17（2026-12-20）：① 新增 `fix_fonts` PDF 操作——把用户在 PdfCraft 自带文本工具输入的中文（以非内嵌 `Heiti` 引用存储、PdfCraft 自己都渲染为 `?`）重新用内嵌字体落盘；② 修复同文档多次插入共用字体别名导致的子集化后新字形变 □□（每次插入唯一别名）；③ 实战修复用户文件（红框内「你好世界」恢复），智能体经批注定位成功读到框坐标，明细见 §9l
- 修订 18（2026-12-20）：新增 `add_text_in_annot` 一步式操作——按类型/颜色/nth 定位用户画的批注框并**自动居中落字**（字号自适应框体），智能体不再需要读坐标、算基线；同时回答「为什么不用 MCP 调 PdfCraft 命令」——Web 构建的控制通道不响应且该通道只存在于用户浏览器标签页内、服务端智能体无法触达（MCP 仅桌面版提供），详见 §9m
- 范围：`test-office` 分支上的 WordCraft 接入（`257b781d` ~ `1f218f88`）与对 WordCraft 0.21.0 界面的改造
- 结论来源：代码走查 + 本地实测（浏览器自动化、像素采样、转换器往返测试）
- 配套文档：`docs/WordCraft接入与改造说明.md`、`docs/部署文档-Ubuntu公网-1216.md`

**修订 2 复核结论（2026-12-19）**：逐条对照当前代码后，§1–§6 所有问题**仍然存在**（无一条已修复）；新增两项发现：① 悬浮聊天深浅色缺陷（`--fn-text` 未定义变量 + iframe 主题不同步）已在 `1f218f88` 修复，见 §9；② 部署链路存在资源缺口（git archive 不含 vendor → 服务器 404），见 §2.6。

**修订 3（2026-12-19）**：第一梯队全部落地并实测通过，涉及提交见 §10。§4.5 提示去重一并修复（改动同文件顺手完成）。§2.3「文件标签拦截」与 §3.x 能力项按计划留待后续梯队。

**修订 4（2026-12-19）**：第二梯队落地（§2.3 / §4.1 / §5.1 / §3.2），明细见 §9b；§3.3、§3.4 按用户指示跳过。

**修订 5（2026-12-19）**：第三梯队落地（§3.1 / §1.3 / §6.3 / §6.4 / §5.3），明细见 §9c；悬浮聊天覆盖空白文档页（用户新需求）。

**修订 6（2026-12-20）**：三个套件应用接入完成（§3.3/§3.4 不再是空占位），明细见 §9d。

---

## 0. 摘要

整体链路已经跑通：工作区 `.docx` 打开、手动编辑写回、AI 通过 `office_read_docx` / `office_update_docx` 改写同一文件、编辑器自动刷新、中文正常渲染、悬浮聊天复用原聊天页。

但**改造层（DOM 遮罩 + 像素级点击拦截）非常脆弱**，且**AI 写入路径缺少并发与格式保真保护**。其中已实测复现并可能造成用户可见错误或数据丢失的问题如下（修订 2 复核：全部**仍未修复**，另有悬浮聊天主题缺陷已于 `1f218f88` 修复，见 §9）：

| 级别 | 问题 | 后果 | 状态 |
| --- | --- | --- | --- |
| P0 | AI `replace` 写回丢失图片等富内容 | 用户文档内容被清空 | ✅ 已修复（修订 3，§1.1） |
| P0 | AI 写入无乐观锁，与用户手动编辑存在覆盖竞态 | 手动修改被覆盖且无合并机会 | ✅ 已修复（修订 3，§1.2） |
| P1 | DOM 遮罩为固定像素，窄窗口 / 深色主题下错位并挡住正常控件 | 界面出现白块、正常按钮点不到 | ✅ 已修复（修订 3，§2.1/§2.2） |
| P1 | 部署链路不含 WordCraft 静态包，服务器 404 且无友好提示（§2.6） | 上线后 Word 页白屏 | ✅ 前端预检面板已落地；服务器放置资源仍需运维执行（§2.6） |
| P1 | 悬浮聊天深色文字不可见 / 浅色不回同步 | 图标文字不可读 | ✅ 已修复（`1f218f88`，§9） |

其余为稳定性、可维护性与体验问题，见下文。

---

## 1. P0：AI 写回的内容保真与并发安全

### 1.1 `mode="replace"` 会丢掉图片（实测）

`office_update_docx(mode="replace")` 走 `from_markdown` → `DocxDocConverter.from_markdown`，即**用 Markdown 重新生成一份 docx**，而不是在原文档上做修改。

实测（`python-docx` 构造含 1 张图片 + 1 个表格的文档）：

```
orig pictures: 1   rebuilt pictures: 0
orig tables:   1   rebuilt tables:   1
orig size: 37090    rebuilt size: 36593
```

而 `mode="append"` 走 `append_markdown_to_docx`，实测图片与表格都保留：

```
orig pictures: 1   after append pictures: 1
orig tables:   1   after append tables:   1
```

问题在于**中间件提示词正在引导模型使用 replace**：

```
src/octop/infra/office/middleware.py:68
  '必须调用 office_update_docx 把结果写入 `{path}`（整篇重写用 mode="replace"，…'
```

模型看到用户说"把文档改写为……"时，最可能选的就是 `replace` —— 图片、页眉页脚、批注、修订、复杂编号与样式都会被丢弃，且用户不会收到任何提示。

**建议**

1. 默认模式改为 `append`；`replace` 改名为 `rewrite` 并在工具描述中明确"会丢失图片/页眉/批注/样式"，同时在返回结果里加 `"warning": "rewrite 模式重建文档，图片与复杂格式已丢失"`。
2. 真正的"改写整篇"应走 **WordCraft 自身的编辑命令**（`edit.replaceAll` / `text.insert` 等，见 `wordcraft.commands`），在原文档上修改后由 `file.save` 写回 —— 这样格式完整保留，也让 AI 的改动与用户在 WordCraft 里的手动编辑使用同一套文档模型（详见 §4.1）。
3. 在写回前做一次"原文件有图片 / 页眉 / 批注，而目标格式无法表达"的预检，命中时改为 `append` 或拒绝并提示用户。

### 1.2 AI 写入没有乐观锁，与用户手动编辑存在覆盖竞态

编辑器侧的保存是带乐观锁的：

```
src/octop/api/routers/workspace.py:465  PUT /agents/{id}/workspace/binary?expected_sha256=…
dashboard/src/components/WordCraftEditor.tsx:283  query.push(`expected_sha256=…`)
```

冲突返回 409，前端显示"文件已被 AI 或其他窗口修改"横幅，用户可以选择重新加载。

**但 AI 写入路径完全没有这层保护**（实测代码确认）：

```
src/octop/infra/office/tools.py
  if picked == "replace":
      new_bytes = from_markdown(rel, content)   # 直接重建
  await ws.aupload_bytes(rel, new_bytes)        # 无 hash 校验
```

竞态场景：

1. 用户在 WordCraft 里手动改了文档（内存中 dirty，尚未保存）；
2. 同时让 AI"把这篇改短一点"；
3. AI 用 replace 写回磁盘 → **用户的手动修改被覆盖**（磁盘上是 AI 版本）；
4. 编辑器轮询发现 sha 变化，但因为 dirty 只显示冲突横幅；
5. 用户点"重新加载" → 手动修改彻底丢失；若用户不点，内存里的手动修改与磁盘上的 AI 版本长期不一致。

**建议**

- `office_update_docx` 增加可选 `expected_sha256` 参数：工具先读一次文件算出 hash，写回时带上；服务端比对不一致则返回冲突错误，让模型改用"先读最新内容再合并"的策略。
- 或更简单：AI 写入前若检测到文档处于 dirty（前端把 dirty 状态通过 `office_document` 一起上报），后端**拒绝写回**并让前端提示用户"请先在 WordCraft 中保存，或允许 AI 覆盖"。
- 至少要在写回成功后由前端明确提示"AI 已覆盖工作区文件，当前 WordCraft 中有未保存修改"，并提供"以 AI 版本为准 / 保留我的修改"两个明确选项，而不是只有"重新加载"。

### 1.3 缺少 diff 预览与撤销

目前 AI 改动直接落盘，用户无法：

- 看到 AI 改了哪些段落；
- 在不满意时撤销；
- 在与手动修改冲突时选择合并。

**建议**：每次 AI 写回前保存一个快照（工作区 `.octop/office-history/<file>/<ts>.bak` 或 git 化），聊天消息里附"查看差异 / 撤销本次修改"入口。

---

## 2. P1：对 WordCraft 界面的改造方式脆弱

### 2.1 DOM 遮罩是固定像素，窄窗口下错位并挡住正常控件（实测）

`wordcraftUiTweaks.ts` 用绝对定位的彩色矩形覆盖 Canvas 上的原生控件：

```ts
const share      = makeMask(ownerDoc, "share",          { right: "0",   top: "30px", width: "64px",  height: "34px" });
const titleSearch= makeMask(ownerDoc, "title-search",   { right: "46px",top: "2px",  width: "198px", height: "26px" });
const titleUser  = makeMask(ownerDoc, "title-user",     { right: "12px",top: "2px",  width: "32px",  height: "26px" });
const paragraph  = makeMask(ownerDoc, "paragraph-tools",{ left: "772px",top: "60px", width: "100px", height: "100px" });
const about      = makeMask(ownerDoc, "about",         { left: "0",   bottom: "0", width: "206px", height: "56px" });
```

WordCraft 的功能区是**按窗口宽度重排**的，遮罩坐标却是写死的。实测把 iframe 宽度从 1251px 改到 900px：

- 遮罩矩形仍在 `left: 772px`（`canvasRect` 宽度已变成 900）；
- WordCraft 的 **Paragraph Tools 组随布局左移**，900px 截图里该组仍然完整可见（遮罩没盖住它），而遮罩实际盖在了右侧的"查找 / 替换 / 编辑"区域上 —— **挡住的是正常控件，不是目标控件**。

同时遮罩是 `pointer-events: auto`，所以被误盖的按钮直接点不到。

**建议**

1. 不要再用固定像素：改为在 `uiInspect` 里读取目标控件的实际矩形（WordCraft 的 `ui.accessTree` 能给出控件树，可据此定位"Paragraph Tools"、"共享"、"搜索命令和帮助"等名称对应的矩形），按实际矩形动态遮罩；矩形取不到时**放弃遮罩**，而不是盖错位置。
2. 遮罩区域只做视觉遮挡（`pointer-events: none`），避免误伤交互；确实要禁用的按钮，改为在 WordCraft 侧真正禁用（例如把对应命令从 Quick Access Toolbar 移除）。
3. 如果一定要用坐标，必须监听 `resize` / `uiInspect.canvasRect` 变化并重新计算，且加"越界即停用"的保护。

### 2.2 深色主题下遮罩配色不跟随（实测）

遮罩颜色按 qingshan 的 `useTheme().isDark` 选择（`#f0f0f0` / `#f9f9f9`），而 WordCraft 的主题是通过 `execute("ui.theme")` 设置的 —— 两者可以不一致（用户在 WordCraft 内自己切深色、或 qingshan 主题与 WordCraft 主题不同步）。

实测切到 WordCraft 深色后取样：

```
titlebar bg (y=15,x=600)          (31, 31, 31)
mask title-search (y=15,x=1100)   (240, 240, 240)   ← 亮色块，背景却是深色
mask title-user   (y=15,x=1270)   (240, 240, 240)
mask paragraph    (y=100,x=860)   (249, 249, 249)
```

截图里右上角与功能区中部出现明显白色矩形。

**建议**：遮罩配色从 WordCraft 实际渲染结果取（例如对 Canvas 截图做区域采样，或直接用 `uiInspect` 暴露的主题色），而不是复用 qingshan 的主题布尔值；两者不一致时宁可不遮。

### 2.3 "文件"标签的像素级点击拦截不可靠（实测）

自定义功能区依赖在 Canvas 上拦截"文件"标签的点击：

```ts
// wordcraftFileRibbon.ts:1526
return x >= 7 && x <= 52 && y >= 30 && y <= 60;
```

拦截点在 `pointerdown/mousedown/pointerup/mouseup/click` 上 `preventDefault + stopImmediatePropagation`。

实测用**真实鼠标点击**"文件"标签，在 1251px / 900px / 700px 三种宽度下：

```
{ "open": "0", "backstage": false, "tab": "Design" }
```

即**自定义功能区没有打开**，WordCraft 自己切到了别的标签。这说明当前拦截方式与 WordCraft 内部事件处理顺序高度耦合，坐标稍变或事件顺序变化即失效；一旦失效，用户点击"文件"会看到原来那个蓝色全屏后台页。

**建议（二选一）**

- **A. 走 WordCraft 命令**：WordCraft 有 `ui.backstage` 命令与 `backstage_page` 参数，但页面级布局无法直接改写。若未来上游支持"自定义 Backstage"，应改用其接口而不是劫持点击。
- **B. 劫持得更稳**：监听 `pointerdown` 之外，同时用 `capture` 阶段 + `pointerId` 校验，并在命中后**主动执行** `ui.backstage {value:false}` 把原生后台页关掉；坐标改为相对 Canvas 的 `getBoundingClientRect()` 计算，且加命中自检（点击后检查 `uiInspect.ui.backstage` 是否仍为 true，若已被打开则立刻关闭并显示自定义功能区）。

### 2.4 自定义功能区面板同样是固定高度

`wordcraftFileRibbon.ts` 中面板固定 `top: 30px; height: 128px`，只在 `canvasRect[1]` 变化时微调。WordCraft 的界面缩放（File ▸ Options ▸ Display → 界面大小，`uiScale: auto`）会改变功能区行高，导致面板与原生功能区错位。

**建议**：面板高度改为跟随 `canvasRect[1] - 30`（Canvas 内容区顶部），并在 `uiScale`/窗口变化时重算。

### 2.5 WordCraft 升级即失效

遮罩坐标、点击区域、功能区结构全部绑定 0.21.0 的界面布局。上游一旦改版，这些改造会静默失效（表现为按钮重新出现或遮罩盖错地方），且没有任何告警。

**建议**：在 `wordcraft:ready` 时记录 `appVersion`，与配置中的已知版本比对；不匹配时在界面上提示"当前 WordCraft 版本与文档定制不匹配"，并自动降级为不遮挡（宁可露出按钮，也不要盖错）。

### 2.6 部署链路资源缺口（修订 2 新增）

按现有发布 SOP（`git archive HEAD Octop-origin` 导出干净树 → VM3 构建镜像），`vendor/wordcraft-web/`（139MB，gitignore）**不会进入构建上下文**，镜像里也就没有静态包。合并本分支后服务器上 `/wordcraft/*` 会 404：

```
{"detail":"WordCraft web build is not installed"}
```

而前端对 404 没有友好处理：iframe 直接渲染这段 JSON，用户看到的是白屏/裸 JSON，没有任何"未安装"提示（`wordcraft:failed` 只覆盖 WASM 启动失败，不覆盖资源 404）。

**建议**

1. 资源走数据卷部署：`/kexue/qingshan/data/wordcraft-web/`（容器内 `{OCTOP_HOME}/wordcraft-web`，`wordcraft_web_dir()` 第二候选会找到）；`fetch-wordcraft-web.sh` 增加 tar 打包与 SHA256 校验。构建机 VM3 直连 GitHub 被墙，下载必须在能出网的机器上执行——不能塞进镜像构建。
2. 前端在挂载 iframe 前预检 `HEAD /wordcraft/index.html`，非 200 时显示"WordCraft 编辑器未安装到本服务器"的引导文案，而不是裸 404。
3. 生产 nginx（.19 `mcn.xueai.art.conf`）当前 `gzip_types` 不含 `application/wasm`——127MB 明文传输；实测 gzip -9 可压到 44MB。需在 http 块补 `gzip_types application/wasm text/javascript text/html;`，并为 `/wordcraft/` 单独开 `proxy_buffering on`（避免大文件长占无缓冲连接）。

---

## 3. P1：WordCraft 侧的能力没有被充分利用

### 3.1 AI 改文档没有走 WordCraft 的编辑命令

WordCraft 自带 400+ 条命令，其中与文档编辑直接相关的有：

```
edit.find / edit.replace / edit.replaceAll / edit.findNext
text.insert / text.newParagraph / text.lineBreak
select.range / select.all / caret.set
file.save / file.saveAs / file.info / file.inspect
```

我们现在的 AI 路径是"**Markdown 中间表示 + 整文件重建**"（§1.1），而 WordCraft 已经把文档建模成结构化对象，完全可以在**原文档上做精确修改**：

- 保留全部格式、图片、页眉页脚、批注、修订；
- 改写/续写只影响指定段落；
- 与用户在 WordCraft 里的手动编辑共享同一份文档与撤销栈。

**建议（中期最有价值的一项）**：把 `office_update_docx` 升级为"**编辑指令**"形态，例如工具返回结构化操作 `{op:"replace_range", find:"…", with:"…"}` / `{op:"append_paragraph", text:"…"}`，由宿主页面在 iframe 内调用 WordCraft 命令执行，再用 `file.save` 写回工作区。工具本身仍返回结果，模型侧体验不变。

### 3.2 `.doc`（旧版二进制）在 AI 路径上是死路

`aiEditApp.ts` 把 `.doc` 也映射到 WordCraft，而 WordCraft 对 `.doc` 只做**导入**（不能保存为 .doc）；同时我们的 `from_markdown` 对 `.doc` 直接抛错：

```
src/octop/infra/office/formats.py
  "legacy .doc is import-only in WordCraft; save it as .docx before AI editing"
```

用户点"AI辅助编辑"打开 .doc → 可以读、改不了、写不回，形成断路。

**建议**：`.doc` 不进入 AI 辅助编辑入口，或在打开后明确提示"请先另存为 .docx"并提供一键转换（用 anydoc 读出 Markdown → 生成 .docx）。

### 3.3 PPT / Excel / PDF 的 AI 能力为空

`DeckCraft` / `GridCraft` / `PdfCraft` 目前是空白占位页；`aiEditApp.ts` 已把 `.pptx/.xlsx/.pdf` 路由过去，用户点进去只得到空白页，没有"即将支持"提示，也没有降级路径（如 PPT 用 `python-pptx` 读写、Excel 用 `openpyxl` 读写 —— 这两个库已在依赖里）。

**建议**：占位页给出明确状态文案与"先用 Word 文档起草，再导入"的路径；后续接入 `python-pptx` / `openpyxl` 工具链。

### 3.4 PDF 无法进入 WordCraft 链路

`.pdf` 走 `PdfCraft`（空白页），而 WordCraft 只导出 PDF 不导入 PDF。anydoc 具备 PDF→Markdown 能力（含 OCR，但 hosted OCR 需要外部 API），可在 `PdfCraft` 里先用 anydoc 提取文本交给 AI，再把修改结果导出为 PDF。

---

## 4. P2：状态一致性与交互设计

### 4.1 悬浮聊天与主聊天共用同一个会话线程

`FloatingChat` 加载 `/chat/<agentId>?embed=1`，而 ChatPage 在没有 `threadId` 时会自动跳到"首选会话"（最近有活动的会话）：

```
dashboard/src/pages/Chat/hooks/useChatNavigation.ts:152
  const preferred = pickPreferredSession(sessions);
  navigate(`/chat/${agent}/${preferred.id}`, { replace: true });
```

结果：Office 页里发的消息会写进主聊天里同一个线程，用户在两个界面同时操作会互相串消息、抢占同一会话。

**建议**：Office 页使用**独立线程**（如 `/chat/<agentId>?embed=1&thread=office-<agentId>-<doc>`，或强制新建会话），并在顶部展示该线程名，避免与主聊天混淆。

### 4.2 选区上下文只在发送瞬间采样

选区通过 `docInspect()` 在点击发送时读取（`chatStore.ts:3200`）。用户在发送前若切换了选区、或 WordCraft 在后台标签页（rAF 暂停导致 `docInspect` 超时），AI 拿到的就是空选区 —— 之前已出现过"我这边收到的 <selection> 仍然是空的"的对话。

**建议**：WordCraft 侧监听选区变化并增量上报（宿主页面缓存"最近一次非空选区"），发送时优先用缓存值；或明确提示"未检测到选区"。

### 4.3 文档绑定状态依赖文件名匹配，边界情况脆弱

`WordCraftEditor` 通过比较"活动文档路径 basename == 工作区文件 basename"来判断绑定：

```
WordCraftEditor.tsx  →  const expected = basename(relRef.current).toLowerCase();
```

问题：

- 同一目录下同名不同扩展名的文件（`a.docx` / `a.odt`）会互相误判；
- WordCraft 内部"打开本地文件"会产生多份同名文档（实测 `file.open` 每次新建文档，`id` 递增），basename 匹配会命中错误的一份；
- "切回工作区文档"用的是 `view.switchWindows {id}`，在没有完全匹配时退化为"重新从工作区加载"，会丢失 WordCraft 内未保存的其它文档状态。

**建议**：改用稳定标识（WordCraft 打开宿主文件时回报的 `documentId`），宿主保存 `documentId ↔ 工作区路径` 映射，而不是靠文件名猜测。

### 4.4 文件功能区"打开"本地文件会与工作区脱节

功能区"打开"用 `<input type=file>` + `file.open {path, data}`，打开的是**没有工作区归属**的文档；此时聊天绑定会失效并提示"当前编辑器显示的不是工作区文档"。

**建议**：打开本地文件时先导入工作区（`PUT /workspace/binary`），再让 WordCraft 打开工作区里的那一份，这样"打开"与"AI 辅助编辑"闭环。

### 4.5 提示注入在每个模型调用里重复插入

`OfficeHintMiddleware._with_office_hint` 每次 `wrap_model_call` 都会：
- 向 `system_message` 追加提示（已用 `_HINT_MARK` 去重）；
- **向 `messages` 里插入一条 `SystemMessage`**（`_insert_hint_before_last_user`）—— 这一路径**没有去重**。

一轮里若模型调用 3 次（2 次工具调用），messages 里就会出现 2–3 份重复提示；按当前提示长度约 170–380 tokens 估算，一轮多工具任务会额外消耗数百 tokens，且提示内容会随历史一起进入缓存。

**建议**：在 messages 插入路径也按 `_HINT_MARK` 去重（存在则跳过），或改为"仅在最后一条用户消息之后插入一次"。

**修订 2 复核**：已用脚本模拟一轮两次模型调用实测确认——`_insert_hint_before_last_user` 连续执行两次后 messages 中出现 **2 条**重复提示，无任何去重；§6.3 的分组文案缺失同样复核成立（`toolSettings.categories` 中无 `office` 键）。

---

## 5. P2：性能与资源

### 5.1 多路轮询常驻

| 位置 | 周期 | 作用 |
| --- | --- | --- |
| `WordCraftEditor.tsx:649` | 1500ms | `/workspace/stat` 轮询 + `uiInspect`（文档一致性检查） |
| `wordcraftUiTweaks.ts:184` | 400ms | `uiInspect`（标签/后台页状态 → 遮罩显隐） |
| `wordcraftFileRibbon.ts:1581` | 500ms | 主题变化检测 |
| `wordcraftFileRibbon.ts`（openRibbon 内） | 每次打开 | `uiInspect`（读 tabs / canvasRect） |

每个 `uiInspect` 都要跨 postMessage 进入 WASM 主线程排队应答。标签页隐藏时只有 `WordCraftEditor` 会跳过（`document.hidden` 判断），另三路不会。

**建议**：合并为**单一调度器**（一个 500ms 循环驱动所有 UI 状态），并在 `document.hidden` 时整体降频到 2s；`uiInspect` 结果缓存复用。

### 5.2 首屏资源体积大

- `wordcraft-web-*.wasm`：**127 MB**；
- `NotoSansSC-VF.ttf`：**17.8 MB**（首次访问需下载后再写入 IndexedDB）。

`/wordcraft/*` 目前无鉴权、无速率限制，任何人都能拉走这 140MB+。

**建议**：静态资源加 ETag/Range 支持与限流；字体改为按需从 CDN 取或做子集化；生产环境评估 gzip/brotli 预压缩与 `Cache-Control` 策略。

### 5.3 iframe 与同源带来的安全面

WordCraft 以**同源**方式嵌入（`?host=parent` 需要同源），其 WASM/JS 与 dashboard 共享 `localStorage`，其中存有 `auth_token`。上游供应链一旦被污染，理论上可直接读到登录令牌。

**建议**：把 WordCraft 静态站点部署到**独立子域**（如 `docs.qingshan.art`），并用 `postMessage`（`targetOrigin` 精确指定）通信；若必须同源，则至少把令牌改为 HttpOnly Cookie（前端不直接可见）并给 iframe 加 `sandbox`（注意 `allow-same-origin` 与存储的取舍）。

---

## 6. P2：可维护性与一致性

### 6.1 两套 Markdown 方言并存

- `src/octop/infra/utils/doc_edit.py::DocxDocConverter` —— 我们自己的 docx 转换器（在线编辑与 AI 工具共用）；
- `anydoc`（firecrawl-anydoc，已在依赖中）—— 用于读 `.odt` / `.rtf` / `.doc`。

两者输出并不一致（实测同一份 docx：我们的输出无段间空行，anydoc 有），模型在不同扩展名上会看到不同风格的内容。

**建议**：统一为一套：读全部走 anydoc，写全部走我们自己的转换器（anydoc 只提供读）。

### 6.2 docx 转换器存在超链接文本重复（实测）

```
MD: '访问 示例站点示例站点'
```

原因：`DocxDocConverter._render_paragraph` 既遍历 `paragraph.runs`（python-docx 1.2 的 `runs` 已包含超链接内的 run），又追加 `paragraph.hyperlinks` 的文本，导致同一段文字出现两次；AI 读到后再写回就会把重复文本固化进文档。

**建议**：删除 `hyperlinks` 的重复追加，或改为只在 `runs` 不含超链接 run 时才补。

### 6.3 工具命名与实际能力不符

工具仍叫 `office_read_docx` / `office_update_docx`，但已支持 `.odx/.rtf/.html/.md/.tex/.txt`；名称带 `docx` 会误导模型只在 docx 上使用。

**建议**：新增语义更准的名字（`office_read_document` / `office_update_document`）并保留旧名别名；`tool_catalog.py` 中的分组 `"office"` 在前端 `toolSettings.categories` 里**没有对应文案**（缺 `categories.office`），工具设置面板会直接显示原始 key `office`。

### 6.4 缺少针对新链路的自动化测试

现有 `tests/unit/utils/test_doc_edit.py` 只覆盖 docx 转换器；新增的 `formats.py`（多格式往返）、`office/tools.py`（路径校验、格式白名单）、前端遮罩/功能区逻辑都没有测试。

**建议**：至少补三组用例：多格式 Markdown 往返（含图片/表格/超链接）、`office_update_docx` 的格式白名单与 `.doc` 拒绝、遮罩/拦截在窄宽度下的行为（可用 Playwright）。

---

## 7. 需求对齐问题

1. **"5 个图标"与实现的 4 个不一致**：需求写"Word、PPT、Excel、PDF"共 4 个（文中提到 5 个），当前实现 4 个；若确有第 5 个应用需确认名称与目标路由。
2. **"AI辅助编辑"目前只对 docx 真正可用**：入口已按类型分流，但只有 Word 落地，其余三个是空白页；需求上"根据文档类型分别进入"已满足形态，能力待补。
3. **文档首页的专家选择列表与"自动化"页一致**（已满足），但 Office 页面当前是 `FULLSCREEN_PATHS` 之外的普通页面，滚轮/内边距表现与自动化页并不完全一致，若要求"整体布局参考自动化"，建议改为同样走 `PageShell` + 非全屏容器（当前已用 `PageShell`，但 `/office/word` 等子页仍是全屏，视觉跳变需确认是否可接受）。

---

## 8. 建议的处理顺序

**第零梯队（已完成）**

- ✅ 悬浮聊天深色文字不可见 + 浅色不回同步（`1f218f88`，详见 §9）。

**第一梯队（合入主线前）**

1. `replace` 模式改为不丢图片：默认 `append`，`replace` 改名并加警告（§1.1）。
2. AI 写入加乐观锁或 dirty 保护，避免覆盖用户手动编辑（§1.2）。
3. 遮罩改为按实际控件矩形定位，失败则不遮；去掉固定像素与固定颜色（§2.1、§2.2）。
4. 修 docx 超链接重复（§6.2）。
5. 部署资源方案落地 + 前端"未安装"友好提示（§2.6，随合并/上线必须处理）。

**第二梯队（体验与稳定性）**

6. "文件"标签拦截改为可自检的方案，失败时降级（§2.3）。
7. 悬浮聊天使用独立线程，避免与主聊天串会话（§4.1）。
8. 合并轮询为单一调度器并在后台降频（§5.1）。
9. `.doc` 明确提示另存为 `.docx`；PPT/Excel/PDF 占位页给状态文案（§3.2、§3.3）。
10. 提示注入去重（§4.5，已实测确认重复，改动极小）。

**第三梯队（能力建设）——✅ 已完成（修订 5）**

11. ✅ 保真段落编辑：`office_apply_edits`（python-docx 原地改，图片/页眉/批注保留；§3.1）。完整的"AI 走 WordCraft 命令"通道仍可作为后续增强（需前后端指令协议）。
12. ✅ 自动快照 + `office_list_versions` / `office_restore_docx` 撤销（§1.3）；聊天侧差异预览 UI 待后续。
13. ⚠️ §5.3 子域方案经评估不可行（host=parent 要求同源），维持同源；令牌 HttpOnly 暂缓（§9c 表内结论）。
14. ✅ office 工具 pytest（§6.4）+ 分组文案（§6.3）；工具改名保持旧名（避免破坏存量 tools_disabled 配置），已记录。

---

## 9a. 修订 3 修复明细（第一梯队，全部实测通过）

| 项 | 修复内容 | 验证 |
| --- | --- | --- |
| §1.1 replace 保真 | `office_update_docx`：`mode` 默认改 `append`；`replace` 作为 `rewrite` 别名保留兼容；rewrite 结果携带 `warning`（原文档含图片/页眉/批注时点名具体丢失项）；中间件提示不再引导用 replace | 直测：rewrite 带 `warning: rewrite dropped pictures…`；append 无警告；文档含图片时被点名 |
| §1.2 乐观锁 | `office_read_docx` 返回 `sha256`；`office_update_docx` 新增 `base_sha256`——写回前重读比对，不一致返回 conflict 并要求模型重读合并；编辑器冲突横幅新增「保留我的修改」忽略按钮（同 sha 不再打扰，再次 AI 写入重新出现） | 直测：stale `base_sha256` → conflict；浏览器：横幅出现 → 保留消失 → 二次写入重现 → 重新加载取回 AI 版本 |
| §2.1/§2.2 遮罩 | 遮罩全部 `pointer-events:none`（纯视觉，不再挡点击）；画布宽 <1150px 时 paragraph 遮罩自动停用、<1000px 时标题栏遮罩停用（越界即停用）；颜色改为对 WordCraft Canvas 截图**采样实际背景**（含 ui.theme 变化重采样），废弃固定配色 | 实测：1087px 时 Paragraph Tools 正常可见不再被误盖；1251px 遮罩恢复且颜色 rgb(44,44,44) 与功能区一致；深浅色均无白块 |
| §6.2 超链接重复 | `_render_paragraph` 移除 `hyperlinks` 重复追加（python-docx ≥1.0 的 runs 已含链接文本） | 实测 `访问 示例站点`；`tests/unit/utils/test_doc_edit.py` 8 用例全过 |
| §4.5 提示去重 | `_insert_hint_before_last_user` 插入前先剔除旧提示（含选区更新场景），多工具轮次始终只有 1 条 | 直测：两次插入后仍 1 条；基础 system 消息保留 |
| §2.6 部署预检 | 前端 iframe 挂载前 `GET /wordcraft/index.html` 预检；缺失时显示「未安装 + fetch 脚本指引 + 重试」面板（编辑器页与独立页都有）；后端 404 detail 给出可操作指引；`fetch-wordcraft-web.sh --bundle` 打包 tar.gz + sha256 供服务器放置 | 实测：移走 vendor 重启 → 出现引导面板、无裸 JSON；恢复重启 → 编辑器正常 |

## 9b. 修订 4 修复明细（第二梯队，全部实测通过）

| 项 | 修复内容 | 验证 |
| --- | --- | --- |
| §2.3 文件标签拦截 | 从"依赖像素拦截"改为"拦截 + 自检兜底"：`installWordCraftFileRibbon` 返回句柄（cleanup/openRibbon/isOpen）；UI-tweaks 轮询发现原生 Backstage 打开且自定义功能区未开时，立即 `ui.backstage{value:false}` 并打开自定义功能区——无论点击拦截是否失效、用户走 Alt+F 还是其它路径，都不会落在蓝色全屏后台页 | 实测：命令打开原生 Backstage 后 ≤200ms 即被关闭并转为自定义功能区（open=1, backstage=false） |
| §4.1 独立线程 | FloatingChat 按 agent 持久化线程 id（`octop:office-thread:<agentId>`）：首访带 `officeEmbed=1`（ChatPage 跳过"首选会话"重定向，停在空会话）；发送创建线程后 ChatPage `postMessage octop:office-thread` 回传，宿主写 localStorage；再次进入直接 `?embed=1` 附着同一线程 | 实测：office 内两轮对话均落在 thr_01MA7EDS…；重载 Office 页 src 直达该线程；主聊天仍跳自己"最近会话"（既有行为，线程 id 相互独立不串写） |
| §5.1 轮询合并 | 新增 `wordcraftScheduler.ts` 单一 400ms 主 tick：编辑器 stat 轮询（1500ms，后台完全暂停）、UI-tweaks 遮罩轮询（400ms→后台 2s）、功能区主题检查（500ms→后台 2s）统一注册，替代三路独立 setInterval | 构建通过；编辑器自动刷新、遮罩显隐/配色、功能区主题均正常工作 |
| §3.2 .doc 提示 | `formats.py` 两处拒绝文案改为双语可操作指引；编辑器对 `.doc` 文档常驻蓝色横幅「旧版 .doc 仅支持导入……请另存为 .docx」 | 代码+编译验证（工作区暂无 .doc 样本，未做浏览器实测） |

## 9c. 修订 5 修复明细（第三梯队，全部实测通过）

| 项 | 修复内容 | 验证 |
| --- | --- | --- |
| §3.1 保真段落编辑 | 新工具 `office_apply_edits(path, edits, base_sha256?)`：python-docx 在**原文档**上做段落级 `replace / insert_after / append`（find 空白不敏感且要求唯一匹配，任一失败整批不写回；replace 保留段落样式并复制首个 run 字符格式）。不重建文档 → **图片、页眉页脚、批注、表格全保留**（仅 .docx；其它格式提示用 append）。已注册 manager/tool_catalog，纳入 artifact 工具基集，中间件提示优先使用 | pytest：replace 后 `inline_shapes==1`；歧义 find 整批拒绝且文件字节不变；乐观锁 conflict 生效 |
| §1.3 快照+撤销 | 新增 `history.py`：每次 AI 写回（update/apply_edits/restore 前）自动把原文件存入工作区 `.office-history/<rel>/<ts>-<sha8>.bin`（index.json 记录，保留 10 份，pre_restore 也入档）；新工具 `office_list_versions` / `office_restore_docx(file)` 按快照文件名精确恢复（同秒双快照 ts 冲突 bug 已修：恢复按唯一 file 名匹配） | pytest：append 后快照存在且 sha=写前；restore 后内容回滚、图片保留 |
| §6.3 分组文案 | `toolSettings.categories.office`（文档编辑 / Documents）+ ToolsPanel `CATEGORY_ORDER`/`CATEGORY_ACCENT` 补 office | 工具面板按分组显示中文标签 |
| §6.4 自动化测试 | 新增 `tests/unit/infra/office/test_office_tools.py`（5 用例）：保图 replace、insert_after+append、歧义 find 不写回、乐观锁、快照恢复往返；连同 doc_edit 8 用例 **13 passed** | `pytest tests/unit/infra/office tests/unit/utils/test_doc_edit.py` |
| §5.3 评估结论 | WordCraft `?host=parent` 桥接**要求同源**（HOSTING.md：跨源 iframe 无父桥，保存会退化为浏览器下载）→ 独立子域方案不可行；维持同源，`/wordcraft/*` 无鉴权风险记录在案；令牌 HttpOnly 改造涉及全站鉴权链路，暂缓 | 结论已记录，无代码改动 |
| 空白页聊天（新需求） | `/office/word` 无 agent/file 时也渲染 `FloatingChat`（绑定当前激活专家，仍走 office 独立线程）；打开工作区文档后自动升级为文档绑定模式 | 实测：空白页右下角出现悬浮聊天，专家选择/返回工作区/折叠齐全 |

## 9d. 修订 6 明细（DeckCraft / GridCraft / PdfCraft 接入）

参照 WordCraft 模式（同源桥接/工作区绑定/AI 工具/悬浮聊天/乐观锁+快照）为其余三种文档类型建立同类链路：

**后端**
- `src/octop/infra/office/suite.py`：三格式的核心操作（deck_outline/apply、grid_inspect/apply、pdf_inspect/apply——删除页/旋转/合并），供 AI 工具与 HTTP 端点共用；
- `src/octop/infra/office/suite_tools.py`：6 个 AI 工具 `deck_read_pptx / deck_edit_pptx / grid_read_xlsx / grid_edit_xlsx / pdf_read_pdf / pdf_edit_pdf`，全部带 `base_sha256` 乐观锁 + `.office-history` 自动快照（恢复复用 office_list_versions/restore）；
- `src/octop/api/routers/office_suite.py`：`GET/POST /api/office/document`（检查 + 手动保存，owner 校验、expected_sha256 409、快照），挂载于 app.py；
- manager.py 合并构建、tool_catalog 登记（office 分组）、artifact 基集收录三个编辑工具；中间件提示按扩展名映射工具组。

**前端**
- `api/modules/officeDoc.ts`：inspect/save 封装；
- `pages/Office/SuiteEditors.tsx`：三个编辑器页（DeckPage 幻灯片大纲编辑：标题/正文/备注+增删复制；GridPage 可编辑单元格网格+工作表页签+追加行；PdfPage 原生预览+删除页/旋转/合并工具栏），统一共享脚手架（加载/轮询冲突横幅/保存反馈），全部右下角挂 FloatingChat（office 独立线程）；
- 路由 `/office/deck|grid|pdf` 由空白占位替换为真实编辑器（保留原路径，`aiEditApp.ts` 分流不变）。

**验证**
- pytest：新增 `test_suite_tools.py` 6 用例（deck 增改/锁、xlsx set_cells+公式保留+加表、pdf 删页/旋转、跨文件合并、冲突与快照）——office 全套 **11 passed**，连同 docx 侧共 **19 passed**；
- 浏览器实测：Deck 页加载 sample-deck.pptx 大纲并手动改标题保存（磁盘 pptx 同步 + `deck_manual` 快照入档）；Grid 页单元格网格显示/编辑保存（磁盘 xlsx B2 更新 + `grid_manual` 快照）；Pdf 页 3 页信息、预览 iframe、操作栏齐全；三页均带悬浮聊天。

**已知限制（MVP）**
- DeckCraft 为大纲级编辑（无视觉渲染；python-pptx 无法渲染幻灯片，后续可接 LibreOffice 渲染或 Univer）；GridCraft 保存时 openpyxl 会丢弃工作簿内的图表/图片对象；PdfCraft 不支持正文改写（PDF 文本层不可编辑，仅页面级操作 + AI 读取）。

## 9e. 修订 7 明细（套件入口修复 + 常规编辑能力升级）

**用户反馈的问题**：「DeckCraft / GridCraft / PdfCraft 接入完成，是否正常接入？怎么无法实现常规的编辑操作？」
排查结论：接入链路本身是通的（端点/六工具/快照/悬浮聊天），但有两层真实缺陷——① 文档中心点击 PPT/Excel/PDF 图标只跳 `/office/deck|grid|pdf`（不带 `agent`/`file`），`useSuiteDocument` 在 `filePath` 为空时提前 return，状态永远停在「加载中…」，页面既无文件列表也无新建入口；② 上一版编辑器是 MVP：Deck 只有标题/正文/备注大纲，Grid 只能改单元格值，PDF 只能按页删/转/并，确实做不了常规编辑。

**修复内容**

| 模块 | 变更 | 验证 |
| --- | --- | --- |
| 入口/文件管理 | 新增 `GET /api/office/documents?agent_id=&kind=`（按 kind 聚合 glob 列出工作区文件，过滤 `.office-history`/隐藏目录）；新增 `POST /api/office/document/new?agent_id=&path=`（按扩展名生成空白 pptx/xlsx/pdf，已存在返回 409）；`_safe_rel` 统一拒绝 `..` 与历史目录。前端无 `file` 时渲染文件选择器（新建文件名 + 已有文件列表 + 悬浮聊天），编辑器头部「打开 / 新建」可返回 | 浏览器实测：hub 点 PPT 进入选择器（列出 sample-deck.pptx），输入 `e2e-new-deck` 新建后直接打开空白演示文稿，清理删除 204 |
| DeckCraft | `deck_inspect` 增加幻灯片 `width/height` 与每页 `shapes`（id/name/kind/text/left/top/width/height）；新增 ops `set_shape_text` / `update_shape`（文本+EMU 几何）/ `add_textbox` / `delete_shape` / `move_slide`；重写 `duplicate_slide` 为真实复制形状与图片关系（原实现只克隆 `sldId` 引用同一 slide part，会得到共享同一页的“假副本”）；`_set_frame_text` 保留段落/run 格式 | pytest：形状定位改文本/几何、新增文本框、删除形状、复制+移动+独立删除、图片页复制均通过；浏览器：Deck 页画布按幻灯片比例渲染定位形状，选中标题改文本→保存→横幅「已保存到工作区」、磁盘与标题同步更新 |
| GridCraft | 新增 ops `insert_row` / `delete_row` / `add_col` / `delete_col` / `set_style`（bold/italic/align/fill/color/numberFormat）；`set_cells` 空字符串写为 None；`grid_inspect` 返回非默认样式 `styles`；前端重写为表格编辑器：公式栏、单元格选中、Enter/Tab 键盘导航、加粗/斜体/对齐/填充、追加行/插入行/删除行/追加列/删除列、工作表新建/重命名/删除、工作表切换有未保存确认 | pytest：插入/删除行、追加列、样式写入并回读；浏览器：Grid 页 B2 改为 150、加粗、保存后 API 回读 `rows[1][1]==150` 且 `styles.B2.bold==true` |
| PdfCraft | `pdf_inspect` 增加 `pageDetails`（页宽高/旋转）；新增 ops `keep_pages` / `reorder_pages` / `replace_text`（PyMuPDF：搜索文本层→redact→按原位置重写，支持中文 `china-s` 字体）/ `add_text`；前端改为页选择 chips + 旋转所选/全部、删除所选页、仅保留所选页、查找替换（所选页或全部）、合并工作区 PDF | pytest：中文/英文替换+重排、keep_pages+add_text；浏览器：选第 1 页旋转 90° 后 API 回读 rotation=90；选第 2 页「仅保留所选页」后 pages=1、页 chip 剩 1 个、横幅显示保存成功 |

**验证汇总**：`pytest tests/unit/infra/office` **16 passed**（suite_tools 11 + office_tools 5），`tests/unit/utils/test_doc_edit.py` 8 passed；`npx tsc -b --force` 无错；`BUILD_FAST=1 npx vite build` 成功；服务已按 OctopStart 计划任务重启（新路由未认证返回 401）。

**仍存在的边界**：DeckCraft 仍是形状文本框级的可视化编辑（支持位置/尺寸数值与文本，但无主题母版、形状拖拽缩放、图表/图片替换，非文本元素显示为占位框）；GridCraft 保存经 openpyxl 重写，工作簿内图表/图片会丢失；PdfCraft `replace_text` 仅对可搜索文本层有效，替换后按原字号近似重排，复杂字体/换行可能偏移。要彻底对齐 WPS/Office 仍建议后续引入 Univer（表格/幻灯片）或 LibreOffice 渲染/转换服务。

> **修订 8 注**：本节的自建编辑器前端（SuiteEditors.tsx / officeDoc.ts）已被真实 ArtCraft Web 应用取代并删除；`suite.py` / `suite_tools.py` 与 `/api/office/document*` 后端保留，用于 AI 工具直接编辑工作区文件（与真实应用共用同一文件）及 API 调用。

## 9f. 修订 8 明细（接入真实 DeckCraft / GridCraft / PdfCraft Web 应用）

**问题与纠正**：用户指出 PdfCraft 应呈现其官方开源应用界面（工具侧栏、工具栏、画布、批注面板），而不是自建的 HTML 表单式编辑器。核对确认 ArtCraft 的 DeckCraft / GridCraft / PdfCraft 与 WordCraft 同源同架构：都是 Rust/WASM 静态站点，GitHub Release 均提供 `<app>-web-<ver>.zip`（PdfCraft 0.23.2 / DeckCraft 0.20.0 / GridCraft 0.20.0），并共享 `craft-web-host` 主机桥接协议（`<app>:ready / open / save / dirty / failed`、`?host=parent`、`?author=`），以及 `window.<app>` 控制 API（DeckCraft 始终可用、PdfCraft 需 `?control`）。因此改为与 WordCraft 完全一致的接入方式。

**实现**
- **静态托管**（`src/octop/api/routers/office.py`）：通用化 `craft_web_dir(app)`，同时托管 `/wordcraft`、`/deckcraft`、`/gridcraft`、`/pdfcraft`；查找顺序 `OCTOP_<APP>_WEB_DIR` → `OCTOP_HOME/<app>-web` → 仓库 `vendor/<app>-web`；`.wasm` 返回 `application/wasm`，哈希资产长缓存、`index.html` 与 `models/` 不缓存，PdfCraft 补 `Cross-Origin-Opener-Policy: same-origin` 与 `nosniff`。
- **资源获取**（`scripts/fetch-craft-web.sh`）：通用下载脚本（`wordcraft|deckcraft|gridcraft|pdfcraft`，支持 `--bundle`）；WordCraft 委托原脚本；为 DeckCraft 额外下载 Noto Sans SC 字体（OFL）。
- **前端桥接**（`dashboard/src/components/CraftEditor.tsx`，镜像 WordCraftEditor）：同源 iframe `?host=parent&author=`，桥接 `<app>:ready/open/save/dirty/failed`；打开工作区文件用 `<app>:open`，保存消息走 `PUT /agents/{id}/workspace/binary`（同名校验 `expected_sha256`，409 冲突横幅；另存为写同级文件并更新绑定），1.5s stat 轮询在 AI/外部改动时自动重开；未保存且有外部改动时提示重新加载/保留修改；工作区文件同步注册 `office_document` 上下文，AI 的 `deck_edit_pptx / grid_edit_xlsx / pdf_edit_pdf` 与手动编辑共用同一文件。
- **DeckCraft 中文字体**：其 Web 构建不内置 CJK 字体（中文显示为方框）；桥接层在 `deckcraft:ready` 后、`deckcraft:open` 之前读取 `/deckcraft/fonts/NotoSansSC-VF.ttf`，base64 调用 `window.deckcraft.execute("font.add", {data})`，再打开演示文稿，中文正常渲染；字体为会话级，每次 iframe 挂载重新注入。
- **页面/路由**（`dashboard/src/pages/Office/CraftPages.tsx` + `routes/index.tsx`）：
  - `/office/deck|grid|pdf` 无文件参数 → 独立真实应用（DeckCraft `?blank` 空白演示、GridCraft、PdfCraft 欢迎页），右下角悬浮聊天；
  - `/office/<app>?agent=&file=` → CraftEditor 绑定工作区文件 + 悬浮聊天（与 WordCraft 一致，沿用「AI辅助编辑」跳转）；
  - 删除自建 `SuiteEditors.tsx` 与 `officeDoc.ts`；文档中心四个图标入口保持原路径。

**验证（本地实测）**
- 路由：`/deckcraft/`、`/gridcraft/`、`/pdfcraft/` 均 200 text/html；
- 浏览器：`/office/pdf` 展示官方 PdfCraft 欢迎页与工具侧栏（中文界面正常）；`/office/pdf?agent=main&file=/hint-test.pdf` 载入工作区 PDF，Ctrl+S 后 `data-craft-saved=1`（写回工作区）；`/office/grid?file=/sample-grid.xlsx` 真实 GridCraft 表格显示「项目/金额/服务器/150/预算」正常；`/office/deck?file=/sample-deck.pptx` 真实 DeckCraft 显示「画布编辑验证」（注入 Noto Sans SC 后中文不再方框），通过 `slide.new` + `file.save` 新增第 2 页并写回工作区（API 回读 count=2、标题正确）；三个页面均带悬浮聊天。
- 构建：`npx tsc -b --force` 通过、`vite build` 成功；后端 pytest 仍 16 passed。

**部署提示**：三个新 Web 构建同样不进 git（`.gitignore` 已加），服务器需将 `deckcraft-web`（含 `fonts/NotoSansSC-VF.ttf`）、`gridcraft-web`、`pdfcraft-web` 放入 `OCTOP_HOME/`（或设置对应 `OCTOP_*_WEB_DIR`）；nginx 需 `application/wasm` MIME、对 `.wasm/.js/.html` gzip，PdfCraft 的 `models/`（~12MB OCR 模型）随目录保留并允许重新验证。

**主题同步（修订 9）**：宿主 `ThemeContext` 在偏好为 `system` 时已监听 `prefers-color-scheme`，`isDark` 随系统切换；此前 admin 的浏览器账号级偏好 `theme:user:1` 存的是 `light`，导致系统深色时宿主／悬浮聊天仍为浅色而 PdfCraft 已跟随系统变深色。本次：① 将当前浏览器 admin 的账号级偏好改回 `system`（保留其 slate 调色板）；② 新增 `craftApps.applyCraftTheme / seedDeckCraftFont`，`CraftEditor` 与 `CraftPages` 独立页在 iframe 就绪后及 `isDark` 变化时把明暗推送给真实应用：DeckCraft `view.dark {on}`、PdfCraft `view.theme.dark|light`（PdfCraft iframe 加 `&control` 以获得 `window.pdfcraft`，安装延迟用重试轮询兜底）、GridCraft `view.darkMode {on}`；WordCraft 原 `ui.theme` 同步保留。实测系统深色下：宿主 `data-theme=dark`、PdfCraft 深色、DeckCraft（绑定页与独立页）`brightness=dark` 且界面深色、悬浮聊天深色；GridCraft 0.20.0 Web 构建 `view.darkMode {on:true}` 返回 `{on:true}` 且 `gridcraft.ui.dark=true` 但画布未变深（其 Web 构建自身限制，命令与状态已同步，待上游修复）。

## 9g. 修订 10 明细（中文界面 + 隐藏 Home/Discord/About + Deck/Grid 文件功能区）

**1. 语言中文化**
- **GridCraft**：`applyCraftSetup` 在应用就绪后调用 `app.language.set {language:"zh"}`（若 `gridcraft.ui.language` 不是 zh），`prepareCraftStorage` 在 iframe 挂载前预写 `gridcraft.ui.language="zh"`；界面（文件/开始/插入/绘图/页面布局/公式/数据/审阅/视图/自动化）已实测为中文，并持久化。
- **PdfCraft**：配置 `language = "auto"` 在中文系统下本就显示中文（菜单/欢迎页/工具侧栏均为中文）；主题配置由 `prepareCraftStorage` 强制写回 `theme = "system"`、`animation_effects = "system"`。
- **DeckCraft**：**限制**——0.20.0 Web 构建的 wasm 中只有语言名称列表（中文(中国)等），没有任何中文 UI 翻译资源，Preferences 中也没有界面语言选项，因此无法通过设置或命令切换中文；我们自建的 File 功能区为中文，其余 App 界面仍为英文，待上游提供本地化后再启用。

**2. 隐藏 Home / Discord / About**
- **DeckCraft**：启动时调用 `app.qat {remove:"app.home"}` 从快速访问工具栏移除 Home 按钮（每会话+轮询兜底）；原生 File 后台页（含 Home / About / Discord 社区链接）被自定义功能区拦截替换，无法再从菜单打开；菜单里不再提供 About。主界面无独立 Discord 按钮。
- **GridCraft**：在标题栏 Home 按钮位置（本地 106,2,30,30）叠加点击屏蔽遮罩（随主题配色）；原生 File 后台（开始/账户/关于等）被自定义功能区替换；菜单中不提供 Home/账户/About。
- **PdfCraft**：通过遮罩+事件拦截隐藏顶部 Home 按钮（10,4,38,34）、顶部 Discord 按钮（右锚定 116/142×34）、`帮助(H)` 菜单（隐藏含 About 的整项菜单，350,36,54×32）；独立空白页额外遮住欢迎页「加入 ArtCraft 社区」Discord 横幅（194,112 至右 16，高 156；窗口宽度不足时自动停用，避免误盖正文）；遮罩颜色按宿主明暗取 PdfCraft 实际顶栏/背景色（亮 #ffffff、暗 #26262a / #19191c），实测与背景无缝。
- **WordCraft**：沿用既有设置（隐藏 Discord/Developer/Citations/Help/About/Share 等）。

**3. DeckCraft / GridCraft 的 File 菜单改为功能区**
新增 `dashboard/src/utils/craftFileRibbon.ts`（参照 `wordcraftFileRibbon.ts`）与 `craftUiTweaks.ts`：
- 拦截 File 标签区域（本地 x 7–58、y 28–62）的指针事件，不打开原生 Backstage；同时 300ms 轮询 `uiInspect.backstage` 自检：若原生后台仍被打开（Alt+F 等），立即关闭（Deck `app.backstage {on:false}` / Grid `ui.backstage {page:""}`）并展开自定义功能区；
- 自定义功能区：顶部中文标签条（文件/开始/插入/…，点击非文件标签关闭功能区并调用 Deck `view.tab` / Grid `ui.ribbonTab` 切换）+ 分组按钮（文件操作：新建/打开/保存/另存为；文档：信息/关闭；输出：打印/导出；设置：选项），深浅主题变量自动跟随；
- 命令对应：DeckCraft 新建 `file.new {blank:true}`、打开本地文件 `file.openBytes`、保存 `file.save`、另存为 `file.saveBytes` 复制到工作区（经宿主 `__octopCraftSave` 桥接；独立页则下载）、信息 `file.info`、打印 `app.print`、导出打开原生导出对话框 `app.exportDialog`、关闭 `file.close`、选项 `app.preferences`；GridCraft 新建 `file.new`、打开本地文件 `file.open {name,base64}`、保存 `file.save`、另存为 `file.saveBytes` 复制、信息 `document.inspect`+`file.properties`、打印 `file.print`、导出 `file.exportPdf`（写回工作区 `<原名>.pdf`）、关闭 `file.close`、选项弹窗（计算模式 `formulas.calculationOptions`）。
- 启动/就绪时 `CraftEditor`/`StandaloneCraft` 都会安装 tweaks 并暴露宿主保存回调（`window.__octopCraftSave`）。

**4. 实测**
- DeckCraft（绑定 + 独立页）：QAT 中 `app.home` 已移除；点击 File 出现中文功能区（文件/开始/插入/…；新建/打开/保存/另存为/信息/关闭/打印/导出/选项），`uiInspect.backstage=null`；信息弹窗显示 sample-deck.pptx / 2 页；点击「插入」标签后 `view.tab` 切到 Insert 且功能区关闭。
- GridCraft：`ui.language=zh` 中文界面；Home 遮罩生效；点击 File 显示中文功能区、无原生后台；信息弹窗显示 sample-grid.xlsx / 预算等工作簿信息；点击「公式」标签切到 Formulas。
- PdfCraft：绑定页与独立首页中 Home、Discord、帮助(H) 均消失；独立首页社区 Discord 横幅被隐藏；深/浅色下遮罩与背景一致（独立页深色 PdfCraft 由 `theme = "system"` 驱动）。
- 构建 `tsc -b --force` 通过、`vite build` 成功；后端文件未改。

## 9h. 修订 11 明细（DeckCraft 中文重建 + PdfCraft 默认空白 PDF）

**1. DeckCraft 界面中文化（源码重建）**
- 上游现状：v0.20.0 Release 的 web 构建未嵌入任何 craft-i18n 目录（wasm 内无 fr/es 文案），且 `LANGUAGES = ["en","de","fr","es"]`；craft-i18n 的 zh-hans 目录下没有 `deckcraft.tsv`（仅 common/wordcraft/pdfcraft 等）。因此只靠设置/命令无法切中文。
- 处理：在临时目录下载 DeckCraft main（Cargo 版本 0.20.0）源码，安装 Rust 1.100.1（x86_64-pc-windows-gnu，w64devkit GCC 16 + 补空 `libgcc_eh.a`）与 trunk 0.22.2；拉取 `craft-i18n` 锁定 rev `e388c15`，在 `crates/ui-egui/src/i18n.rs` 的 `LANGUAGES` 加入 `"zh-hans"`，并生成 `locales/zh-hans/deckcraft.tsv`（660 条：201 条复用现有 zh-hans 词库［common/wordcraft 等］，459 条人工翻译），`CRAFT_I18N_DIR` 指向该目录触发 build.rs 嵌入；`trunk build --release` 产出 90MB wasm + 174KB JS，覆盖部署到 `vendor/deckcraft-web`（原 0.20.0 构建备份于 `/e/tmp/deckcraft-web-backup`，`fonts/` 保留）。
- 前端：`applyCraftSetup("deckcraft")` 在就绪后调用 `app.language {language:"zh-hans"}`（DeckCraft Web 偏好不持久化，每次挂载均设置）；`app.qat remove app.home` 保持。
- 实测：新建标签打开 `/office/deck?agent=main&file=/sample-deck.pptx`，`ui.language=zh-hans`；顶部标签（文件/主页/插入/绘制/设计/过渡/动画/幻灯片放映/录制/审阅/视图）与功能区（粘贴/剪切/复制/新建幻灯片/布局/重置/节/字体/段落/图片…）中文；自定义 File 功能区（新建/打开/保存/另存为/信息/关闭/打印/导出/选项）正常；`slide.new` + `file.save` 写回工作区成功（API 回读 3 页）。
- 已知：main 分支中晚于词库的新增文案（如 `+ New Slide` 侧栏按钮、状态栏 `Slide 1 of 2` 的 `status.slideCount` 上下文、校对语言 `English (United States)`）仍回落英文；其余核心菜单/命令已中文。构建产物不进 git，部署需携带本次 `vendor/deckcraft-web`。

**2. PdfCraft 默认新建空白 PDF / 隐藏 Home 页**
- 后端 `office.py` 新增 `/pdfcraft/blank.pdf` 与 `/pdfcraft/未命名.pdf` 两条静态路由（在动态静态路由前注册），返回 `suite_blank("pdf")` 生成的 A4 空白 PDF（`application/pdf`，no-cache），已重启验证 200。
- 前端 `CraftPages` 的 PdfCraft 独立页 iframe 改为 `?file=/pdfcraft/未命名.pdf&control`：进入 `/office/pdf` 直接打开「未命名.pdf」空白文档（1 页 A4），不再显示 PdfCraft 欢迎/Home 页（Home 按钮本身已被遮罩拦截）；移除 `welcome-discord` 欢迎横幅遮罩（不再有遮挡正文风险），仅保留 home / discord / help-menu 三个顶栏遮罩。
- 实测（新标签强刷，bundle `index.j02_wg5t.js`）：iframe src 为 `?file=%2Fpdfcraft%2F%E6%9C%AA%E5%91%BD%E5%90%8D.pdf&control`，标签显示「未命名.pdf」，页面为空白 A4；遮罩列表 `["home","discord","help-menu"]`；PdfCraft 配置 `theme="system"` 保持随系统深浅色。
- 构建：`tsc -b --force` 通过、`vite build` 成功；后端已重启。
- 修订 12 修正：遮罩颜色原先取宿主 `getDark()`（用户在外观里手动选浅色时为白色），而 PdfCraft 被强制 `theme="system"` 跟随系统深色，导致深色顶栏上出现白色方块。现 `craftUiTweaks` 对 PdfCraft 遮罩改用 `window.matchMedia("(prefers-color-scheme: dark)")` 系统值取色（暗 `#26262a`、亮 `#ffffff`，每 800ms 随系统重算），GridCraft Home 遮罩仍随宿主 `view.darkMode`；实测宿主浅色偏好 + 系统深色下三块遮罩均为 `rgb(38,38,42)`，与 PdfCraft 顶栏无缝。
- 修订 13 修正：用户反馈「系统是浅色时 PdfCraft 仍是深色」——原因是 PdfCraft 的 `theme="system"` 走自身 `prefers-color-scheme` 检测，与宿主解析出的模式不一致（宿主为浅色、浏览器/系统检测为深色）。`prepareCraftStorage(craft, isDark)` 改为在 iframe 挂载前直接把 `pdfcraft/config.toml` 的 `theme` 写为宿主解析出的 `light` 或 `dark`（首次无配置时写入 `schema_version = 1` + `[layout] theme` 最小配置，PdfCraft 已验证可正常补全 7KB 默认配置）；遮罩色恢复与宿主 `getDark()` 同源；实测宿主浅色时 PdfCraft 顶栏/侧栏均为浅色（白底）、遮罩 `rgb(255,255,255)` 无缝，空白「未命名.pdf」正常打开。

## 9i. 修订 14 明细（悬浮聊天按当前显示文件划分对话）

**需求**：每打开一个文件，悬浮聊天自动新建一个对话，输入框提示「仅操作当前显示的文件」；用户点击发送后新建对话才进入记录；对话只与当前显示/操作的文件相关；切换到另一个「未命名」文件时新建对话并操作该文件。

**实现**
- **按文件重建对话**（`FloatingChat.tsx`）：新增 `docKey` 作用域（Office 各页传入：绑定文件 `file:<路径>`，独立页兜底 `untitled:<app>`）；`scopeKey = ${selectedAgentId}:${docKey}`，变化时 `iframeGeneration+1` 强制重挂嵌入的 ChatPage iframe（src 固定为 `/chat/<agent>?embed=1&officeEmbed=1`，不再复用/持久化旧的 `octop:office-thread:<agentId>` 线程，也不再切换 src 到旧线程）。
- **发送后才进入记录**：空对话停在 `/chat/<agent>?embed=1&officeEmbed=1`，ChatPage 的 `useChatNavigation(skipPreferredRedirect)` 不跳首选会话、不请求 `POST /threads`；首次发送时 `useChatSend` 才调用 `createSession()` 创建服务端线程并导航到 `/chat/<agent>/<threadId>`，随后进入会话记录。
- **输入框提示**：`ChatInput` 新增可选 `placeholder` 属性；`officeEmbed` 在 ChatPage 内用 ref 锁存（首次带 `officeEmbed=1` 后即使 in-iframe 导航到线程 URL 仍为 true），浮动聊天中 placeholder 固定为「**仅操作当前显示的文件**」。
- **只操作当前文件**：`office_document` 仍由每次发送时的 `getActiveWordCraftDoc()` 注入（已实测发往 WebSocket 的 payload 为当前文件路径，如 `/hint-test.pdf`）；切换文件后新对话发送即携带新路径。
- **未命名独立页变为真实工作区草稿**（解决「操作未命名那个文件」无法落地的问题）：
  - `CraftPages.tsx`：`/office/deck|grid|pdf` 无文件参数且有专家时，调用 `POST /api/office/document/new` 在 `/.octop/untitled/<timestamp-rand>/未命名.{pptx,xlsx,pdf}` 创建空白文件，再以 `CraftEditor` 宿主桥接打开（PdfCraft 等不再用不可编辑的静态空白路由，改为 host=parent 绑定真实文件）；每次打开新 token/新路径 → 新作用域/新对话；创建失败则回退原独立 iframe。
  - `Office/index.tsx`：`/office/word` 同样处理，新增后端 `POST /api/office/word/new`（python-docx 生成空白 `.docx` 到 `/.octop/untitled/<token>/未命名.docx`），用 `WordCraftEditor` 宿主桥接打开。
  - 这样独立未命名文档的 `office_document` 指向真实工作区文件，AI 的 office 工具可实际读写并同步刷新编辑器。

**实测**
- 打开 `/office/pdf?agent=main&file=/hint-test.pdf`：悬浮聊天 iframe 为 `/chat/main?embed=1&officeEmbed=1`，输入框 placeholder=「仅操作当前显示的文件」，`window.__octopActiveWordCraftDoc = {path:"/hint-test.pdf"}`，服务端线程数不变（未发送不产生记录）。
- 切到 `/office/pdf?agent=main&file=/sample-pdf.pdf`：iframe 重挂为新空对话，activeDoc 更新为 `/sample-pdf.pdf`，线程数仍不变。
- 在新对话发送「你好」：服务端线程数 +1，iframe URL 变为 `/chat/main/thr_...`，placeholder 仍为「仅操作当前显示的文件」；拦截 WebSocket 验证发送 payload `office_document="/hint-test.pdf"`（当前文件）。
- 独立入口：`/office/pdf` → 草稿 `/.octop/untitled/.../未命名.pdf` + PdfCraft host 桥接空白页；`/office/deck` → `.../未命名.pptx`；`/office/grid` → `.../未命名.xlsx`；`/office/word` → `.../未命名.docx`（WordCraft 状态 ready）——均新对话 + 相同 placeholder；测试产生的线程与 `.octop/untitled` 草稿已清理。

**构建/部署**：`tsc -b --force` 通过、`vite build` 成功；后端已重启（新增 `/api/office/word/new`，未认证探测 401 证明路由存在）。

## 9j. 修订 15 明细（选区联动扩展到 GridCraft / DeckCraft / PdfCraft）

**问题**：用户在 GridCraft 中选中单元格区域后，悬浮聊天智能体收不到任何选中信息，无法针对选区操作。根因：`office_selection` 的读取器此前只在 `WordCraftEditor`（.docx）中注册（`setActiveWordCraftSelectionReader`），CraftEditor（deck/grid/pdf）从未注册，聊天发送时 `readActiveWordCraftSelection` 返回 null。

**实现**（`CraftEditor.tsx` 新增 `readSelection` 并随绑定文件注册）：
- **GridCraft**：`docInspect` 的 `selection` 是区域字符串（如 `A1:B2`，多区域 `A1:B2,D4`）→ 组装「选中区域 A1:B2（工作表「预算」）：共 4 个单元格，1 个数值，合计 150」+ `selection.stats` + `sheet.read`（首区域）输出单元格内容网格（截断 30 行 × 12 列，超出注明）。
- **DeckCraft**：`docInspect.selection` 含 `shapes`（页内形状 id）/`slide`/`slides`（浏览视图选中的页）/`text`（编辑文本时光标选区）→ 文本选区直接透传；形状选区用 `slide.inspect` 逐个取名称与文本（「已选中第 1 页的 1 个元素：- Title 1：「画布编辑验证」（所在页标题：…）」）；幻灯片选区列出页码与标题（截断 10 个）。
- **PdfCraft**：上游限制——Web 构建控制通道（`?control` 的 `window.pdfcraft`）对所有请求（ui.state/docInspect/screenshot）均 30s 超时不响应（绑定页与独立页均复现，见错误文案「a hidden tab answers when it is shown again」），且其选区绘制在 Canvas 上、不进入浏览器 DOM 选层。降级策略：读取 iframe 内浏览器 `getSelection()`（通常为空）→ 为 null；`office_document` 仍正常携带，AI 可用 pdf 工具读取/操作整份文档。待上游修复控制通道后可接入真实选区。
- **中间件提示泛化**（`middleware.py` `_selection_block`）：标题改「用户当前选中的内容」，说明表格选区是单元格区域、幻灯片选区是形状文本；写回指引按文档类型列出（docx 全文写回/office_apply_edits、pptx set_shape_text、xlsx set_cells），不再只针对 WordCraft。

**端到端实测**（拦截聊天 WebSocket 发送帧）：
- Grid：`selection.set A1:B2` → 发送「对选中的区域求和」→ payload 含 `office_document:"/sample-grid.xlsx"` 与 `office_selection.text:"选中区域 A1:B2（工作表「预算」）：共 4 个单元格，1 个数值，合计 150\n项目 | 金额\n服务器 | 150"`；
- Deck：`selection.select ids:[2]` → 发送「把选中的标题改为…」→ payload 含 `office_selection.text:"已选中第 1 页的 1 个元素：\n- Title 1：「画布编辑验证」…"`；
- Word 路径回归：WordCraftEditor 原读取器不变。
- 构建 `tsc -b --force`/`vite build` 通过；后端重启生效（middleware 为 Python 改动）；office 16 passed。

## 9k. 修订 16 明细（PDF 红框加字事故链修复）

**现象**：用户在 PdfCraft 未命名 PDF 中画了红框，让悬浮聊天智能体「在框中加入文字您好世界」。智能体折腾了很久（VBScript 手写 PDF、反复恢复快照），最终把「您好，世界」写在了页面左上角而非红框内，且编辑器弹「文件已被 AI 修改」冲突横幅。

**读史还原的三层根因**
1. **红框从未进入文件**：红框是用户在 PdfCraft 画布上画的批注，从未 Ctrl+S 保存——它只存在于编辑器内存。AI 通过 `pdf_read_pdf` 读到的磁盘文件是空白页（无批注信息），自然不知道框在哪；PdfCraft Web 控制通道不响应（修订 15 已记录），选区/批注也无法实时读取。所以 AI 只能按默认坐标把字写在左上角。
2. **`pdf_read_pdf` 乱码误导**：内置 `add_text` 用 PyMuPDF 非内嵌 `china-s` 字体写中文——**渲染与 PyMuPDF 提取都正确**（本次渲染图验证），但 `pdf_inspect` 的文本提取优先走 anydoc，anydoc 对非内嵌 CJK CID 字体提取出乱码（`` `¨Y}ÿ… ``）。智能体每次写完用 `pdf_read_pdf` 复读都看到乱码，误判「add_text 中文必乱码」，于是走了手写 PDF 的弯路，最后把整份文件替换为自己的生成品。
3. **编辑器冲突横幅**：用户画布有未保存的红框，AI 写文件后 stat 轮询发现 sha 变化，弹出「文件已被 AI 或其他窗口修改；当前有未保存的修改，重新加载会丢弃它们」。用户未重载，画布仍是「红框无文字」；若此时在 PdfCraft 保存，反而会用画布版本覆盖掉 AI 写入的文字。

**修复**
- `suite.py` 新增 `_cjk_fontfile()`（msyh.ttc / simsun.ttc / simhei / Deng / WQY / vendor Noto Sans SC 依次探测并缓存）；`add_text` 与 `replace_text` 对非 ASCII 文本改用 `_insert_cjk_text`：**内嵌真实字体**（`fontfile=` + 自定义别名），写完 `document.subset_fonts()` 尽量子集化（需 fontTools，缺失则跳过）；找不到字体文件时退回 `china-s`。内嵌字体在所有查看器（含 PdfCraft wasm）可渲染，anydoc/pymupdf 提取均正确。
- `pdf_inspect` 文本提取改为 **PyMuPDF 优先**（按页 get_text 拼接），空文本（扫描件）才回退 anydoc，再回退 pypdf——`pdf_read_pdf` 不再产生「写对了却读成乱码」的误导。
- `pdf_inspect` 的 `pageDetails` 每页新增 `annotations`（rect/type/color/contents，上限 50 条）：用户在 PdfCraft 把框画好**保存**后，智能体即可从批注里拿到框的坐标与颜色，在其内 `add_text` 精确落字。

**验证**
- 单元测试新增 `test_pdf_add_text_chinese_embedded_and_inspect`（中文 add_text 后 `pdf_inspect` 文本含「您好，世界」、文件为内嵌字体子集大小）与 `test_pdf_inspect_lists_annotations`（Square 批注 rect/contents 列出）；office 套件 **18 passed**。
- 端到端（API 实测）：空白未命名 PDF → `add_text "您好，世界"` → `pdf_inspect` 文本正确返回「您好，世界」。
- 渲染回归：PyMuPDF pixmap 渲染确认中文字形正确。
- 后端已重启生效。

**用户侧正确姿势（红框加字）**：① 在 PdfCraft 画红框 → **Ctrl+S 保存**（框进入文件）；② 对悬浮聊天说「在红框里加上『××』」——智能体从 `pdf_read_pdf` 的 annotations 里读到框坐标，用 `add_text` 把字放进框内（内嵌字体，保存后重新加载即可见）；③ 若画布有未保存修改时 AI 改了文件，横幅二选一：重载（丢弃画布改动，取 AI 版本）或保留（之后 PdfCraft 保存会覆盖 AI 版本）。

**用户侧正确姿势（红框加字）**：① 在 PdfCraft 画红框 → **Ctrl+S 保存**（框进入文件）；② 对悬浮聊天说「在红框里加上『××』」——智能体从 `pdf_read_pdf` 的 annotations 里读到框坐标，用 `add_text` 把字放进框内（内嵌字体，保存后重新加载即可见）；③ 若画布有未保存修改时 AI 改了文件，横幅二选一：重载（丢弃画布改动，取 AI 版本）或保留（之后 PdfCraft 保存会覆盖 AI 版本）。

## 9l. 修订 17 明细（PdfCraft 手输中文修复 + 唯一字体别名）

**1. PdfCraft 手输中文显示为 `?`**
用户用 PdfCraft 自带的「编辑 PDF → 加文本」输入中文时，PdfCraft Web 构建将其存为**非内嵌的 `Heiti` 字体引用**（UniGB-UTF16-H，无字体程序），并弹警告「字体无法显示『你』（U+4F60），在所有阅读器中显示为 ?」。字符本身保留在文件里（`pdf_read_pdf` 能读到），但 PdfCraft 等不含 Heiti 字体的渲染器画不出字形。
修复：`pdf_apply` 新增 **`{"op": "fix_fonts"}`**——扫描每页文本 span，凡字体属于非内嵌 CJK 集（Heiti / STSong-Light / SimSun / MSung 等），按原 bbox/字号 redact 后用内嵌字体（`_cjk_fontfile()`，微软雅黑优先）重写；成功后自动子集化。`pdf_edit_pdf` 工具描述同步声明该操作。已对用户文件（mxvor86r 的「世界」span）执行。

**2. 同文档多次插入的字形丢失**
实战中发现：同一文档先 `add_text "你好"`（内嵌、子集化），再对同一 `fontname` 别名二次插入「世界」时，新字形落在已子集化的字体对象上 → 渲染为 □□、提取为 `\x00`。修复：`_insert_cjk_text` 每次调用生成**唯一别名**（`octop-cjk-<random>`），每次插入携带完整字体文件、由 `subset_fonts` 统一收缩。回归测试（同文档两次中文 add_text、断言无 `\x00`）通过，office 套件 **19 passed**。

**3. 实战修复记录**
用户文件 `/.octop/untitled/mxvor86r-keusqg/未命名.pdf`（两个红框批注 + 「你好」+ 损坏的「世界」）：redact 全部文本 span → 在右侧红框中心以 18pt 内嵌字体重写「你好世界」→ 渲染图确认框内文字完整、提取正确。期间悬浮聊天智能体也在操作同一文件（已能经批注定位框体）；其写入将被 `base_sha256` 乐观锁拦下、重读后发现任务已完成——多端并发保护按设计工作。

## 9m. 修订 18 明细（为什么不用 MCP 调 PdfCraft 命令 + add_text_in_annot 一步落字）

**用户问题**：「写入两个字搞这么复杂，不能直接用 MCP 调用 PdfCraft 中的相关命令吗？」

**结论：现在不能，且未来也不该依赖它。**
1. **PdfCraft 的 MCP 服务只在桌面版提供**（desktop `--control` / MCP server）；本项目托管的是 GitHub Release 的 **Web 构建（静态 WASM）**，没有 MCP 端点。
2. Web 构建的等价物是 `?control` 开启的 `window.pdfcraft` 页面 API（`request/execute/docInspect/uiInspect/screenshot`）——但它**只存在于用户浏览器标签页里**。悬浮聊天的智能体运行在**服务端**，与服务端之间只有 `craft-web-host` 的文件桥接消息（`<app>:ready/open/save/dirty/failed`），没有任何「服务端 → 浏览器内应用」的调用通道；即使通道可达，也无从触达。实测该控制通道在 iframe 绑定与独立页两种模式下对所有方法（ui.state/docInspect/screenshot）均 30s 超时（上游问题，错误文案「a hidden tab answers when it is shown again」），修订 15 已记录。
3. 因此可靠的路径就是**直接编辑工作区文件**（PyMuPDF）+ 编辑器 stat 轮询自动刷新——这正是 WordCraft 模式；本线程实际只用了 6 次调用（pdf_read_pdf ×2、pdf_edit_pdf ×1、execute ×3），与事故线程的 47 块已不可同日而语。

**进一步降低复杂度：新增 `add_text_in_annot` 一步式操作**（`suite.py`）：`{"op": "add_text_in_annot", "text": "你好", "annot_type": "Square", "color": [r,g,b], "nth": 1, "page": 1, "font_size": 可选}`——后端定位匹配的批注框，按内嵌 CJK 字体测宽、**自动居中落字**（字号自适应框体，cap 72pt），调用方不再需要读坐标、算基线、挑原点。`pdf_edit_pdf` 工具描述已声明该操作为「填充用户所画框」的首选。单元测试断言插入文本 bbox 落在批注 rect 内；office 套件 **20 passed**；后端已重启。

**未来若要真正驱动 PdfCraft 自身命令**（在用户打开的编辑器里就地打字/选区），需要上游在 `craft-web-host` 协议中新增服务端可达的消息类型（或由宿主前端代理 `window.pdfcraft` 调用并经 postMessage 转发）——已超出本轮范围，记录为后续增强方向。

## 9. 已发现并修复（修订 2 补记）

以下两个缺陷在清单初版之后由用户实测发现，已随 `1f218f88` 修复并验证：

| 缺陷 | 根因 | 修复 |
| --- | --- | --- |
| 深色模式下悬浮聊天图标与文字看不清 | 外层容器写了不存在的变量 `var(--fn-text, #111827)`（主题表只有 `--fn-text-primary`），兜底深色文字落在深色背景上 | 改为 `var(--fn-text-primary, #111827)` |
| 浅色模式下悬浮聊天仍显示深色 | 悬浮聊天是同源 iframe（`/chat/<id>?embed=1`），有独立的 `ThemeProvider`，只在自身加载时读一次主题；父页面切换主题后无任何通知 | 建立双向握手：iframe 挂载后发 `octop:embed-ready`；宿主在 iframe 加载/收到 ready/主题（mode/palette/customColor）变化时发 `octop:appearance-sync`；`ThemeContext` 收到消息后重读当前用户偏好并刷新 CSS 变量与 Ant Design 主题 |

追溯结论：两个问题均源自 `3fb499cb`（悬浮聊天嵌入原聊天页）的初始实现，非后续多格式工具（`f6b3a368`）或文档改动引入。已实测：浅色/深色切换时面板、标题栏、iframe 输入框三处颜色即时同步，无需刷新页面。
