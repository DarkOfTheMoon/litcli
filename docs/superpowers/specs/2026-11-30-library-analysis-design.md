# 库内分析层（`litcli analyze`）设计

日期：2026-11-30
状态：待批
相关：`litcli/survey`（判定词汇）、`litcli/scoring.py`（打分轴）、`litcli/admission.py`（判决形状）

## 1. 意图

用户的本机 Zotero 库已经大到 5,328 条顶层条目、407 个集合、最深 5 层，其中整片领域
（Lattice Boltzmann / 多孔介质 / 多点统计，306 条）已经多年不跟。库要同时支撑三件事：

- **清理**：把不再关注的领域缩到少量仍重要的文献，其余隔离待删；结构上要能合并、迁移。
- **挖掘**：库里的哪块还有外部回声、哪块的引用在衰退、哪些奠基文献漏收了。
- **调研**：把分析结果接成新的 survey 种子与选题报告。

三者都要先有**只读的证据层**：现在 `litcli` 只有 `search`/`data members` 这种取列表的能力，
没有任何统计、排序、外部回声。本设计先补这一层，写操作（归入、隔离、删除）留到第二阶段。

`survey` 向外收（前沿 → 扩展 → 准入），`analyze` 向内看并把外部回声带回来，两者方向对称。
判定词汇复用 `admission.py` 的 seed / 证据 / 理由，打分复用 `scoring.py` 的轴，但 `analyze`
不删不写。

## 2. 目标

1. 一条命令看出整个集合树的结构：条目数、子树数、最新入库、空叶子、跨根多归属。
2. 任一子树能按重要度证据排序出条目，每条带分轴值与理由。
3. 能列出重复归档与多份副本。
4. 能列出标签词表并把topical 与工作流标签分开，报无标签占比。
5. 能按 DOI 取回外部回声：被引总量、施引逐年曲线、施引者样本、活跃/衰退结论。
6. 全族只读、可 JSON 化、结尾必报覆盖率与请求数。

## 3. 非目标

- 写 Zotero（迁移、打标签、隔离待删）——第二阶段。
- 差集挖掘（库外邻居、覆盖缺口、漏收的奠基文献）——第二阶段，需额度与排序规则。
- connector 翻译器、自动启动 Zotero、安装期配置体检——第三阶段。
- 语义/向量检索；本设计不改 `search`。

## 4. 反目标

- 一次分析把 OpenAlex 配额打满。
- 结论当判决：`analyze` 只排序不删，任何删除仍要人授权。
- 没报覆盖率就说「全库」。

## 5. 形态

### 5.1 命令族（方案 A）

新开 `litcli analyze` 族，不塞进 `survey`。理由：survey 的项目语义是「问题 → 前沿 → 逐跳扩展」，
池子开放；清理与挖掘的池子是封闭集合，两边 trace 语义混在一起会互相污染。判定内核与档位表复用，
命令与目录分开。

### 5.2 引擎（方案 2：版本键快照）

本地 SQLite 快照，按库的 `Last-Modified-Version` 失效重建，其后分析是毫秒级、可复跑、可对照。
理由：同一批 306 条会先看结构、再排序、再跑施引曲线，第二阶段还要做差集，6 个月后还要扫；
现读会把同一个库反复嚼五次以上，而且前后不可对照。

备选（未采用）：每次现读（一次约 54 个请求、8–10 秒，重复跑代价翻倍）；仅进程内缓存（跨命令仍重读）。

## 6. 命令契约

全部只读，全部支持 `--format table|json`（默认 table）与 `--out FILE`（默认 stdout）。
未知集合、Zotero 未运行、库为空一律退出码 2 并明说；查询成功但零结果退出码 1。

### 6.1 `analyze tree`

输出集合树，每个节点一行：条目数（含子树）、子树数、最新入库日期、覆盖标签数。
结尾单列：空叶子清单、跨根多归属条目数、孤立条目（0 集合）数、集合总数、条目总数。
无参数。

### 6.2 `analyze items <集合> [--seed KEY]... [--effort low|medium|high] [--limit N]`

按重要度证据对子树条目排序，输出证据卡行：

```
分数  结论  条目 key  被引  年龄  类型  与种子共被引  标题
```

