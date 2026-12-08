---
name: litcli
description: 用 litcli 与用户的学术资料互操作——检索、读取、导出引文、读全文、新增/修改。覆盖本机 Zotero、arXiv、Crossref/OpenAlex、知网中文题录、豆瓣图书与开放获取语料（DOAJ / Europe PMC / DOAB / Zenodo / Sci-Hub / Z-Library）。当用户提到"我的文献/论文库/引用/参考文献/PDF/图书/书目"时使用。
---

# litcli 学术互操作（Zotero / arXiv / OA 语料）

命令行工具 `litcli`，后端无关：领域模型统一为 `AcademicItem`，Zotero 本地库可读可写，其余后端只读。

本技能是纯 markdown，不绑定某个 agent：出现 SKILL.md 目录树的地方按原样放；只吃全局上下文的，把它整篇并入上下文文件即可。

## 一条检索怎么走

1. **先看用户自己的库**：`litcli search "关键词" --backend zotero`（不带 `--backend` 时是全部来源一起搜，本机库只是其中之一）。
2. **库里没有才外扩**：`litcli search "关键词"` 默认就跨全部已配置来源 + 免 key 的 OA 语料聚合（去重/合并，`extra["sources"]` 标来源），或用 `--backend arxiv|crossref|openalex|doaj|europepmc|doab|zenodo|semanticscholar` 指定开放源；中文文献用 `--backend cnki`，中文图书用 `--backend douban`。
3. **收敛**：`--type article` 降噪，`--title/--author/--year/--container` 字段级过滤，`--sort cited` 按被引降序。结果只是候选，**引用前核对题名/作者/年份**，不要把摘要当结论。
4. **顺藤摸瓜**：`refs`（回溯奠基）／`citing`（前向跟进）／`related`（语义邻居）——走引文图谱，按 openalex → semanticscholar → opencitations → crossref → europepmc 依次问（`refs`/`related` 会把其余源接着问完、去重后补到上限，`citing` 只取第一个答案），被限流会明说 `[skipped]` 换下一个。
5. **落盘**：要入库走 `data add`（先查重、经确认）；只要引文走 `export --format csljson`（喂 `pandoc --citeproc`）；要全文走 `fetch <doi|arXiv id>`（默认落盘，stdout 只有路径；要正文且合法源拿不到时加 `--scihub`）。
6. **拿不到就说拿不到**：每条结论必须落到可追溯的条目（DOI / 来源 / key），不编造题录。

## 命令面（`litcli` 在 PATH；源码检出内用 `./bin/litcli`）

不写 `--backend` 时搜全部来源（含免 key 的 OA 语料）；`--backend` 收窄到单个，key 也可自带来源前缀
（`openalex/W123`、`zotero/AB12`）——有前缀按前缀路由，`--backend` 仍优先；`--all` 与 `--backend` 互斥，
聚合会去重/合并/排序并在 `extra["sources"]` 标来源。
命令按意图分族：`search`/`fetch`/`export` 只读，`data` 写库（须决策）。

