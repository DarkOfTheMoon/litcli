# 上下文减负（文档分层 · 测试并表 · 代码去重）

日期：2026-11-28 · 状态：待批准

## 意图与为什么

litcli 经过二十多轮快速开发，代码、测试、文档都在只增不减地长。今天一个 agent 进这个仓，
**还没开始干活就被 13 043 tokens 的 AGENTS.md 压住**；要加一个出版社后端，得读 8 157 tokens 的架构段
加 22 921 tokens 的同族源码与测试，合计约 31 000 tokens；改一条标题清洗规则，`grep _text` 返回 86 条，
要人工甄别哪一份才是真的。

膨胀不是均匀的，也不是"东西都还有用"。它是三件事叠出来的：

- **同一事实写 4–6 遍**。ScienceDirect 的取件形态同时存在于 `AGENTS.md` 的后端表行、`README.md` 与
  `README.en.md` 的后端表、`skills/litcli/SKILL.md`、`config.example.toml` 的 `[backends.sciencedirect]` 段与
  `sciencedirect.py` 模块 docstring。改一处要逐一找齐，最长的那份还在每会话强制加载的文件里。
- **模板复制**。五个 gated 出版社的测试是同一份骨架抄五遍（springer 与 wiley 之间 32 个同名用例），
  338 例 / 2 277 行守 1 796 行源码；而同类六家早已由 `tests/test_gated_sites.py` 的 `Site` 表
  压成 69 例 / 640 行。
- **文件只长不拆**。`commands/survey.py` 1 250 行（`run_loop` 单函数 316 行）、`browser_broker.py`
  1 205 行、`commands/parser.py` 单函数 169 行；`scoring.py` 反向 import 命令层。

目标：让 agent 干同样的活，阅读量降一个量级，且不丢站点踩坑事实、不改 CLI 契约。

## 目标

- 每会话强制加载的 `AGENTS.md`：15 826 tokens → ≤ 3 000 tokens。
- `README.md` ≤ 18 000 B、`README.en.md` ≤ 20 000 B（现 31 293 / 32 686；这两份按字节计，其余按 token）。
- 任一源码文件 ≤ 6 000 tokens、任一测试文件 ≤ 8 000 tokens（cl100k 实测）。开工前的超限件是源码
  `commands/survey.py` 15 135、`browser_broker.py` 11 719、`browser.py` 6 707、`commands/fetch.py` 6 470
  四处（都在第四节拆）；测试 `test_survey_run.py` 16 581、`test_browser_broker.py` 12 899、
  `test_cli_helpers.py` 12 181、`test_browser.py` 9 118，四者按被拆的源码镜像切开。拆分过半时的实测
  （survey 与 fetch 已拆完，broker 两半已出去）：`browser_broker.py` 4 800、`browser.py` 3 651、
  `test_browser_broker.py` 5 131、`test_cli_helpers.py` 5 399、`test_browser.py` 3 607——后者已在上限内，
  收尾时仍按共享会话／导航／下载切开。两个汇总件例外并给**放宽**上限：`tests/test_gated_sites.py` ≤ 10 500、
  `litcli/backends/_gated.py` ≤ 8 000（现 9 984 / 3 855，二者正是并表的落点，"不拆"的裁决优先于上限）。
- 新增的 `docs/backends/*` 每份 ≤ 1 500 tokens（一份一个后端，天然小）。
- 加一个 gated 后端的一次阅读量：≈ 31 000 tokens → ≤ 10 000。
- 改一个 gated 后端的调试阅读量：≈ 3 097 行 → ≤ 2 100 行。
- 去重后代码净减约 1 000 行，测试删 87 例 / 约 310 行；补偿空洞至多 60 行（见三·补），净额不少于 −250 行。

## 非目标

- 不改 CLI 契约，唯一例外是删掉 `fetch --download` 这个 0.1 遗留的空转旗标（见四·8）。
- 不删后端、不合并 `_entitled.py` 与 `_gated.py`（合并会把 `_gated` 推到 ~750 行，整读成本反升）。
- 不重构被判定"有真机制"的模块（见「不许动」）。
- 不发版、不动版本号。

## 反目标（做成了也算失败）

- 事实搬家后成为孤儿：新文档无人引用，或在 README 之外又长出一份全量副本。
- 为了少几行把站点踩坑事实压成一句话，下次改站点得重新踩。
- 删测试删掉了某站独有机制（TDM、PII、三种页面探测、`sim-inst-token`），只剩一条 happy path。
- 一次改两处，用"结果没变"当验证。

## 约束

