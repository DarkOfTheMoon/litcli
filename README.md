# litcli — 学术文献的检索、引文与全文 CLI

[简体中文](README.md) · [English](README.en.md)

一条文献在一个模型里跨来源读写：Zotero、arXiv、Crossref、OpenAlex、知网、豆瓣与 OA 语料。
给**你和你的 agent** 用：检索、读全文、导引文（可喂 `pandoc --citeproc`）、写回你自己的库。

- **不需要 Better BibTeX**：`export --format csljson` 直接产生 CSL JSON，`pandoc --citeproc` 能读。
- **不需要 zotero.org 账号**：走 Zotero 10 的本地 API（`localhost:23119`），写库一次授权即可。
- **没有 Zotero 也能用**：`--backend crossref` 等公网源单独就能检索、取全文、导引文。
- **不绕过验证码**：人机验证由本地 `hashlib` 做题或交你手点，公开副本会明确标注“非 OA 授权”。

## 60 秒上手（不需要 Zotero）

```bash
python3 -m venv .venv && . .venv/bin/activate              # 或用你已有的环境
pip install .                                             # Debian/Ubuntu 的 PEP 668 环境改用 ./install.sh
litcli search "graph neural network" --limit 5       # 第一列 `来源/key` 可直接喂下一条
litcli data get 10.1038/s41598-024-80509-9 --backend crossref --format json
litcli export 10.1038/s41598-024-80509-9 --backend crossref --format csljson
litcli fetch 10.1038/s41598-024-80509-9
```

`search` 默认搜全部来源，`--backend` 收窄到单个；`--format json` 一行一条，空结果打印 `[]`。
表格在 key 后标来源性质：`[oa]` 开放获取授权、`[entitled]` 机构订阅、`[public]` 公开副本（非 OA 授权）、
`[local]` 你自己的库；JSON 里是对应的 `access` 字段。`[public]` 行还会在 stderr 注明那是 Sci-Hub / Z-Library 副本。
`fetch` 默认写到当前目录（`--out DIR` 另指），stdout 只有路径、失败原因走 stderr，退出码 `0` 拿到 / `1` 没有 / `2` 出错。

## 安装

**推荐：装二进制，不需要 Python，也不需要下载源码。** 发布页提供安装器（附 `SHA256SUMS`）：

```bash
# Linux：自解压安装器，装到 ~/.local/opt/litcli-<版本>，链接到 ~/.local/bin/litcli
sh litcli-<版本>-linux-x86_64.run            # 加 --with-browser 顺带下载知网/豆瓣用的 Chromium
sh litcli-<版本>-linux-x86_64.run --uninstall
```

Windows 下载 `litcli-<版本>-windows-x86_64-setup.exe` 双击安装（按用户装到
`%LOCALAPPDATA%\Programs\litcli`，无需管理员）；安装向导里的"下载 Chromium"是勾选项。

安装器里没有 `.py` 源码，目标机不需要装 Python。Chromium 不随包（约 150 MB），用到知网 / 豆瓣时再装：

```bash
litcli backends install-browser        # 安装后再跑，或在安装器里勾选
litcli backends install-browser --check  # 自检：无头启动一次并报版本
```

浏览器落在 Playwright 自己的缓存（`~/.cache/ms-playwright` / `%LOCALAPPDATA%\ms-playwright`），升级会继续复用，卸载也不删。

**从源码装**（要改代码、或要跑测试时）：

```bash
pip install .                        # 装进当前环境（venv / 任意 Python 3.15+）
./install.sh                         # PEP 668 环境：--user 快照到 ~/.local，不动系统包
export PATH="$HOME/.local/bin:$PATH"  # 若 ~/.local/bin 还不在 PATH（写进 shell 启动文件可持久）
litcli backends                      # 自测：列出已配置后端及能力
```

`install.sh` 装的是源码副本快照，生产期间改仓库不波及已装版本；开发时在仓库内用 `./bin/litcli`，
两者互不影响。PDF 文本抽取依赖 `pdftotext`（poppler-utils），缺失时返回空文本。CNKI / 豆瓣另需
`./install.sh --with-cnki`（或 `--with-douban`）装浏览器依赖。

