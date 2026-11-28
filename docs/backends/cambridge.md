Gate: cf
Key: a DOI, cambridge:<DOI> or Cambridge Core URL

# Cambridge Core

Cambridge Core（`10.1017/`）的订阅全文，只读。只按 DOI / `cambridge:<DOI>` / 条目 URL 解析。

- 代码里 `GATE_KIND = "cf"`，**实际只有 `__cf_bm` 这个机器人管理 cookie，页面并没有 Cloudflare 挑战**：题录与
  `citation_pdf_url` 一直可由匿名会话读到。
- CC 许可的 OA 条目 PDF 匿名直取 `%PDF`，条目上标 `access=oa`（已有的 `access` 不被覆盖）。
- 付费条目经 `doi.org` 只落到 `/abs/` 短页——全文页与 `/abs/` 短页就是权限/授权的两种落点；其 PDF 端点把
  匿名客户端 302 回条目页（HTML，静默降级，不是 403）。
- URL key 的路径里是 Cambridge 自家产品 id、不是 DOI，所以 URL 先保留为 `url:`，页面读回后用 `citation_doi`
  补出 DOI 再进链。
- PDF 取 `citation_pdf_url` 后裁掉 `/div-class-title-…` 描述尾巴、只留短路径；主机白名单 `cambridge.org`。
- `/books/` 路径的条目记作 `chapter`。
- 未配会话时命中状态明说 `needs a configured session (none set)`。`get_attachment` 对 HTML 回答报因并给链接，
  `fetch` 走 `tail_only` 续链。
- `fetch` 只对 `10.1017/` 前缀自动试一次；配置了 `[backends.cambridge]` 才对所有 DOI 参与。
- 命中标 `kind="cambridge"`、`access="entitled"`；`capabilities` 只标 `read`（不标 `attachment`）。
- 合规：只取机构已订阅或 OA 的正文，单 DOI、低频。