- 全部改动只落在 `/home/zhanghuijie/Projects/Scholar/litcli-review` 副本；推送时机由用户定，
  隔壁会话正在推同名 origin 仓。
- 全量 `unittest`（约 1 800 例，计数不是闸）、`ruff check litcli tests`、源码覆盖率（基线 88.74%）三者只许持平或更好。
- **计数口径**：tiktoken `cl100k_base`，由 `scripts/context_cost.py` 统一出数，人手不另算。本文所有 token 数同口径。
  受约束的对象只有 `litcli/`、`tests/`、`AGENTS.md`、`README.md`、`README.en.md`、`skills/litcli/SKILL.md`、
  `config.example.toml`、`docs/backends/*`、`docs/browser-session.md`、`docs/survey.md`。
  `docs/superpowers/**` 不受约束、也不出英文副本（那是历史与设计件，中文单份）。
- **覆盖率测法**：`coverage run --branch --include='litcli/*' -m unittest discover -s tests` 后
  `coverage report`，与 `scripts/coverage_baseline.txt`（随第一批提交入库，逐文件数）对照；每批改完由本会话跑一次。
  并表若删掉某分支的唯一覆盖，补一条断言，不放行。
- `.py` 内文本英文；文档中文，`README`/`docs` 英文副本成对（`AGENTS.md` 提到"四处同改"的约定照办）。
- `tests/test_docs.py`、`tests/test_skill_commands.py` 钉住的命令与后端清单必须继续绿。

## 方案（已选 A + C 局部）

三个真选项：

- **A. 外移 + 单一源**：事实从强制加载的文件移进按需文件，一个事实只留一处，靠测试防漂。
- **B. 纯删**：只删重复段落与重复测试，不动结构。改动最小，但 `AGENTS.md` 仍是单文件巨型，下一轮开发照样长回 44 KB。
- **C. 拆包为主**：`survey`、`browser` 各自成子包。结构最干净，牵动 import 与 15+ 测试文件，回归面最大。

选 **A 打底、C 只用于 `survey` 与 `browser_broker` 两族的内部拆文件（连同镜像它们的测试）、B 作附带清理**：
A 解决根因，C 解决两个已到 1 200 行的具体文件与其超限测试，B 顺手带走 9 处死符号。
测试按用户裁决只删逐字重复，每站保留差异断言。

## 设计

### 一、事实分层（一个事实一处）

| 层 | 位置 | 写什么 | 谁读 |
|---|---|---|---|
| 1 索引 | `AGENTS.md` 一张表 | 后端 → 模块 / 基类 / 闸形态 / 能力，一行一条 | 每会话 |
| 2 机制 | `docs/backends/<名>.md`（+ `.en.md`） | 闸类型、cookie+UA 成对、失效特征、合法降级、键形状；一个后端一份 | 改某后端前按名读 |
| 3 本文件 | 模块 docstring（已有 4–28 行/个） | 为什么这个文件是这样 | 改这个文件时 |

一个后端一份而不是单文件：27 个后端合写一份必定越过 6 000 tokens，按名拆分才能只读要改的那份。
每份第一行是机器可读的标记行，判定不靠散文措辞：

```
Gate: cf | waf | anubis | altcha | ddos-guard | browser | none
Key: <该后端 normalize_key 真正产出的形态>
```

`Gate` 的取值沿用代码里的词（`GATE_KIND` 就是 `cf` / `waf`——它声明在 `_entitled.EntitledBackend`，只有
`ieee` 覆写成 `waf`，`_gated` 只是读它；`_GATE_NAMES` 同词），不另造
`cloudflare` / `turnstile` 这类近义写。判定两头钉死：`GatedBackend` 子类的 `Gate` 必须**等于**该类的
`GATE_KIND`；其余后端取值必须在闭集内，且没有闸的必须写 `none`——这样"恒真"与"漏写"能分开。
`Key` 对 `GatedBackend` 子类必须与其 `KEY_FORMS`/`KEY_PREFIX` 一致，其余非空即可。
`docs/backends/README.md` 是索引表（后端 → Gate → Key → 能力），按注册表顺序由
`scripts/docs_index.py --write` 生成、测试比对。

`README` 的后端表压成三列（后端 / 能力 / 授权），"取什么"列并入对应 `docs/backends/<名>.md`；
反爬与浏览器内部机制从 `README` 移进 `docs/backends/` 与 `docs/browser-session.md`；
`SKILL.md` 与 `config.example.toml` 各压到一行/一个键名 + 指针。加后端指引整体移进
`docs/contributing.md` 并写成完整五步（选基类 → 实现 → `_PUBLISHER_SPECS` 或 `_OPTIONAL_BACKENDS` 注册 →
四份清单 → `docs/backends/<名>.md` 加一份），`AGENTS.md` 只留指针；"订阅出版社继承 `_entitled`"这个已过时的
说法一并改掉。

