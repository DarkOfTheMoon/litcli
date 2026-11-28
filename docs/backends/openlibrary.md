Gate: none
Key: an OL… id, or a /works/OL… / /books/OL… key

# OpenLibrary

`openlibrary.org/search.json` 的开放图书元数据，只读，`item_type="book"`。开放图书与封面/预览。

- **默认内置不含**：部分网络没有到它的路由，需在 config 显式启用。
- `search` 是一个自由 `q`，字段词折进去；`limit` 上限 100。
- `get` 按 key 的形状去 `<site>/works/<id>.json` 或 `<site>/books/<id>.json` 取单条，只取路径最后一段当标识；
  不带前缀的裸 `OL…` id 默认按 `/works/` 处理。
- 记录只有题名/作者/首版年/封面 id，没有摘要与 DOI。
- 作者按末词拆 family/given。