升级就是重跑 `./install.sh`（覆盖快照）；卸载用 `pip uninstall --break-system-packages litcli`
（PEP 668 机器同样要；venv 里不用）并删 `~/.config/litcli` 与 `~/.local/share/litcli`。

**Windows（源码）**：`install.sh` 与补全脚本是 POSIX 的，改用 `py -m venv .venv` 后 `.\\.venv\\Scripts\\Activate.ps1`
与 `pip install .`；仓库内调试用 `bin\\litcli.cmd`。PDF 预览需把 poppler 的 `pdftotext.exe` 放进 PATH；
补全只有 bash/zsh/fish（PowerShell 下可在 Git Bash 里生成）。配置落在 `%APPDATA%\\litcli\\config.toml`。

数据都留在本机：引文写进你自己的 Zotero 库，其余只有对外 API 请求。
`install.sh` 还会把 `skills/litcli/SKILL.md` 分发给探测到的 agent（Claude Code / Codex / Cursor / Gemini），
并留一份中立副本在 `~/.local/share/litcli/skill/`；`--no-skills` / `--skills-only` / `--skills <名单>` 控制分发。

## 命令

`--backend` 收窄到单个来源（不写就是搜全部已配置来源 + 免 key 的 OA 语料）；key 也可以自带来源前缀
（`openalex/W123`、`zotero/AB12`），有前缀时按前缀路由、`--backend` 仍然优先；`--all` 与 `--backend` 互斥。
聚合会去重合并（同一作品跨来源并成一条，DOI/ISBN 优先）并在 `extra["sources"]` 标注来源，表格第一列就是 `来源/key`。
退出码：`0` 成功（含无结果）；`2` 出错或后端不支持；`fetch` 另用 `1` 表示「没有全文」。

检索是向外扇出：**单个来源失败默认不提**，`--verbose`（`LITCLI_VERBOSE=1`）才逐条说明来源与原因；全部来源都失败时即使不加开关也会明说并以 `2` 退出。
其余需要确定结果的命令失败一律明说。元数据读取缓存一天（`~/.cache/litcli/cache`，只存成功的元数据读取；`--no-cache` 关闭），
检索最多 4 路并发、整轮 45 秒上限；
`search` 等只读，`data` 写库。

**检索与引文图谱**

| 命令 | 说明 |
|---|---|
| `litcli search "X" [--all] [--backend B] [--type T] [--limit N] [--no-cite]` | 检索候选（`--format table\|json\|csl`）；`--no-cite` 不在表格里附行内引文；字段过滤与排序见下节 |
| `litcli refs <key>` / `citing <key>` / `related <key>`（均可 `--limit N`、`--sort cited`、`--format table\|json\|csl`） | 参考文献（回溯奠基）／引用该文的文献（前向跟进）／语义邻居；按 openalex → semanticscholar → opencitations → crossref → europepmc 依次问；`refs` 与 `related` 会把其余能答的源接着问完、按身份去重补到 `--limit`（`citing` 只取第一个答案），被限流就明说 `[skipped]` 换下一个，`--backend` 或 `源/` 前缀钉死一个源、不再补；该文没有邻居列表时退回按标题实词检索并标注 |
| `litcli data get <key> [--format table\|json\|csl]` | 单条全字段 |
| `litcli export <key>... [--format csljson\|bibtex\|ris\|text] [--no-cite]` | 导出引文；`csljson` 可喂 `pandoc --citeproc`；`--no-cite` 只对 `text` 生效。arXiv key 仅在 `--backend openalex\|crossref` 下归一为 DOI |
| `litcli fetch <DOI 或出版社文章 URL> [--out DIR] [--no-download] [--lines N] [--email ADDR] [--scihub]`（旧动词 `fetch fulltext <doi>` 仍接受；`--download` 及其唯一缩写 `--down` 自 0.6 起被移除——下载是默认行为，`--no-download` 打印链接） | 保存全文：本地库 → Unpaywall → OpenAlex → Europe PMC → Zenodo → 各出版社订阅副本（按其 DOI 前缀自动尝试，见后端文档）→ 落地页；`--lines` 顺带预览正文前 N 行，`--email` 作为 Unpaywall/OpenAlex 礼貌池的联系邮箱 |
| `litcli fetch --book "书名\|ISBN" [--backend zlibrary\|doab\|openlibrary] [--limit N] [--pick N]` | 图书候选 → 选定补全书目 → 保存文件（ISBN 自动走此路径）；`--limit` 候选条数、`--pick` 选第几条 |