新增文档共四对：`docs/backends/**`（逐后端）+ `README` 索引、`docs/browser-session.md`、
`docs/survey.md`、`docs/contributing.md`（把 `AGENTS.md` 里"怎么改这个仓"的流程段落整体移出，
`AGENTS.md` 只留索引指针）。

`AGENTS.md` 另补 `survey` 与 `browser` 两节的开发侧描述（现在两子系统 4 233 行、24.5% 代码，
在 `AGENTS.md` 里零覆盖，只在已落地的 plan 里），各 ≤10 行，细节指向 `docs/survey.md` 与
`docs/browser-session.md`。

`AGENTS.md` 的后端表行名用**注册表键**（`zotero_local`），不用配置名（`zotero`）；基类列比对
`__bases__[0]` 精确相等，不用"存在于 MRO"。27 行表约 400 tokens，3 000 的预算里剩下约 2 600 装其余内容，
这是预期——索引本来就该是表。

### 二、防漂（测试代替散文）

新增 `tests/test_agents_docs.py`：

1. `AGENTS.md` 表格每一行都能在 `config._registry()` 里找到，且基类列 == 该类的 `__bases__[0].__name__`；
   注册表里每个后端也有对应行（双向）。
2. `docs/backends/<名>.md` 与注册表一一对应且存在；首行 `Gate:` 取值在闭集内，次行 `Key:` 非空；
   `docs/backends/README.md` 的索引行数 == 注册表条目数。
3. 每个后端模块模块级 docstring ≥3 行。
4. `tests/test_docs.py` 加三条：两份 README 的**各级标题条数相等**（不比较文本，中英本就不同）；
   README 与 `docs/` 内每个 `.md` 链接都有 `.en.md` 孪生（双向）；两份 README 的 token 上限。

标题用条数而非文本相等，是因为双语标题天然不同文；条数能抓"删了一节没删另一边"，这是真会发生的漂移。

`scripts/context_cost.py` 出数并支持 `--check`（超预算即非零退出），且**在 `tests/test_docs.py` 里被调一次**——
只当手工验收的话，下一轮开发照样长回去。`--check` 的预算表内置在脚本里，改预算要改脚本、走审查。

### 三、测试并表

五家 gated 出版社并入 `tests/test_gated_sites.py` 的表，删 89 例（AST 函数体哈希只认出 87 例逐字相同，
其余 2 例是近重复，按逐站清单同样处理）：

- 前置：五家先作为 `SITES` 行加进去，并因此先改四类泛化用例——`test_the_seed_hosts_are_the_exact_site_hosts`
  （现在断言单一 seed_host，要改成逐站）、URL→DOI 归一、挑战文案、`SiteHostTest` 的集合断言；
- 先给 `Site` 加 `modern_url` 字段，并把 12 条断言补进对应的既有表测试；
- 再按清单逐例删，每站只留 C 段差异断言（aip 旧域与三级兜底、cambridge 产品 id 与短页、
  sciencedirect PII 与 JSON-LD、wiley TDM 整段、springer 三种页面与 `sim-inst-token`）；
- 验收按 aip 61→34、cambridge 67→40、sciencedirect 73→65、springer 71→58、wiley 66→52 逐文件核对，
  五者之差合计 89，与上面的删除数一致；`test_gated_sites.py` 只增不减（它接手这些断言）。
- sciencedirect 搬键断言时必须用 `s.page_url`（PII），不是 `s.doi`，否则是假绿。

族内重复按 B 段抽助手（6 个同体探针合一、续尾测试参数化、fulltext 5 对转发并表、broker 端口前奏抽
`_launch`、survey 的 trace 重置抽方法、404/5xx 提 mixin），约 207 行，断言一条不减。
`tests/test_browser_fetch.py::test_an_answer_in_place_is_not_waited_out_to_the_cap` 补 patch
`_REDIRECT_GRACE = 0`（姊妹用例早已这么做），单条 33 秒降到约 1 秒，曾占全套 39% 墙钟。

批序：探针与畸形 key 合并（机械、零风险）→ aip → cambridge → sciencedirect → springer → wiley → 其余助手抽取。
每批删完先跑 `tests.test_gated_sites`，再跑被删文件并对用例数。

### 三·补　覆盖空洞（限额 60 行）

只补「文档写成主路、实际零覆盖」的，不补环境分支：

- `commands/export.py::cmd_export`（13.2%，全函数零执行，而 `AGENTS.md` 把 `export --format csljson`
  写成正统路径）：4 种 format × 单/多 key。
