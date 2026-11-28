Gate: ddos-guard
Key: a DOI, doi:<DOI>, a doi.org URL or scihub/<DOI>

# Sci-Hub

全文兜底，只读、**只按 DOI 解析**。公开副本，不是 OA 授权，输出要明示这一点。默认不介入：`fetch --scihub` 或配置
`[backends.scihub]` 才启用，且排在合法全文链最后。

- 2026 起站点首页只收 DOI/URL，旧的 `/search?query=` 返空，所以 `search` 只对 DOI 形态查询出单条，关键词返回 `[]`。
- 两道墙都本地可过：DDoS-Guard cookie 墙由每次调用的 cookie jar 维持（浏览器的同一段会话）；ALTCHA 工作量证明由
  `solve_altcha` 用本地 `hashlib` 解（SHA-256/384/512，不改写、不绕过）。
- 挑战流程是在同一 jar 里串 `challenge → solution → reload`；404/503 是页面状态，不是传输失败，所以不继承
  `HttpBackend`。
- 镜像按 `.ru` / `.st` / `.se` 顺序试；某镜像说「没有」不代表没答过的镜像也没有，因此两类失败同时出现时给
  「无镜像作答」的混合原因，而不是「库里没有」。
- 页面先取 `citation_pdf_url`，没有则退到 `#pdf` 容器的 `<embed>` / `<iframe>`。
- 作者里字面量 `et., al.` 不是人，丢掉。
- `capabilities` 刻意只标 `read`、不标 `attachment`，免得被全文链当成本地附件而抢在 Unpaywall 之前。
- 单 DOI、低频。