**写库**（默认 Zotero；只读后端会报 `[skipped]` 并以退出码 2 结束）

| 命令 | 说明 |
|---|---|
| `litcli backends authorize zotero` | 一次性授权写库 key（本地弹框批准后写回配置） |
| `litcli data add --title "..." --creator "家族, 名字" [--year ..] [--doi ..] [--type ..] [--url ..] [--abstract ..] [--collection KEY ..] [--to KEY] [--force]` | 摄入元信息；写前过查重 / 半残门（`--force` 跳过）。`--to` 改为并入已有条目：只补它的空字段、追加缺的作者、并集集合 |
| `litcli data add --pdf <file> [--yes]` / `--csl <file>` | 从 PDF 首页启发式抽候选（交互确认 y/N 后写库，`--yes` 跳过）或从 CSL JSON 摄入 |
| `litcli data set <key> --title ..`（另有 `--abstract/--doi/--url/--year/--creator/--collection`；`--collection ""` 清空归属） · `data del <key>` · `data attach <key> <路径\|URL>` | 改 / 删 / 挂全文 |
| `litcli data collection create <名字> [--parent KEY]` · `rename <key> <新名>` · `del <key>` | 建集合（可挂父集合）、改名、删除（进回收站） |

**诊断**

| 命令 | 说明 |
|---|---|
| `litcli backends list` · `backends status` | 已配置后端与能力 / 授权与可达状态 |
| `litcli completions <bash\|zsh\|fish>` | 打印自包含补全脚本；`eval "$(...)"` 后按 TAB 补全 |
| `litcli backends install-browser [--check] [--dry-run] [--with-deps]` | 下载浏览器；`--check` 无头启动验证、`--dry-run` 只显示下载源、`--with-deps` 顺带 apt 装系统库 |
| `litcli data members <集合key> [--no-recursive] [--limit N] [--format table\|json]` | 罗列集合条目（默认递归子集合，`--no-recursive` 只看本层；`--format json` 一行一条记录） |
| `litcli --version` | 打印版本并退出 |
| `litcli --no-cache <命令>` | 跳过响应缓存（`LITCLI_NO_CACHE=1` 同样生效） |
| `litcli --verbose <命令>` | 失败来源的逐条说明（`LITCLI_VERBOSE=1` 同样生效），只写 stderr |
| `litcli --debug <命令>` | 把请求、状态、耗时、限速等待与重试写到 stderr（`LITCLI_DEBUG=1` 同样生效）；异常另印调用栈，stdout 不受影响 |

`data tree` 罗列集合树；`--year` 等过滤的映射见下节。

### 课题调查（survey）

把「围绕一个课题收文献」做成长跑项目：`survey new` 建项目（种子、年份窗口、证据地板、档位落 `project.toml`；开局全偏题会复查一次），`survey run` 沿引文图谱一跳一跳收网，收到的东西落 `corpus/`、每一步落 `trace.jsonl` 供续跑与审查。结构与停因见 [docs/survey.md](docs/survey.md)。

| 命令 | 说明 |
|---|---|
| `litcli survey new "<课题>" [--seed DOI|题名]... [--year A-B] [--type T] [--container 刊名] [--floor 0..1] [--effort 档]` | 建项目，只打印项目名；不给 `--seed` 先取前 3 条检索结果当种子，全偏题时以 2 退出并列出候选（可经 `--seed` 回传） |
| `litcli survey run <项目> [--effort 档] [--format jsonl\|md]` | 从最后一个检查点继续；stdout 是 JSONL 事件，`--format md` 换成按跳的表格 |
| `litcli survey status <项目> [--why]` | 一行 JSON 状态（地板、停因、额度等） |
| `litcli survey stop <项目>` | 写 `$.stop`，循环在下一个跳边界收尾 |