- `__main__.py` 的模块入口：冻结包正是 `python -m litcli` 启动，零覆盖。
- `commands/data.py::render_tree`：纯函数，三级嵌套 / 断环 / 空集合。

`data set`/`data attach`、`diagnostics` 三条错误分支、`playwright.py` 环境分支**本轮不补**，留在后续。
超出 60 行的部分一律砍掉，不为覆盖率把测试重新堆起来。

### 四、代码

顺序固定，互为前提的同一提交：

1. 死符号 9 处（`alive_elsewhere`、`_combine_authors`、`_pos`、`item_to_csl`、
   `_ZOTERO_RESPONSE_FIELDS`、`cache.clear`、8 处 `is_open_access` 死再导出）。`_boolean_flag` 不是死符号，
   它保留但改为读 `spec["booleans"]`（今天写死的字面集合），于是旗标由 `build_spec` 内省，删一个
   `store_true` 动作即可让它从三个 shell 一并消失。
2. 12 个重复辅助函数归口到 `backends/_parse.py`（`_text`、`_unescaped_when_safe`、`_as_list`、`_pages`、
   `metas`（`_cf_gate`，`_parse` 以 `_metas` 引入）、`_record_doi`、`_creators_from_ld`、`_dc_fields`、
   `_ld_record`（原分散的 `_json_ld`）、`_first`（原嵌套 `first()`）、
   `doi_from`、`_pdf_link`），`_gated` 再导出这一组，臂侧照旧经 `_gated` 取。`_pages` 不是纯搬：两份副本会
   `strip` 参数且以 `first or single` 兜底，`_gated` 版以 `single or first` 兜底——第三参数在 `_fields` 是
   `citation_pages`、在 `_ld_fields` 是 `pagination`，都是站点印好的整段页码，该压过孤单的首页，故取
   `single or first`；副本多出的 `strip` 一并带上（meta 值自带页面空白）。
   **归口只在 `_parse`**：`_entitled._refusal_reason` 与 `_cf_gate` 的调用点
   一并改到对应函数，但 `_cf_gate` 的 meta 正则本体原样不动（它是"不许动"项，搬的是调用不是正则）。
   随之 `OpenAccessMarkerTest` 必须从"模块级再导出"改走实例方法，这条列入同批。
3. 删 11 份 `_on_*` 与 7 个配置 arm 的 4 个纯转发（基类已由类属性驱动；`normalize_key` 保留，
   `publishers.py` 里按模块名取 `normalize_key` 的调用点仍走它）。
4. 三个 `get`/`get_attachment` 抽钩子（页面获取、PDF URL 选取），方法体各缩到 5–8 行。
5. `search.py` 的 248 行排序域移 `litcli/ranking.py`，解掉 `scoring.py` 对命令层的反向 import；
   `search.py` 留再导出。
6. `survey.py`：先拆 `run_loop` 四块成模块函数，再按子命令拆成 `survey/` 包。
   `browser_broker.py`：进程侧与客户端侧分别拆到 `browser_proc` / `browser_client` 两路（`serve` 是
   `Broker` 的方法，没有可抽的模块级服务体，留在原处）；
   `browser_broker` 留 `Broker`、`serve`、`main` 与异常聚合，`serve` 里会话文件的写入位置不动。
   `browser.py` 同批拆成 `browser_nav` / `browser_fetch`，
   `browser.py` 留 `Session` 与配置入口。附带：`parser.py` 按子命令拆、`fetch.py` 拆 `probe` / `emit`。
   **测试随拆**：`test_survey_run.py` 跟着 `survey/` 的模块边界切、`test_browser_broker.py` 跟着 broker
   的切法切、`test_cli_helpers.py` 的 655 行 `FetchFulltextTest` 拆成 fetch/emit/probe 三份、
   `test_browser.py` 按 SharedSession / 导航 / 下载切。源码与对应测试同一提交。
7. 过抽象两项：`cli.main` 里的五条 `if args.cmd == …` 链并成一张 `cmd → (派发表, 子命令属性名)`
   表（四张现有子表保持不动）；`normalize_key` 的 `tag=` 由 `KEY_PREFIX` 内省，只在显式传入时才覆盖。
