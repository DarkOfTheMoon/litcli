Gate: none
Key: a patent number

# USPTO

USPTO 专利全文检索（`POST api.uspto.gov/api/v1/patent/search`），只读、**key 门控**（在 developer.uspto.gov
免费注册）。免 key 的 Crossref/OpenAlex 公开版专利记录趋近 0，专利以本后端为主通道。

- 没配 `api_key` 时 `search`/`get` 抛 `AuthRequired`，CLI 降级处理，不硬失败。
- 401/403 也转成 `AuthRequired` 并明说检查 `api_key`（通常是 key 无效或未授权）。
- 检索 body 是 `{"query": {"fq": ["<检索词>"]}, "start": 0, "limit": n}`；专利身份是申请号/题名，字段过滤不参与。
- `get` 用 `fq=patent_id:<key>` 当精确匹配查一条——**待核**：没有活的响应确认服务端真把 `patent_id` 当精确字段，
  解析读的是官方 `patent_patent_id`，别名一变就会把每个 key 变成未命中而不是报错。
- 记录字段按官方文档命名，缺失时降级（也兼容 PatentsView 风格的别名）。
- `url` 指向 Google Patents 的浏览页，不是下载链接。
- 不承诺自动取全文 PDF：USPTO 的下载端点要单独授权，`get_attachment` 抛 `Unsupported`。
