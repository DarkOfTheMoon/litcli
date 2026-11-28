# survey：课题调查子系统

[English](survey.en.md)

`survey` 把一个课题做成可持续多天的项目：沿引文图谱一跳一跳收网，收到的全文与元数据落盘，每一步都可续跑、
可事后审查。命令入口 `litcli/commands/survey/` 包（`cmd`/`loop`/`copy`/`deps`/`project`/`report`），
项目状态 `litcli/project.py`，准入 `litcli/admission.py`，
打分 `litcli/scoring.py`，档位 `litcli/effort.py`，事件格式 `litcli/survey_events.py`。

## 项目在磁盘上

一个项目是 `$XDG_DATA_HOME/litcli/projects/<课题前六词 slug>/`（Windows 为
`%LOCALAPPDATA%\litcli\projects\`；`--root` 可另指）：

- `project.toml`：课题、种子、年份窗口、刊名、类型权重、证据地板 `floor`、档位 `effort`、状态。
- `seen.jsonl`：每个候选的判定（`admit` / 拒绝）与理由，只追加。
- `trace.jsonl`：每一步事件（`start` / `candidate` / `admit` / `download` / `error` / `hop_end` / `stop`），
  只追加。
- `corpus/`：收下的元数据旁车与全文。
- `$.lock`：同一项目同时只允许一个 `run`；存在即退 2。
- `$.stop`：`survey stop` 的哨兵，循环在下一个跳边界读走并收尾。

所有写入先落同目录 `.tmp` 再 `os.replace`，中断不会留半行；读到残行时报出文件与行号，不静默丢。

## 命令

- `survey new "<课题>" [--seed DOI|题名]... [--year A-B] [--type T] [--container 刊名] [--floor 0..1]
  [--effort 档]`：建项目，只打印项目名。不给 `--seed` 时先跑一次开局检索取前 3 条；整页偏题时每源读到 10 条
  复查一次；仍无过地板的行就以 2 退出（不建项目，候选连 DOI 列出供 `--seed` 回传）。给了 `--seed` 但一条都
  不覆盖题目时只警告——用户选的宽泛经典可以合法开局。
- `survey run <项目> [--effort 档] [--format jsonl|md]`：从最后一个检查点续跑；stdout 是 JSONL 事件，
  `--format md` 换成按跳表格。
- `survey status <项目> [--why]`：一行 JSON（状态、地板、种子覆盖与 `weak`、跳数、准入数、最后停因及其留下的
  未展开数与最好证据、剩余额度、`corpus` 计数）。`--why` 换成审计文本。
- `survey stop <项目>`：写 `$.stop`。

## 一跳做什么

1. 从 `seen.jsonl` 与 `trace.jsonl` 重建前沿：已准入但跳未结束的条目；已展开过的不再展开，续跑不重复扩张。
2. 对前沿条目按 refs / citing / related 读邻居，room 按声明该轴且能寻址的源拆份发放，重复身份不占份额。
3. 每个候选按 `scoring.score` 的五轴打分：集合共被引、题目覆盖、时间、经典度、声明类型；总分只用于排序。
4. `admission.decide` 按身份、已判、年份/刊名硬过滤，最后按**证据**（集合内引用、共享参考文献、题目覆盖）
   与 `floor` 判定——不按总分，否则任何近年的高被引无关论文都会进。
5. 过地板的条目进准入池，`admission.rank` 按证据优先、同分再看总分取 `admit` 条；被上限挤掉的切题条目仍留在
   前沿当扩展起点（`expand`），不进集合也不下载。
6. 收下的条目下载全文，失败记 `error:<类型>` 供续跑跳过。

步数 / 准入数 / 每方向邻居数 / 连续无准入即停 / 各站请求额度 / 最长跳由档位定（见 `effort._TABLE`）；
额度按请求计，命中缓存不扣、重试照扣。热题会一直走到额度或饱和，冷题几跳没动静就自己停。

## 停因与退出码

停因：`saturated`（正常收尾）、`budget`、`max_hops`、`stopped`、`interrupted`。收尾时一份真副本都没落下
才退 1——元数据旁车不算，因为每个准入候选在尝试下载前就会写一份；被第二下 Ctrl-C / SIGTERM 中止退
130 / 143，状态落 `stopped`，同一条命令可续跑。`status` 的 `last_stop` 连它留下的前沿数与最好证据一起报，"干涸"与"有活没干完"能分开读。

## 约定

- 纯函数优先：`scoring` 不碰 I/O，`admission` 只读传入的 `evidence`；网络与落盘经 `Deps` 注入。
- 证据是 0..1，不是总分；`--floor` 取 0..1 闭区间（0 也接受），默认 `0.2`。旧项目里的 `threshold` 是另一套刻度的总分，
  `status` 标 `floor_legacy` 说明迁移来源，不静默改数。
- 全文链与 `fetch` 共用合法顺序，`--scihub` / 出版社会话照常参与；不抓受限内容。
