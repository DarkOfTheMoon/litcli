Gate: waf
Key: a DOI, ieee:<DOI> or IEEE Xplore article URL

# IEEE Xplore

IEEE Xplore（`10.1109/`）的订阅全文，只读。只按 DOI / `ieee:<DOI>` / 文章 URL 解析，DOI 归一为 `doi:<DOI>`。
不在 Cloudflare 后面，而在 **WAF** 挑战后面。

- 挑战有两种形态（2026-11 起）：AWS WAF 的空 `202` + `window.gokuProps`，以及 F5 流量盾的 `<APM_DO_NOT_TOUCH>`
  + `/TSPD/…` 脚本。相应的会话 cookie 是 `aws-waf-token` 或 F5 的 `TS*`/`incap_ses_*`。
- 会话靠 `cookie` + `user_agent` 成对携带：挑战 cookie 同时绑 UA 与出口 IP，只给 cookie 会在构造时报错。
- 与把 DOI 写进路径的出版社不同，URL 里是内部文章号（`/document/<arnumber>`），所以 URL key 保持 URL，
  等页面在 `citation_doi` 里给出 DOI 后才换成 `doi:`。
- PDF 端点是 `/stampPDF/getPDF.jsp?tp=&arnumber=<id>`；未授权会话被重定向到 `/Xplore/login.jsp?…&authDecision=…`
  （HTML 正文，不是 403），据此报「会话未获授权」。
- 页面没有可判定的短页，开放获取只认徽章 class：Xplore 每个页面的导航都写 "Open Access"，光有文字不算。
- `fetch` 只对 `10.1109/` 前缀自动试一次；配置了 `[backends.ieee]` 才对所有 DOI 参与，下载失败走 `tail_only` 续链。
- 命中标 `kind="ieee"`、`access="entitled"`。
- `capabilities` 只标 `read`（不标 `attachment`）。
- 合规：只取机构已订阅的正文，单 DOI、低频。
