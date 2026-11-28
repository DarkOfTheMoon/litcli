Gate: cf
Key: a DOI, iop:<DOI> or IOPscience article URL

# IOPscience

IOPscience（`10.1088/`）的订阅全文，只读。只按 DOI / `iop:<DOI>` / 条目 URL 解析，一律归一为 `doi:<DOI>`。

- 站点在 Cloudflare 托管挑战后面：页面与 PDF 端点对无 JS 客户端一律 403 + `cf-mitigated: challenge`；
  这道闸连开放获取条目也一起挡。
- 会话靠 `cookie` + `user_agent` 成对携带：清关 Cookie 同时绑 UA 与出口 IP，只给 cookie 会在构造时报错。
- IOP 的 DOI 后缀自带斜杠（如 `10.1088/1674-1137/aea10c`），URL 里的 DOI 要按惰性尾巴一直匹配到 `/pdf`
  或页尾，不能停在第一段。
- 页面解析走 `citation_*`；PDF 顺序是 `citation_pdf_url` → `/article/<DOI>/pdf` 锚点 → 末尾按同一模板改写。
- 未授权或会话失效时报因并给链接，`fetch` 走 `tail_only` 续链。
- `fetch` 只对 `10.1088/` 前缀自动试一次；配置了 `[backends.iop]` 才对所有 DOI 参与。
- 命中标 `kind="iop"`、`access="entitled"`。
- `capabilities` 只标 `read`（不标 `attachment`）。
- 合规：只取机构已订阅的正文，单 DOI、低频。