档位决定走多宽，不决定收多少条——热的题一直走到额度或饱和，冷的题几跳没动静就自己停（被上限挤掉但过地板的条目留在前沿、不进集合）：

| 档 | 前沿/跳 | 准入/跳 | 邻居/条 | 连续无准入即停 | openalex 上限 | arxiv 上限 | 每出版社 | 最长跳 |
|---|---|---|---|---|---|---|---|---|
| low | 4 | 2 | refs 10 / citing 10 / related 5 | 2 | 40 | 10 | 2 | 6 |
| medium | 8 | 5 | 20 / 20 / 10 | 3 | 200 | 40 | 6 | 20 |
| high | 16 | 8 | 30 / 30 / 15 | 4 | 600 | 100 | 15 | 50 |
| max | 24 | 12 | 50 / 50 / 25 | 6 | 1500 | 200 | 30 | 120 |

额度按请求计：命中缓存不扣、重试照扣。同一项目同时只允许一个 `run`（存在 `$.lock` 即退 2），续跑用同一条命令。收尾时一份正文都没落下才退 1；被第二下 Ctrl-C/SIGTERM 中止退 130/143，状态落 `stopped`。

### 过滤条件在各后端的映射

后端没有对应字段时，尽量折进自由查询词，否则忽略。

- **crossref** → `query.title` / `query.author` / `query.container-title` / `filter=from-pub-date,until-pub-date`
- **openalex** → `filter=title.search:` / `raw_author_name.search:` / `publication_year:`；`container` 折进自由查询
- **arxiv** → `ti:` / `au:` / `submittedDate:[…]`，用 ` AND ` 拼 `search_query`
- **zotero** → 全部折进单个 `q`（`qmode=everything` 全字段命中）

`cited_by_count` 取 openalex / crossref 的对应字段，table 显示 `[cited N via 来源]`（数不一致时标 `(sources disagree)`）。
标题下有一行 160 字摘要片段。默认按相关度排序（`--sort cited` 改被引降序）；同义词按一个词计（单复数、复合词、缩写、别名）；
字段过滤除映射给后端，还会在本地再判一次，后端忽略时记录不漏出。

## 后端与授权边界

默认启用 Zotero、arXiv、Crossref、OpenAlex。其余随时可用单次 `--backend` 直接指定（不必写配置）。
免 key 的 OA 语料（`doaj`/`europepmc`/`doab`/`zenodo`）**无需配置就参与** `--all` 聚合与 `fetch` 默认链；
只有想在配置里调整它们、或让其它后端（如 `uspto`、`cnki`、`douban`）进入聚合，才需要写 `config.toml`。

每个后端的门槛、会话形态与键形状见 [docs/backends/](docs/backends/README.md)。

| 后端 | 能力 | 授权 |
|---|---|---|
| `zotero`（注册表键 `zotero_local`） | 读 / 写 / 附件 | 你的本机库 |
| `arxiv` · `crossref` · `openalex` | 读 | 开放，免 key |
| `doaj` · `europepmc` · `doab` · `zenodo` | 读 | 开放获取（OA），免 key |
| `semanticscholar` · `opencitations` | 读 | 开放，免 key |
| `openlibrary` · `uspto` | 读 | 开放（uspto 需免费 key） |
| `cnki` | 读 | 知网网页 |
| `douban` | 读 | 豆瓣网页 |
| `sciencedirect` · `wiley` | 读 | 订阅内容，凭你的机构授权（不是 OA）；即使 OA 也要会话 |
| `springer` · `cambridge` | 读 | 同上；金 OA / CC 许可条目免配置，也不用会话 |
| `aip` · `acm` · `aps` · `iop` · `tandf` · `aiaa` · `ieee` | 读 | 同上；即使 OA 也要会话 |
| `scihub` | 读 | 公开副本（非 OA 授权），加 `--scihub` 才兜底；只按 DOI |
| `zlibrary` | 读 | 公开副本（非 OA 授权） |

