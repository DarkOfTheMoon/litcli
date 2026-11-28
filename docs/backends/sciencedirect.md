Gate: cf
Key: a DOI, a PII or a ScienceDirect URL

# ScienceDirect

Elsevier DOI 前缀（`10.1016/`、`10.1006/`、`10.1053/`、`10.1067/`）的订阅全文，只读，只按 DOI / `PII:<id>` /
裸 PII / 整条 URL 解析：URL 与 PII 归一为 `pii:<ID>`，DOI 原样保留为 `doi:<DOI>`，由 `get` 走一次 `doi.org`
换成 PII 再取页面。

- 未认证会话被 `X-ARTICLE-REDIRECT` 静默改写成 `/abs/`，只余题录——正常降级，不是错误。
- 页面被 Cloudflare 拦时是 403 + `cf-mitigated: challenge` + 正文 `Are you a robot` / `__cf_chl` /
  `CPE00001`；`challenge-platform` 不算，正常页面也带那脚本。这是站点对无 JS 客户端的验人，不是 IP 被拒。
- 服务出来的页面没有 `pdfUrl` 键：有权限时给 `/pdfft?md5=…&pid=…` 锚点，md5 是会话级短时令；相关文献
  卡片也带 `pdfft`，只认 PII 对得上的那条。
- PDF 另有第二道验收关（`craft/challenge/pdf`、`cra-ch-clearance`），页面级会话不足以让裸客户端取到
  `%PDF`，`fetch` 走后端自己的会话下载，被拦时报出链接。
- 会话靠 `cookie` + `user_agent` 成对携带：清关 Cookie 同时绑 UA 与出口 IP，寿命分钟到小时级，只给
  cookie 会在构造时报错。该区不认无头浏览器（2026-11-24 实测），只认可见浏览器里拿到的那份。
- 开放存档（bronze）文章没有 `pdfft` 锚点，给的是 `/am/pii/…` 接受稿链接：`fetch` 认它，按落地地址取字节。
- `fetch` 只对 Elsevier DOI 前缀（`10.1016/`、`10.1006/`、`10.1053/`、`10.1067/`）自动试一次；配置了
  `[backends.sciencedirect]` 才对所有 DOI 参与。
- 合规：只取机构已订阅的正文，单 DOI、低频。
