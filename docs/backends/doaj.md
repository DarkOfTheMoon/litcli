Gate: none
Key: a DOI, doaj/<DOI>, a doi.org URL or a fulltext URL

# DOAJ

DOAJ 开放获取期刊文章索引（`doaj.org/api/search/articles`），只读，免 key。记录天然都是 OA，命中后交给合法 OA 全文链。

- 查询走 Lucene：`*` 是唯一被接受的 match-all，`*:*` 被拒（`Query contains disallowed Lucene features`）。
- 用的 URL 当精确词时必须反斜杠转义 Lucene 保留字符（`?`、`&` 等未转义会 400）。
- 自由词与字段值都加引号；`--title/--author/--container` 映射为 `bibjson.title` / `bibjson.author.name` /
  `bibjson.journal.title`，`--year` 是 `bibjson.year`。
- 解析为纯函数 `record_to_item`：API 外层 `{bibjson: …}` 与裸 `bibjson` 都接；标识符里的 doi.org 前缀剥掉。
- `get` 按 DOI 查；没有 DOI 的记录以全文 URL 为 key，按 `bibjson.link.url:` 反查。
- `pageSize` 服务端上限 100，超过分页取。