- `--seed` 可重复；种子恒排最前并标 `seed`。
- 结论带 `core` / `edge` / `weak`，由分数分位 + 证据地板给出，纯排序不硬拒。
- `--effort` 决定外部查询条数上限（low 300 / medium 1000 / high 3000）与施引样本长度。
- 默认 `--limit 100`，`0` 为不限。

### 6.3 `analyze dupes`

列出同一作品的多份副本：先按归一 DOI、再按归一题名 + 首作者聚合，报每组内的条目 key、集合路径、
类型与入库日。无参数。

### 6.4 `analyze tags`

输出标签词表，按频次降序，每行带分类（`topical` / `workflow`：`#nosource`、`/unread`、
`⛔ No DOI found` 这类有固定前缀或固定串的归 workflow），结尾报无标签条目占比与标签总数。

### 6.5 `analyze citations <集合> [--effort ...] [--limit N]`

按 DOI 取外部回声，每个条目一行：被引总量、近 5 年施引数、活跃度判定（增长/平/衰退）、
前 3 个施引者题名。只覆盖带 DOI 的条目，结尾必报 DOI 覆盖率。

### 6.6 `analyze cache --rebuild|--drop|--stats`

`--rebuild` 强制重建快照；`--drop` 删库文件；`--stats` 报行数、构建时间、源库版本、外部缓存条数与年龄。

## 7. 打分与证据

复用 `scoring.py` 的轴，但只用于排序：

- `a` 经典度 = 被引 ÷ 年龄（沿用既有公式，年龄不足 1 记 1）。
- `d` 类型权重：`review` / `monograph` / `thesis` 高，其余落到 `UNLISTED_TYPE_WEIGHT`。
- `c` 与种子的共被引：种子的 `referenced_works` 取自 OpenAlex，按 `overlap` 的归一化口径算，
  只有前 5 个种子参与，且只对 `--effort` 允许的条目计算。
- `b` 年代位置：按条目的出版年在当时年代的十分位，不按入库日。

每条都输出全部分轴值与一句理由（引用真实数字，例如「被引 154，年龄 17 年」）。总分只用于排序；
结论带按分位（前 20% `core`、后 40% `weak`）且可被证据地板推翻。

## 8. 快照

- 位置：`paths._data_dir()/analysis.sqlite`（WAL 模式）。
- 表：`items`、`collections`、`external(doi, cited_by, refs_json, fetched_at)`。
- 失效：每次运行先读 `GET /api/users/0/items?limit=1` 的 `Last-Modified-Version`，与库内记录不同即重建；
  `--rebuild` 强制、`--drop` 删除。外部表按 30 天 TTL 单独过期。
- 只读连接开分析；重建走临时库 + 原子替换，进程被杀不留半个库。

## 9. 输出与额度

- 结尾尾行固定：`scanned=N with-doi=M coverage=X% requests={source: n,...} cache-hits=n`。
- 外部请求走既有 `transport.client()` 与 `cache`，`--no-cache` 透传。
- 命中额度上限即停并明说 `budget` 停因，不静默截断。

## 10. 与 survey 的接口

`--format json` 的 `items` 输出直接可被 `survey new --seed` 吃：字段 `key`、`doi`、`title`、`score`、
`axes`、`verdict`、`reason`。不做代码耦合，只约定 JSON 形状，并用一条测试钉住。

## 11. 代码位置

- `litcli/analysis/store.py`（快照读写、失效、TTL）
- `litcli/analysis/score.py`（轴与结论带，纯函数）
- `litcli/analysis/external.py`（OpenAlex / S2 查询与额度）
- `litcli/analysis/render.py`（表格渲染）
- `litcli/commands/analyze/{cmd,tree,items,dupes,tags,citations}.py`
- `litcli/commands/parser/analyze.py`
- 测试：`tests/test_analysis_*.py`，用固定快照夹具，不打网络；一条 `-m live` 冒烟。

## 12. 安全与失败

- 只 GET：一条测试用桩断言分析路径上没有任何写后端方法被调用。
- Zotero 未运行：`ensure_running` 语义复用，直接报「先启动 Zotero」。
- 快照损坏：捕获 `sqlite3.DatabaseError` 并自动重建一次，第二次仍坏就退出 2 明说。

