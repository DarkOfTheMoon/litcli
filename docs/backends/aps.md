Gate: cf
Key: a DOI, aps:<DOI> or APS article URL

# APS

APS（`link.aps.org`，`10.1103/`）的订阅全文，只读。只按 DOI / `aps:<DOI>` / 条目 URL 解析，一律归一为 `doi:<DOI>`。

- 站点在 Cloudflare 托管挑战后面：页面与 PDF 端点对无 JS 客户端一律 403 + `cf-mitigated: challenge`。
- 会话靠 `cookie` + `user_agent` 成对携带：清关 Cookie 同时绑 UA 与出口 IP，只给 cookie 会在构造时报错。
- URL 里的 `/doi/…`（含 `abs`/`full`/`pdf`/`epdf` 视图）带 DOI，是更好的 key。
- 页面解析走 `citation_*`；PDF 顺序是 `citation_pdf_url` → `/doi/pdf/<DOI>` 锚点（只认 DOI 对得上的那条，
  相关文献卡片也带同形态锚点）→ 末尾按 `/doi/pdf/<DOI>` 模板改写。
- 未授权或会话失效时报因并给链接，`fetch` 走 `tail_only` 续链。
- `fetch` 只对 `10.1103/` 前缀自动试一次；配置了 `[backends.aps]` 才对所有 DOI 参与。
- 命中标 `kind="aps"`、`access="entitled"`。
- `capabilities` 只标 `read`（不标 `attachment`）。
- 合规：只取机构已订阅的正文，单 DOI、低频。
