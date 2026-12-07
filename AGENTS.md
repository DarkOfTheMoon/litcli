# AGENTS.md

litcli 是本机学术库与多来源检索的统一入口：把一条文献在各后端的读写归一化（本机 Zotero 可写，其余只读），
覆盖检索、引文图谱、全文与导出。本文件是索引；跑命令、提交、加后端、发版见
[`docs/contributing.md`](docs/contributing.md)，逐后端的闸、键与机制见
[`docs/backends/README.md`](docs/backends/README.md)。

## 分层

- **领域层** `litcli/models.py`、`citation.py`、`pdf.py`、`metadata.py`、`ranking.py`：`AcademicItem` 归一化模型与
  CSL/BibTeX 互转、引文渲染、PDF 抽文本、离线元数据启发式、问题相关性打分；纯函数优先。
- **聚合层** `litcli/aggregate.py`：跨源去重/合并/排序，身份键 DOI > ISBN > 归一标题 + 首作者（纯函数）。
- **传输层** `litcli/transport.py`：`[network].proxy`、`client()`、cookie `Session`、`HttpError`。
- **后端层** `litcli/backends/`：`base.Backend` + `capabilities`（`read`/`write`/`attachment`）、
  `GraphSource` 三轴；`http.py` 是网络基类，写操作只在本机 Zotero。见下表。
- **路径层** `litcli/paths.py`：平台配置目录与安全落盘名；新落盘路径一律走这里，别在命令里手拼。
- **配置层** `litcli/config.py`：`config.toml` 读取、内置默认、`_registry()` 后端注册表。
- **CLI 编排层** `litcli/cli.py` 入口 + `litcli/commands/` 分族命令（`search/graph/data/export/fetch/
  survey/analyze/diagnostics`）。

## 后端表

`Gate` 是访问闸，`Capability` 是 `capabilities`；机制、键形状与合规说明见同名文档
`docs/backends/<名>.md`。行名用注册表键。

| Backend | Module | Base | Gate | Capability |
|---|---|---|---|---|
| `zotero_local` | `zotero_local` | `HttpBackend` | none | attachment,read,write |
| `arxiv` | `arxiv` | `HttpBackend` | none | attachment,read |
| `crossref` | `crossref` | `HttpBackend` | none | read,refs |
| `openalex` | `openalex` | `HttpBackend` | none | citing,read,refs,related |
| `openlibrary` | `openlibrary` | `HttpBackend` | none | read |
| `uspto` | `uspto` | `HttpBackend` | none | read |
| `cnki` | `cnki` | `PlaywrightBackend` | browser | read |
| `douban` | `douban` | `PlaywrightBackend` | browser | read |
| `scihub` | `scihub` | `Backend` | ddos-guard | read |
| `zlibrary` | `zlibrary` | `Backend` | browser | read |
| `doaj` | `doaj` | `HttpBackend` | none | read |
| `europepmc` | `europepmc` | `HttpBackend` | none | citing,read,refs |
| `doab` | `doab` | `HttpBackend` | anubis | read |
| `zenodo` | `zenodo` | `HttpBackend` | none | read |
| `semanticscholar` | `semanticscholar` | `HttpBackend` | none | citing,read,refs,related |
| `opencitations` | `opencitations` | `HttpBackend` | none | citing,refs |
| `sciencedirect` | `sciencedirect` | `GatedBackend` | cf | read |
| `wiley` | `wiley` | `GatedBackend` | cf | read |
| `springer` | `springer` | `GatedBackend` | cf | read |
| `cambridge` | `cambridge` | `GatedBackend` | cf | read |
| `aip` | `aip` | `GatedBackend` | cf | read |
| `acm` | `acm` | `GatedBackend` | cf | read |
| `aps` | `aps` | `GatedBackend` | cf | read |
| `iop` | `iop` | `GatedBackend` | cf | read |
| `tandf` | `tandf` | `GatedBackend` | cf | read |
| `aiaa` | `aiaa` | `GatedBackend` | cf | read |
| `ieee` | `ieee` | `GatedBackend` | waf | read |

## 子系统

- **survey** `litcli/commands/survey/`（`cmd`/`loop`/`walk`/`project`/`report`）+
  `admission.py`/`scoring.py`/`effort.py`：把一个课题做成可续跑的长跑项目，沿引文图谱逐跳收网，证据地板
  准入。见 [`docs/survey.md`](docs/survey.md)。
- **analyze** `litcli/commands/analyze/`（`cmd`/`tree`/`items`/`dupes`/`tags`/`citations`/`cache`）+ `litcli/analysis/`（`score`/`profile`/`resolve`/`store`/`external`/`render`）：对版本化快照的只读报告，从不写库。见 [`docs/analyze.md`](docs/analyze.md)。
- **browser** `litcli/browser.py` + `browser_proc.py`（进程与 profile）/`browser_client.py`（租约协议客户端）
  + `browser_nav.py`/`browser_fetch.py` + `browser_broker.py` + `commands/browser.py`：订阅站的浏览器会话（用户
  profile 上恒为无头，只 `login` 开窗口），每个 profile 一个监督进程、租约共享、按归属决定退出去向。见
  [`docs/browser-session.md`](docs/browser-session.md)。

## 必守约定

- `.py` 内文本英文（站点语言样例串除外）；文档中文，`README` 与 `docs/**`（`docs/superpowers/**` 除外）
  英文副本成对。
- 扇出读取默认静默，单源失败只在 `--verbose` 下逐条说；确定结果的命令失败一律明说。
- 一次改动只留一条提交；`AcademicItem` 加字段同步检查 `to_csl`/`from_csl`/`merge_items`。
- `skills/litcli/SKILL.md` 是技能唯一源，CLI 面与后端名由测试钉住，别只改一边。
