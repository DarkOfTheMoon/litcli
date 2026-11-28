Gate: cf
Key: a DOI, springer:<DOI> or a SpringerLink article URL

# SpringerLink

SpringerLink（Springer Nature：`10.1007/`、`10.1186/`、`10.1140/`、`10.1038/`、`10.1617/`、`10.1057/`）的订阅
全文，只读。只按 DOI / `springer:<DOI>` / 文章或章节 URL 解析，一律归一为 `doi:<DOI>`。

- 代码里 `GATE_KIND = "cf"`，**实际页面并不在 Cloudflare 后面**：文章页匿名就是 200 且 `citation_*` 元数据
  （含 `citation_pdf_url`）齐全，所以题录与金 OA 下载都无需配置。
- 一个 DOI 只活在三种页面之一（`/article/`、`/chapter/`、`/referenceworkentry/`，其余两者 404），故按序探测，
  实取到的那条作为条目 `url`；章节与参考工具书条目记作 `chapter`。
- 金 OA 文章匿名直取 `%PDF`，条目上标 `access=oa`（已有的 `access` 不被覆盖）。
- 需要会话的只有付费文章的 PDF：端点先 303 到 `idp.springer.com/authorize?…`（`response_type=cookie`）换
  `idp_session` 交 jar 走完；未订阅会话最终落回文章页（HTML，静默降级），`sim-inst-token` 空值是匿名/未订阅的信号。
- 会话沿用 cookie 解析与 cookie+UA 成对校验（会话绑 UA）。未配会话时命中状态明说
  `needs a configured session (none set)`。
- URL 归一侧认 Nature 的 `/articles/<slug>`（合成 `10.1038/<slug>`）与 BMC 的 `/articles/<DOI>`，并剥掉
  `/figures/1` 这类子页尾巴。PDF 主机白名单含 `nature.com` / `biomedcentral.com`（Nature 品牌内容由 nature.com 出 PDF）。
- `fetch` 只对本家前缀自动试，排在 wiley 之后、落地页之前；下载失败走 `tail_only` 续链。`get` 把 404 转成
  `NotFound`（`search` 因此返回空而不是报错）。
- 命中标 `kind="springer"`、`access="entitled"`；`capabilities` 只标 `read`（不标 `attachment`）。
- 合规：只取机构已订阅或 OA 的正文，单 DOI、低频。
