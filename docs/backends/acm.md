Gate: cf
Key: a DOI, acm:<DOI> or ACM Digital Library URL

# ACM Digital Library

ACM Digital Library（`10.1145/`）的订阅全文，只读。只按 DOI / `acm:<DOI>` / 条目 URL 解析，一律归一为 `doi:<DOI>`。

- 站点在 Cloudflare 托管挑战后面：页面与 PDF 端点对无 JS 客户端一律 403 + `cf-mitigated: challenge`，这是
  站点对无 JS 客户端的验人，不是 IP 被拒。
- 会话靠 `cookie` + `user_agent` 成对携带：清关 Cookie 同时绑 UA 与出口 IP，只给 cookie 会在构造时报错。
- URL 里的 `/doi/…` 带 DOI，是更好的 key；`fullHtml` 全文视图也带 DOI，同样提取出来。
- 页面解析走 `citation_*`；PDF 顺序是 `citation_pdf_url` → `/doi/pdf/<DOI>` 锚点（只认 DOI 对得上的那条，
  相关文献卡片也带同形态锚点）→ 末尾按 `/doi/pdf/<DOI>` 模板改写。
- PDF 要同一份已授权会话；未授权或会话失效时报因并给链接，`fetch` 走 `tail_only` 续链。
- `fetch` 只对 `10.1145/` 前缀自动试一次；配置了 `[backends.acm]` 才对所有 DOI 参与。
- 命中标 `kind="acm"`、`access="entitled"`。
- `capabilities` 只标 `read`（不标 `attachment`）。
- 合规：只取机构已订阅的正文，单 DOI、低频。