| 任务 | 命令 | 读写 |
|---|---|---|
| 检索候选 | `litcli search "关键词" [--all] [--limit N] [--type article] [--title ..] [--author ..] [--year ..] [--container ..] [--sort cited]` | 只读 |
| 参考文献(回溯) | `litcli refs <key> [--limit N] [--backend openalex\|semanticscholar\|opencitations\|crossref\|europepmc]` 该文所引文献,按被引降序(奠基在前);按 openalex → semanticscholar → opencitations → crossref → europepmc 逐个问,其余源会接着补到 `--limit`(去重);被限流就 `[skipped]` 换下一个;`--backend` 钉死一个源、不再补 | 只读 |
| 引用该文(前向) | `litcli citing <key> [--limit N] [--backend openalex\|semanticscholar\|opencitations\|europepmc]` 引用该文的文献,按被引降序(跟进在前);顺序同上,crossref 只存参考文献、不答前向;只取第一个答上的源(引文索引重叠太高) | 只读 |
| 语义相关 | `litcli related <key> [--limit N] [--backend openalex\|semanticscholar]` OpenAlex `related_works` / S2 推荐的邻居;该文无邻居列表时退回标题实词检索(`extra["related_via"]=keyword`);不支持的只读后端 `[skipped]` 退出码 2 | 只读 |
| 单条全字段 | `litcli data get <key> [--format table\|json\|csl]`（默认 `table`） | 只读 |
| 导出引文 | `litcli export <key> [--format csljson\|bibtex\|ris\|text]`（arXiv key 如 `arxiv/1806.09180` 在 `--backend openalex\|crossref` 下归一为 DOI；csljson/bibtex 含期刊名/卷/页/出版社） | 只读 |
| 定位全文 | `litcli fetch <doi\|arXiv id\|出版社文章 URL/PII> [--out DIR] [--no-download] [--scihub]`（旧写法 `fetch fulltext <doi>` 仍认；URL 形态覆盖 ScienceDirect / Wiley / Springer / Cambridge / AIP / ACM / APS / IOP / Taylor & Francis / AIAA / IEEE） 本地→OA→对应出版社订阅副本（按 DOI 前缀自动试，凭机构订阅；金 OA 免配置）默认落盘；加 `--scihub` 才兜底公开副本(会标注) | 只读 |
| **新增(元信息)** | `litcli data add --title "..." --creator "家族, 名字" --year 2002 [--doi ...] [--collection KEY ...]`；加 `--to <key>` 则并入已有（补空字段、加缺作者、并集集合） | **写库** |
| **新增(从 PDF)** | `litcli data add --pdf <file>` 抽启发式候选→展示→**交互确认(y/N)**→写；`--yes` 跳过确认 | **写库** |
| 修改 | `litcli data set <key> --title "..." [--year ...] [--creator "家族, 名字" ...] [--collection KEY ...]`（`--collection ""` 清空归属） | **写库** |
| 删除 | `litcli data del <key>` | **写库** |
| 挂全文附件 | `litcli data attach <key> <本地路径\|URL>` | **写库** |
| 集合 | `litcli data collection create <名字> [--parent KEY]` 建 · `rename <key> <新名>` 改名 · `del <key>` 删除（进回收站，条目不删）（均**写库**）· `data tree` 层级显示全部（只读） | — |
| 罗列某集合条目 | `litcli data members <集合key> [--no-recursive]` 默认递归全部子集合 | 只读 |
| 列后端 | `litcli backends list`（能力）· `litcli backends status`（授权/可达） | 只读 |
| 库结构 | `litcli analyze tree` 集合树带子树条目数；收尾列空叶/跨根多挂/无集合条目 | 只读 |
| 库排序 | `litcli analyze items <集合> [--seed K\|DOI]... [--effort 档]` 按证据轴排序 | 只读 |
| 库重复 | `litcli analyze dupes` 同 DOI 或同题+首作者的疑似重复 | 只读 |
| 库标签 | `litcli analyze tags [--all-tags]` 标签频次 | 只读 |
| 快照 | `litcli analyze cache [--drop\|--rebuild]` 看/删/重建快照 | 只读 |
| 库外引 | `litcli analyze citations <集合> [--effort 档]` 带 DOI 条目的被引回声 | 只读 |
| 课题调查 | `litcli survey new "课题" [--seed DOI …] [--year A-B] [--type T] [--container 刊名] [--effort 档]` 建项目并打印项目名；种子与约束落 `project.toml`，不给 `--seed` 则先检索取前 3 条 | **建项目** |
| 课题续跑 | `litcli survey run <项目> [--effort 档] [--format jsonl\|md]` 沿引文图谱一跳一跳收网，每跳落检查点；stdout 是 JSONL 事件（`--format md` 换成按跳的表格），加到目标即续跑同一条命令 | 写 corpus |
| 课题状态 | `litcli survey status <项目>` 一行 JSON：课题/状态/地板/种子及其题目覆盖/跳数/准入数/最后停因（连同留下的未展开数 `last_stop_frontier` 与最好证据 `last_stop_evidence`）/剩余额度；`--why` 换成文本审计视图（种子逐颗标 weak、最后一跳的候选按证据从高到低带理由，`admit`/`expand`/`refuse` 三态） | 只读 |
| 课题停止 | `litcli survey stop <项目>` 写 `$.stop`，循环在下一个跳边界收尾；已停再停退 0 | 只读 |
| 订阅会话 | `litcli browser login <站点>` 在弹出的窗口里机构登录一次（默认就用你自己 Chrome 的 profile，登录态本就在里头；浏览器跨命令复用，之后无需搬 cookie）；`litcli browser status` 看各站是 signed in / signed out / gated / no answer（`gated` 是等挑战页自己过完、再导航一次后的结论，报出来就是真过不去）；`litcli browser stop` 结束会话（接在你浏览器上的、以及我们拉起的有窗口的那只都留着，只关我们拉起的无头实例） | 只读 |
| 失败明细 | `litcli --verbose <命令>`：检索里哪个来源、什么原因失败（默认静默，只写 stderr） | 只读 |
| 追踪 | `litcli --debug <命令>`：请求/状态/耗时/重试到 stderr，排查后端为何失败 | 只读 |
| 装浏览器 | `litcli backends install-browser`（二进制安装包不带 Chromium；知网/豆瓣首次使用前跑一次）；装完用 `backends install-browser --check` 自检能否启动 | 下载 |
| 中文题录检索 | `litcli search --backend cnki "关键词"` 知网公开题录（需 Playwright + 可见浏览器；只取题录不抓全文） | 只读 |
| 豆瓣图书检索 | `litcli search --backend douban "书词"` 候选书单，`litcli data get --backend douban <subject-id>` 补全 ISBN/出版社/版次/页数（需 `install.sh --with-douban`；默认无头，只取公开书目元数据） | 只读 |
| 开放获取检索 | `litcli search --backend doaj\|europepmc\|doab\|zenodo "词"` 只搜开放授权语料（OA 期刊 / 生物医学+OA 全文 / OA 图书 / 开放数据集与软件）；免 key | 只读 |
| 图书定位/下载 | `litcli fetch --book "书名\|ISBN" [--backend zlibrary\|doab\|openlibrary] [--limit N] [--pick N]` 候选→选定→补全书目（ISBN/出版社/版次/页数）→落盘。默认 Z-Library（影子图书馆，匿名每日下载有配额）；`--backend doab` 走 OA 书源；`--backend openlibrary` 仅书目 | 只读 |
| **首次写库授权** | `litcli backends authorize zotero` 弹框批准后写回 config | 写配置 |
| shell 补全 | `litcli completions <bash\|zsh\|fish>` 打印自包含补全脚本（`eval "$(litcli completions bash)"` 后 `litcli <TAB>` 补子命令/参数/取值/文件路径；补全时不起 `litcli` 子进程） | 只读 |

