# analyze：本机库的只读分析

[English](analyze.en.md)

`analyze` 对着本机 Zotero 库出只读报告：结构、重复、标签词表、子树排序与外引回声。它**从不写库**——每次
运行只从后台 `iter_items_raw`/`iter_collections_raw` 读一遍并落成一份快照，之后所有命令都只读快照。

命令入口 `litcli/commands/analyze/` 包，打分 `litcli/analysis/score.py`，类型权重
`litcli/analysis/profile.py`，集合解析 `litcli/analysis/resolve.py`，快照
`litcli/analysis/store.py`，外源 `litcli/analysis/external.py`，输出形状 `litcli/analysis/render.py`。

## 快照

快照是 `$XDG_DATA_HOME/litcli/analysis.sqlite`（Windows 为 `%LOCALAPPDATA%\litcli\analysis.sqlite`），
WAL 模式。每次命令先用库的 `Last-Modified-Version` 比对：版本没变就复用，变了整份重建——重建落同目录
`.tmp` 再 `os.replace`，中断不会留半份。落盘的库本身超过 30 天未再被库版本确认也重读一次；文件损坏直接删掉
重建。

因此快照总是对应当前库版本，`analyze cache` 报的 `version`/`built` 就是这个事实。要清空或强制重建用
`analyze cache --drop` / `--rebuild`。

## 命令

每个子命令都收 `--format table|json`（默认 `table`）、`--out FILE`（落盘代替 stdout）、`--include-trashed`
（把回收站条目也计入）。`--format json` 每个条目/集合/分组一行对象，`tree`/`tags`/`dupes` 另有一个汇总对象，
`cache` 整份就是一个对象；尾行仍是纯文本。未测量值为 `null`。

- `analyze tree`：集合树，每节点带子树条目数、子集合数与最新 `dateAdded`。收尾块列出清库的起点：空叶
  `empty-leaves`、跨根多挂条目 `multi-collection`、无集合条目 `standalone`。
- `analyze items <集合> [--seed KEY|DOI]... [--effort 档] [--limit N]`：按证据给一个子树排序（含全部子孙
  集合）。`--seed` 把条目钉在最前（可重复，也可给 DOI），其参考文献同时喂共被引轴。`--limit` 只截显示
  （默认 100，0 不限），不截参与度。集合可给 key、唯一名或唯一路径；重名报全部候选并列路径，退出码 2。
- `analyze dupes`：疑似重复入库，先按归一 DOI、再按归一题名 + 首作者分组，只打两件以上的组。
- `analyze tags [--all-tags]`：标签按频次列出，`#`、`/`、`⛔` 前缀的工作流标签单列；Zotero 自动标签
  （`type == 1`）只在 `--all-tags` 下出现。收尾给无标签条目数与占比。
- `analyze citations <集合> [--effort 档] [--limit N]`：子树里带 DOI 的条目在外部的引用回声（被引总数、
  近 5 年计数、趋势、前几条引用题名）。
- `analyze cache`：快照统计；`--stats` 是默认，`--drop` 删快照（连同 WAL 旁车），`--rebuild` 立即重建并
  报落到的版本。

## 证据轴与裁决带

`items` 的行由四轴组成，只用排序，不直接下判决：

- `a` 经典度：按年龄归一的被引（每岁封顶 20，截到 0..1）。没有被引数（未补）为 `-`；年份缺失记 0，年份
  无法解析记 `-`。
- `b` 子树相对年代：在子树年份区间里的位置，0..1。
- `c` 种子共被引：本行参考文献里被种子引过的比例。没有参考文献为 `-`。
- `d` 类型权重：来自档位表，学术类型有不低于 1.0 的地板。

`None` 一律渲染成 `-`，并在总分里当 0——所以**未测量的行永远不会盖过已测量的行**。裁决带
`core`/`edge`/`weak` 走地板规则：学术类型至少 `edge`；`a` 或 `c` 达到地板才升 `core`；**没补过外源的行
最高只到 `edge`**（它没有 `a`/`c`，不配自称核心）。

`--format json` 每行一个对象：`key`/`doi`/`title`/`score`/`axes`/`verdict`/`reason`/`seed_ref`。注意
`axes` 的键是 `a`/`b`/`c`/`d`，另带判断用的 `cited_by`/`age`；要单独取被引数也可以走快照或 `data get`。

## 额度、缓存与尾部行

`--effort low|medium|high|max`（默认 medium）是**外源请求**上限：`items`/`citations` 各
300/1000/3000/12000。额度按请求计，命中快照里的外源缓存不扣、失败照扣；进度到顶就停，剩下的行保留本地
轴并打 `-`，不报成 0。

外源只用 OpenAlex（免 key）。`items` 先补种子、再按类型/年代权重补其余行，不重复补同一行；`citations`
只补带 DOI 的行。每次补到的回声都回写快照，下次同样条件直接命中缓存。

每个命令收尾都打一行尾部契约：

```
scanned=N with-doi=M coverage=X% requests={source=K} cache-hits=H
```

`items`/`citations` 另带 `enriched=K needed=K`——被补到的行数与需要外源的行数（即带 DOI 的行数），防止把只补
了一角的表当成全量。`coverage` 是带 DOI 的占比，`citations` 的数只覆盖带 DOI 的行，读被引时先看它。

## 退出码

`0` 正常；`1` 子树为空、没有重复组、没有全文或零结果；`2` 集合名重名/未知、Zotero 未运行、参数错。重名（含
两条同名兄弟共享同一条路径）时把 `路径 (key)` 全列出来并退出，供直接回传。空库时 `tree` 打 `[empty library]`
但保留已有的集合树、仍退 `0`。

## 约定

- 条目口径只取顶层：子笔记与注释不计入，独立附件计入（`type` 列可见 `attachment`）。
- 只读：`Store.ensure` 与六个命令都只走 `iter_items_raw`/`iter_collections_raw`/`library_version`，
  不碰 `add`/`patch`/`delete`/`attach`。
- 子树按祖先链选，种子可在子树外（照样钉住）；`--limit` 只管显示。
- 覆盖率分母是整棵子树，不是显示的行。