8. 删 `fetch --download`（0.1 遗留，`parser.py` 里注册为 `store_true`，`fetch.py` 只读 `args.no_download`，
   读一次都没读）。`--download` 曾靠 `argparse.SUPPRESS` 藏在帮助外，删它**不减少任何可见帮助**。
   六处必须同改：`parser.py` 的动作、`tests/test_fetch_verbs.py::test_the_old_verb_and_flag_is_rejected`
   （改断言"现在会被拒"）、`README.md` 与 `README.en.md` 的"旧旗标仍接受"括注、`zlibrary.py` docstring 里的
   `fetch book --download`。`completions.py` 不用改：旗标由 `build_spec` 内省，删动作即从三个 shell 消失。
   用户已有脚本若写了 `--download` 会变成 argparse 报错，故 `README` 改写时要写成"0.6 起不再接受"。

拆分三防：`oldmod.xxx` 访问处必须留再导出；`_page.py` 只许 import `models` 与 `_gated` 纯函数；
每切一刀单独跑该族测试。

### 五、历史件

两篇 plan 100% 已落地（survey 26 提交、broker 7 提交）、134 个未勾选框、API 已过时 →
移入 `docs/superpowers/archive/`，文件头加"已完成，接口以代码为准"。两份 spec 状态改"已实现"，
并照代码改掉 8 处失效事实（`openalex 唯一来源`、`threshold`、`openalex_cap`、`pdf()`、共用 profile、
`pages[0]`、验收条数 18→20、写死的 job 临时路径）。

## 验收

1. `scripts/context_cost.py --check` 全绿（含被 `test_docs` 调用的那次）；`AGENTS.md ≤ 3 000 tokens`、
   两份 README ≤ 上限、源码 ≤ 6 000 / 测试 ≤ 8 000 / 汇总件 ≤ 各自上限。
2. `AGENTS.md` 表格 == 注册表（逐行比对）；`docs/backends/` 文件集 == 注册表。
3. 全量测试绿、例数按每站清单精确下降、源码覆盖率 ≥ 88.74%、`ruff` 干净。
4. dogfood：按用户路径跑 `./bin/litcli --help`、`search`、`fetch --help`、`browser status`，
   确认命令面未变；按开发者路径照新版 `AGENTS.md` 的加后端五步走一遍（可只做到"写出文件"）。
5. 失败路径：`context_cost.py --check` 人为超限一次应红；`test_agents_docs` 删掉表格一行应红。

## 已知风险

- subTest 失败信息只到站点名，不再有专属用例名；定位要靠 diff。
- `run_loop` 拆块触碰 `struck` / `stop` 的短路顺序；`browser_broker` 拆分触碰端口公告竞态。
- 覆盖率是唯一能发现"并表时漏断言"的守卫，若某站专属断言被误删，覆盖率不一定降，需要 C 段清单逐条对；
  且只看"全绿"不足以证明删对了数量，必须逐文件核对例数。
- sciencedirect 的 `s.doi` 是 DOI、`page_url` 带 PII，搬键断言写错会假绿。
- 新增约 60 个文档（27 后端 × 2 语 + 索引 + 3 对），若无人引用即成孤儿——靠第二节的双向链接测试兜住；
  一个后端多写一份文档也是新增的维护面，故每份限 1 500 tokens。
- 拆分期间旧模块的再导出若漏，`oldmod.xxx` 访问处会炸 `AttributeError`；每切一刀立刻跑该族测试。

## 不许动

`transport.Session`、`_cf_gate` 的 meta 正则与挑战页 marker、`extract_pdf_url`
的相关卡片判定、`browser_broker` 的 `_pid_alive`/`_running_on`/`_launch_detached`/`_await_port`、
`completions` 的 bash/zsh 模板、`aggregate` 的身份合并语义、survey 的 `decide`/`rank`/`scoring` 五轴、
`fulltext._default_resolvers` 链序、`browser.Session._retrying/_navigate_warm/_settle`、
`models.to_csl`/`from_csl`、`paths.safe_filename`；`_gated.py` 不拆。

## 留给实现者

- `docs/backends/<名>.md` 的文件名用注册表键还是配置名（如 `zotero_local.md` 还是 `zotero.md`）由实现者定，
  二者一一对应即可（配置名更贴用户、注册表键更贴代码）；但必须与 `AGENTS.md` 表、索引表用同一套名字。
- 旧**动词** `fulltext` / `book` 留着：`book` 是真分支，`fulltext` 虽也空转（`_LEGACY_VERBS` 里映射成
  `""`），但删掉它之后 `fetch fulltext 10.1/x` 会**静默**去找 "fulltext 10.1/x" 而不是报错；`--download`
  删掉则是 argparse 当场报 unrecognized，失败是响的。这是两者区别对待的理由，不是惯性。
- 版本号用 0.6 还是下一个实际版本，发版时以 `_version.py` 为准。
- 实施顺序中 1–5 的提交切分由实现者定，但相同前提的两步必须同一提交。