## 后端

机制、闸形态、会话与失效特征、键形状见 [docs/backends/README.md](docs/backends/README.md)（一份一个后端）。

- `zotero_local`：本机条目 key，唯一的写后端；写前先 `litcli backends authorize zotero` 一次。
- `arxiv`：`arxiv/<id>`（存 key 去掉版本后缀）；按 IP 限速，配 `[backends.arxiv].mailto` 可降概率。
- `crossref`：DOI；只答 `refs`。
- `openalex`：DOI 或裸 W-id；图谱三轴全答，免 key 日额度按出口 IP（配 `[backends.openalex].api_key`）。
- `openlibrary`：OL id，仅书目。
- `uspto`：专利号，需 `[backends.uspto].api_key`。
- `cnki`：检索词或结果 URL；可见浏览器，人工过滑块与登录。
- `douban`：subject id；默认无头，图书以 ISBN 为身份键。
- `scihub`：DOI；公开副本，`--scihub` 才介入。
- `zlibrary`：book hash；公开副本，`fetch --book` 用，匿名有配额。
- `doaj`：DOI；开放期刊论文。
- `europepmc`：DOI / PMC / PMID；生物医学题录与 OA JATS 全文。
- `doab`：handle；开放图书。
- `zenodo`：记录 id 或 `10.5281/zenodo.<id>`；开放数据集/软件/预印本文件。
- `semanticscholar`：DOI 或 paperId；语义邻居兜底。
- `opencitations`：DOI；只答 `refs`/`citing`，无题录。
- `sciencedirect`：DOI / PII / 文章 URL；机构订阅副本，需 cookie+UA 或 `[browser]`。
- `wiley`：DOI / 文章 URL；同上，另可配 `tdm_token`。
- `springer`：DOI / 文章 URL；无 Cloudflare，付费 PDF 才要会话。
- `cambridge`：DOI / 条目 URL；CC-OA 匿名可下，其余要会话。
- `aip`：DOI / 文章 URL；Cloudflare 挑战，几乎必须会话。
- `acm`：DOI / 文章 URL；Cloudflare 挑战，需会话。
- `aps`：DOI / 文章 URL；同上。
- `iop`：DOI / 文章 URL；同上。
- `tandf`：DOI / 文章 URL；同上。
- `aiaa`：DOI / 文章 URL；同上。
- `ieee`：DOI / 文章 URL；WAF 挑战，需会话。

## 课题调查（survey）

一个课题是一个可 grep、可 diff 的目录（`project.toml` / `seen.jsonl` / `trace.jsonl` / `corpus/`）；停止条件、种子与拒绝理由的机制见 [docs/survey.md](docs/survey.md)。

