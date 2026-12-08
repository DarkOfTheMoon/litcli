# 本机库写入路径（data）

写库只有 `zotero_local` 一个后端；所有入口收在 `litcli/commands/data.py`，经后端的
`add` / `patch` / `create_collection` / `delete` / `attach` 落到 Zotero 本地 API。

## 实体与关系

- **条目**（`AcademicItem`）：写路径只碰字段子集，见 `litcli/commands/data.py::_MERGE_FIELDS` 与
  `litcli/backends/zotero_local.py::ZoteroLocalBackend.patch` 的键映射。
- **创建者**：领域形态是 `{"family", "given"}`，机构作者是 `{"literal"}`。Zotero 侧是
  `{"firstName"/"lastName"/"name", "creatorType"}`；`creatorType` 与 `name` 单字段形态在读入时
  存入 `AcademicItem.extra["zoteroCreators"]`，写回时按身份配对还原
  （`litcli/backends/zotero_local.py::_creators_to_zotero`）。
- **集合**：条目归属是 `collections` 键数组；集合本身由 `create_collection` 建（可挂 `parent`），
  `rename_collection` 改名，`delete_collection` 删除。

## 不变量

- **并入只补空**：`data add --to KEY` 只写目标为空的字段，已有值一律不覆盖；作者按
  `(family, given, literal)` 身份只追加缺的；集合取并集。（`litcli/commands/data.py::_merge_fields`）
- **无可写即成功**：`--to` 没有任何可补内容时打印 `[skipped]` 并退出 0，重跑不打断 `&&` 链。
- **空集即清空**：`data set --collection ""` 写空数组，把条目移出全部集合；给了非空列表则整体替换。
  `--creator ""` 同理把作者表写空。（`litcli/commands/data.py::cmd_data_set`）
- **创建者整表替换时角色不丢**：写回 `creators` 时，与 `extra["zoteroCreators"]` 命中的既有项原样
  回传（保留 `creatorType` 与 `name` 形态），只有新作者落成 `author`。
- **容器字段随类型**：`container_title` 按条目类型映射到 `publicationTitle` / `series` /
  `bookTitle` / `proceedingsTitle` / `institution` 等
  （`litcli/backends/zotero_local.py::_CONTAINER_FIELDS`）。
- **并发控制**：写请求都带 `If-Unmodified-Since-Version`；条目 PATCH 取该条目自身的 `version`
  （调用方已读过条目时经 `patch(item=...)` 传入，避免同一命令内重复 GET 与版本漂移），集合
  `rename_collection` / `delete_collection` 改的是集合本身，取库版本（`_library_version`）。
- **键统一**：`--to` / `--parent` / 集合 `rename`/`del` 的 key 接受 `source/key` 前缀，进入后端前
  剥掉（`litcli/commands/keys.py::split_source`）。
- **删集合不动条目**：`delete_collection` 只把集合移入回收站，条目留在库里、其其它归属不变。

## 回执

- 2026-12-07 · data-writes · 首版页面：集合写入（add/set/`data collection`）、`--to` 并入、作者角色保真。
- 2026-12-08 · data-writes · 集合生命周期补齐 create/rename/del 三个子动词，删集合不动条目。

本页由 collection 写入改动建立；该改动尚无成对的 spec/plan（PR 起于 fork），落地段待补。
