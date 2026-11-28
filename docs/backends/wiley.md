Gate: cf
Key: a DOI, wiley:<DOI> or a Wiley article URL

# Wiley Online Library

Wiley Online Library（`10.1002/` 等）的订阅全文，只读。只按 DOI / `wiley:<DOI>` / 文章 URL 解析，一律归一为
`doi:<DOI>`。可选 `tdm_token` 走 TDM API，完全绕开 Cloudflare。

- 站点在 Cloudflare 托管挑战后面：页面与 PDF 端点对无 JS 客户端一律 403 + `cf-mitigated: challenge`。
- 会话靠 `cookie` + `user_agent` 成对携带：清关 Cookie 同时绑 UA 与出口 IP，只给 cookie 会在构造时报错。
- TDM 路径是 `api.wiley.com/onlinelibrary/tdm/v1/articles/<enc DOI>` + `Wiley-TDM-Client-Token` 头：
  OA/已订阅给 PDF，未订阅 401/403（拒绝原因仍会报出，但要等页面路径也失败之后才报，失效 token 不该打掉可用的
  cookie 会话）。
- `get` 的题录仍走页面；页面被挑战拦下而配了 token 时返回只带 TDM 链接的条目（`extra["tdm_url"]`，
  对外展示的 `url` 仍是页面，因为 TDM 端点浏览器直开 400）。
- 页面没有 `pdfUrl` 键，且 `citation_pdf_url` 即使未订阅也恒在（指向 `/doi/pdf/<DOI>` 这个 HTML 壳页），
  真字节在 `/doi/pdfdirect/<DOI>`：PDF 先取 DOI 对得上的 `pdfdirect` 锚点，再退到 `citation_pdf_url` 或 `pdf`
  锚点，统一改写成 `pdfdirect`。相关文献卡片也带同形态锚点，只认 DOI 对得上的那条。
- 未订阅会话的 PDF 端点静默 302 到 `/doi/abs/`（跳转带 `atypon-access-denied: true`），见非 `%PDF` 即报
  「未获授权或会话失效」并给链接。
- **下载失败不截断链**：发布方下载失败后 `fetch` 改用 `tail_only` 从落地页继续（再 `--scihub`），全空才报错给链接。
- `fetch` 只对 Wiley 前缀自动试一次；配置了 `[backends.wiley]` 才对所有 DOI 参与。
- 命中标 `kind="wiley"`、`access="entitled"`；`capabilities` 只标 `read`（不标 `attachment`）。
- 合规：只取机构已订阅的正文，单 DOI、低频。