- 档位决定走多宽：`--effort low|medium|high|max`（默认 medium）；对应前沿/跳 4/8/16/24、准入/跳 2/5/8/12、邻居/条 10/20/30/50、连续无准入 2/3/4/6 跳即停、最长 6/20/50/120 跳。
- `new` 建项目；`run` 沿引文图谱逐跳收网，中断后同一条命令续跑；`status` / `stop` 看状态与收尾。
- 停止是正常收尾（`saturated` / `budget` / `max_hops` / `stopped` / `interrupted`），一个项目同时只允许一个 `run`。
- `run` 退出码：`0` 至少落下一份副本、`1` 一份都没落下、`2` 出错或已在跑、`130`/`143` 第二下中止；`--format md` 被打断也照常输出已经走过的那几跳。

## 库分析（analyze）

整库或子树的只读报告，不写库。`--effort` 是外源请求上限；尾行交代覆盖面，`citations` 的数只覆盖带 DOI 的行，未补外源的行最高 `edge`。详见 [docs/analyze.md](docs/analyze.md)。

## 环境事实

- Zotero 10 本机运行于 `localhost:23119`，本地 API 免 key（`users/0` 别名→真实库）；写请求头工具已自动处理。
- Better BibTeX 未装：引文走 `export --format csljson` 喂 `pandoc --citeproc`，不依赖 BBT。
- 读 PDF 全文需系统 `pdftotext`。除 zotero 外都是只读后端，`data` 写操作一律报 `[skipped]`（退出码 2）；想确认能力看 `litcli backends list`。
- 不想搬 cookie 就用共享浏览器会话（`[browser].enabled = true`，默认关闭）：`litcli browser login <站点>` 登录一次，机制与 profile 规则见 [docs/browser-session.md](docs/browser-session.md)。
- arXiv 连发会 429（已退避）；OpenAlex 报 `Insufficient budget` 是免 key 日额度按出口 IP 耗尽（UTC 零点重置，退避无用），解法是 `[backends.openalex] api_key`。

## 注意

- `data add` 返回新 key。
- `data add` 写前过 `should_import` 查重/半残门：同 DOI/题已存在、或缺标题/缺作者且缺年份 → 拒绝；`--to <已有 key>` 并入或 `--force` 另建。
- `data add --pdf` 是**启发式**候选，写前会交互确认（y/N）请核对；非交互/脚本用 `--yes` 跳过确认。勿盲目入库。
- **检索失败默认静默**：单个来源挂了不提（`--verbose` 才逐条说明）；全部来源都失败会明说并退出码 2。因此退出码 0 且「没结果」要先想「是不是全挂了」，怀疑时补 `--verbose` 重跑。`fetch`/`data`/`export`/`refs`/`citing`/`related` 出错一律明说。`fetch` 的退出码另分三档：`0` 拿到文件、`1` 没有全文、`2` 出错——`1` 不是错误，别当故障重试。
- **CNKI 只取公开题录、不抓全文**：知网无开放 API；`search --backend cnki` 需先 `./install.sh --with-cnki` 装 Playwright + Chromium，弹**可见浏览器**，请你手动过滑块验证码 + 登录知网（校外账号）一次（独立 profile，之后复用）。遇验证码交给人工，脚本不绕过。
- **豆瓣只取公开书目元数据、不绕过反爬**：`search --backend douban` 需 `install.sh --with-douban`，但**默认无头**（搜索页 SSR 直接给书卡 JSON）；仅被风控时手动在可见浏览器处理。
- **开放获取源只给公开 OA 记录**：DOAJ / DOAB / Europe PMC / Zenodo 均免 key、开放授权；`fetch` 在合法链里用 Europe PMC（JATS XML 文本，存 `.xml`）与 Zenodo（开放文件），Unpaywall 只给落地页时退到链末并标 `HTML`。
- **被 403 不等于你的 IP 被封**：`europepmc.org` 在 Cloudflare managed challenge/Turnstile 后面（故走 EBI 的 REST）；DOAB 的 `/rest` 对无 JS 客户端 403（故走 Atom feed），但详情页是可解的工作量证明。这类站点都无需换网络/代理。
- **出版社副本不是 OA 授权**：ScienceDirect / Wiley / Springer / Cambridge / AIP / ACM / APS / IOP / Taylor & Francis / AIAA / IEEE 取的是机构已订阅全文（输出标 `entitled`），单 DOI、低频；未配会话时它们报的是各自的闸，链继续往下。
- **Sci-Hub / Z-Library 给的是公开副本（非 OA 授权）**：用前过站点工作量证明（litcli 本地 `hashlib` 解、不绕过），单 DOI/单本、低频；Z-Library 匿名每日下载有配额，可配 `email`/`password` 登录放宽。