订阅出版社只取你机构已订阅或 OA 的正文，单 DOI、低频；被 403 不等于你的 IP 被封。

**不想搬 cookie 就走浏览器会话**：装好 Chrome，配置 `[browser].enabled = true`（默认 false，不配则 `fetch` 不建会话，
`browser login` / `status` 只在自己那次运行里临时开），再 `litcli browser login sciencedirect`（站点名见 `litcli browser status`），
在弹出的窗口里机构登录一次。**默认用你自己 Chrome 的 profile**（`[browser].profile` 留空或写 `user`）：登录态本来就在里头，
`login` 只负责把站点开出来；之后 `fetch` 对这些出版社的取全文也走同一个 profile，凭据不离开浏览器、过期也会自己续。
`profile = "dedicated"` 换成本工具的专用目录（登录态独立于你的 Chrome）；升级后的迁移、`browser stop`、租约与取页行为见
[docs/browser-session.md](docs/browser-session.md)。

## 配置

`~/.config/litcli/config.toml`（Windows 为 `%APPDATA%\litcli\config.toml`；`$LITCLI_CONFIG` 可另指）；
没有配置时用内置默认（Zotero + arXiv + Crossref + OpenAlex）。文件里列出的后端默认全部启用，要临时关掉某段
又留着字段就写 `enabled = false`（连免 key 的 OA 语料也适用）。完整字段见 [`config.example.toml`](config.example.toml)。

```toml
[backends.zotero]
type = "zotero_local"
base = "http://localhost:23119/api"     # 写库 key 由 `litcli backends authorize zotero` 自动写入

[network]
# proxy = "http://127.0.0.1:7890"       # 校园 / VPN；默认读 HTTP_PROXY / HTTPS_PROXY
```

## 已知限制

- 写库未授权时报 `HTTP 401`（退出码 2），不会污染库；先跑 `backends authorize zotero`。
- 专利检索要有 USPTO 免费 key：免 key 的公开源里专利记录趋近于 0。
- Europe PMC 的 OA 全文是**文本（JATS XML）不是排版 PDF**；Unpaywall 只给落地页时退到链末并输出 `HTML` 提示浏览器打开。
- Sci-Hub 只按 DOI 解析，不能关键词检索；Z-Library 匿名下载有每日配额，可在配置里填 `email`/`password` 放宽。
- 二进制安装器不含 Chromium：知网 / 豆瓣要先 `litcli backends install-browser`，否则报错并给出该命令。
- `api_key`、zlibrary 凭据与出版社 `cookie` / `cookie_file` 都是明文：`backends authorize` 会把配置 chmod 0600，手填的与导出的 cookies.txt 不会；Windows 上 chmod 只等于只读位，真正的隔离来自 `%APPDATA%` 的 ACL。
- arXiv 在受限沙箱里可能返回 406；`--all` 会跳过失败的后端继续。

## 架构

领域层（纯函数优先）→ 传输层 → 后端层（读写能力由 `capabilities` 标注）→ 配置层 → CLI 编排层。
`litcli/` 的 `cli.py` 只做入口，命令在 `commands/`、来源在 `backends/`；`tests/` 全离线，`skills/litcli/` 是技能源。
详见 [`AGENTS.md`](AGENTS.md)，新加后端也照它来。

## 开发与发布

```bash
python3 -m pip install -e '.[dev]'      # 维护工具：build + 固定版 ruff + pyinstaller（运行时不装）
python3 -m unittest discover -s tests   # 全量离线测试
ruff check litcli tests                 # 规则集固定在 pyproject.toml
scripts/release.sh --check              # 发布门禁
```

`release.sh` 先自检 `ruff` 与 `build`（缺了直接给上面那条安装命令）；`--binary` 发版另需 [GitHub CLI](https://cli.github.com)（`gh`）取另一平台安装器。
CI 跑在 GitHub 镜像仓（`DarkOfTheMoon/litcli`）；Gitee 是发布主仓，发布后由 `scripts/verify_release.sh vX.Y.Z` 复验产物。变更见 [`CHANGELOG.md`](CHANGELOG.md)。
