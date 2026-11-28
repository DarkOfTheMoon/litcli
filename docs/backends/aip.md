Gate: cf
Key: a DOI, aip:<DOI> or AIP article URL

# AIP Publishing

AIP Publishing（含 ASA 期刊，`10.1063/`、`10.1121/`）的订阅全文，只读。只按 DOI / `aip:<DOI>` / 文章 URL 解析，
DOI 归一为 `doi:<DOI>`。

- 站点在 Cloudflare 托管挑战后面：页面与 `article-pdf` 端点对无 JS 客户端一律 403 + `cf-mitigated: challenge`，
  匿名基本取不到，几乎必须配 `cookie` + `user_agent`（`cf_clearance` 绑 UA 与出口 IP）。未配会话时报的就是这道门。
- 会话必须成对携带：清关 Cookie 同时绑 UA 与出口 IP，只给 cookie 会在构造时报错。
- 现代 URL 路径里是出版社内部数字 id 而不是 DOI，所以 URL key 保持 URL，等页面在 `citation_doi` 里给出 DOI
  后才换成 `doi:`。
- 旧域名 `aip.scitation.org` 的 `/doi/<DOI>`、`/doi/pdf/<DOI>` URL 归一时直接取回 DOI。
- PDF 走三级：`citation_pdf_url` → `/article-pdf/…` 锚点（按条目 id 关联，相关卡片不算）→ 末尾按
  `/doi/pdf/<DOI>` 模板改写。
- 未授权或会话失效时报因并给链接，`fetch` 走 `tail_only` 续链。
- `fetch` 只对 `10.1063/`、`10.1121/` 前缀自动试一次；配置了 `[backends.aip]` 才对所有 DOI 参与。
- 命中标 `kind="aip"`、`access="entitled"`。
- `capabilities` 只标 `read`（不标 `attachment`）。
- 合规：只取机构已订阅的正文，单 DOI、低频。