## 13. 验证

- 纯函数打分单测（分轴可手算复核）。
- 快照重建/失效/TTL 的临时目录单测。
- `--format json` 形状测试 + 被 `survey new --seed` 消费的联测。
- 在本机库上跑一次 `analyze tree`、`analyze items LBM`、`analyze citations LBM`，人工核对前 10 条。

## 14. 阶段

1. 本设计：只读分析四件 + 外部回声 + 快照。
2. 差集挖掘；写操作（归入集合、`待删` 隔离、6 个月到期扫描、结构合并/迁移）。
3. connector 翻译器、自动启动、安装期体检、survey → Zotero 导入。

## 15. 留给 builder

- 表格列宽与对齐、颜色是否用 ANSI。
- 各命令的具体 help 文案（英文）。
- 夹具库的字段取值。

## 16. 对 builder 问题的裁定

1. **结论带与地板**：`q` 不用（没有「问题」，`scoring.score` 需要 `Project`，这里换成
   `AnalysisProfile`）。地板由真正算出的证据定义——`a ≥ 0.5` 或 `c ≥ 0.3` 或类型属
   `review|monograph|thesis` 三选一即可越过；`core` 必须已富化且满足其一；`a == 0 且 c == 0`
   且类型非学术类的记 `weak`；其余 `edge`。地板优先于分位：满足地板者永不 `weak`。
2. **富化顺序**：种子 → 子树内按 `(d, b)` 降序，到 `--effort` 上限即停并报 `budget`。
   `--limit` 只限显示不限取数；未富化行 `a` 显示 `-`，结论最高 `edge`（除非类型命中）。
3. **`--seed` 取值**：接受 Zotero key、DOI（`10.` 前缀）或含 `/` 的串，语义同 `_seed_row`。
   DOI-less 种子允许，标 `seed-nodoi`，只是不给 `c` 贡献；种子可在子树之外；种子恒置顶、
   不参与与自身的比较。
4. **JSON 可消费**：`items` 每行给 `doi`（无则空）与 `seed_ref`；不新增 survey 参数，
   测试只断言「抽 `doi` 喂 `survey new --seed`」成立，DOI-less 行明示需人工补。
5. **外部源**：`a`/`c` 只用 OpenAlex；施引样本在 OpenAlex 无记录时才退 Semantic Scholar。
   两个源各自计上限。
6. **外部表**：列 `doi, cited_by, series_json, citing_json, trend, fetched_at`。判定：近 5 年
   均值 ÷ 前 5 年均值，≥1.5 增长、≤0.5 衰退、皆 0 记未知、其余持平。TTL 30 天，`--rebuild` 清空。
7. **后端改动在范围内**：给 `zotero_local` 加只读 `iter_items_raw()`（复用 `_paginate`，返回原始
   dict），不动 `_item_to_academic`。条目口径 = 顶层、排除 note/annotation，独立附件单列一列；
   回收站条目默认排除，`--include-trashed` 纳入。
8. **集合解析**：先精确 key，再唯一名字，再唯一路径（如 `燃烧/固体火箭/烧蚀/多孔介质`）；
   有歧义列候选并退出 2。
9. **打分接口**：`score.py` 收 `AnalysisProfile`（权重、`type_weight`、子树年份区间），
   `a` 直接复用 `_classicness`（已封顶 0..1），`d` 用归一后的 `item_type` 而非 `openalex_type`。
10. **`b`** = 出版年在子树年份区间内的线性位置；缺年份记 0.5。
11. **尾行**：固定 `scanned=N with-doi=M coverage=X%`；富化命令再追加 `enriched=K needed=K`。
12. **档位**：自带表 `low=300 / medium=1000 / high=3000 / max=12000`，沿用 `effort.LEVELS`。
13. **标签规则**：前缀 `#`、`/`、`⛔` 及固定串表归 workflow；自动标签（`type == 1`）单列并默认
    不进主表，`--all-tags` 才混入。
14. **无 DOI 但高 `d`**：第一版按地板处理并打 `nodoi`；题名/ISBN 补查留到第二阶段。
15. **空库**：`tree` 打 `[empty library]` 退 0；其余命令零结果退 1。
