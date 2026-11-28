Gate: browser
Key: a book hash, book/<hash>, zlibrary/<path> or a Z-Library URL

# Z-Library

影子图书馆的图书检索 + 下载，只读、`item_type="book"`。公开副本，不是 OA 授权。页面 SSR，走与 scihub 共用的
`Session` cookie 传输并自管节律，不需要 Playwright。

- 不继承 `HttpBackend`，因此没有它的 `_throttle` 与 tenacity 重试。
- 用前过站点「Checking your browser」工作量证明：从混淆串解出常量，标记位在摘要第 `int(常量[0], 16)` 字节，
  `sha1(常量+n)` 满足 `[i]==0xB0 && [i+1]==0x0B` 即通过；成功后写 `c_token`/`c_time` cookie 并重载。
- 标记位按首个十六进制位取，所以 token 只对出题页面有效，不作跨页缓存。
- 入口域名会轮换：`z-library.by` 302 到真实前端主机且丢路径。只配入口，`_resolve_base` 从重定向发现主机，
  镜像按序试，路径再拼到发现的主机上。
- `search` 用带引号的查询出 `<z-bookcard>` 候选，title/author 后置过滤；`get` 读 `bookProperty` 块 +
  `h1.book-title` / `i.authors`，JSON-LD 仅兜底。
- ISBN-13 优先，`pages` 为 `"0"` 记空。
- `get_attachment` 取 `/dl/<hash>` 并校验 `%PDF` 魔数；匿名每日下载有配额（204 或「限额已用完」），用完明确报错。
- 可选 `email`/`password` 经 `POST /login`（`site_mode=books`）登录放宽；登录失败只提示一次，不每次重试。
- `capabilities` 只标 `read`（不标 `attachment`，与 scihub 同因）。
- 单本、低频。
