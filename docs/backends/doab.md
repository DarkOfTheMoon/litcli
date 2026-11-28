Gate: anubis
Key: a handle, doab/<handle> or a DOAB handle URL

# DOAB

DOAB（开放获取图书）检索，只读、`item_type="book"`、免 key。合法 OA 图书，填补图书类里非影子图书馆那格。

- 该实例用 **Anubis** 防爬，两道墙要分开处理：`/rest/*` 对无 JS 客户端一律 403
  （`You address is not allowed to access this API.`），所以检索改走免墙的 OpenSearch Atom feed（`/open-search/*`）。
- `/handle/*` 是**可解**的工作量证明：`sha256(randomData + n)` 前缀 `difficulty` 个十六进制零，解开后
  GET `api/pass-challenge?id&response&nonce&redir` 换 auth cookie，之后正常取页。本地 `hashlib` 做题，不改写、不绕过。
- cookie 经 jar 复用，只解一次；Anubis 也会用 200 送检查页，解完要绕开缓存重取，免得拿到旧挑战。
- 页面详情是 `<h5>标签</h5>值` 块（ISBN / 出版社 / 页数 / DOI / Download Url(s) / Rights…），标题取
  `page-header` 的 `h1`/`h2`、退化到 `<title>`。
- feed 里混入的出版社/imprint handle（标题 `Untitled`、无日期/摘要）由 `is_imprint_placeholder` 丢弃；`get` 见
  `DC.type=publisher` 报「不是图书」。
- 作者取全部 `DC.creator`/`DC.contributor` meta：`<h5>Author(s)</h5>` 块每人一个 `<div>`，块正则只看得见第一个。
- `get_attachment` 依次试全部 Download Url、只认 `%PDF` 魔数（部分记录首个链接是 DOI/出版社落地页），全不为 PDF 才报错。
- `--year` 是后置过滤，会多翻几页凑够命中。
- 纯函数 `solve_challenge` / `page_to_item` / `feed_to_items` / `entry_to_item` 克薄适配；
  `link.get("href")`——Element 的 `[]` 是子节点索引。
