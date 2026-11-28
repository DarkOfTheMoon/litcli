Gate: none
Key: a DOI, a PMC/PMID, europepmc/<id> or an article URL

# Europe PMC

Europe PMC（EBI REST）生物医学题录，只读，免 key。`search` 用 `TITLE` / `AUTH` / `JOURNAL` / `PUB_YEAR` 字段。

- 开放获取记录在 `attachments` 给出 **JATS XML**（`…/fullTextXML`），供 `fetch` 当合法全文；`capabilities` 是
  `read`+`refs`+`citing`。XML 是 URL 不是本地副本，故不标 `attachment`。
- 非 OA 的 in-EPMC 记录 `fullTextXML` 返回 500，正文只在页面里。
- europepmc.org 网页在 Cloudflare 托管挑战（Turnstile）后面：纯 HTTP、假浏览器头、无头/有头 Chromium 实测都过不去，
  所以链接按标识符拼，不取页面。
- 图谱边两个方向的 XML 盒子不同：citations 在 `citationList`、references 在 `referenceList`，读错那边永远为空。
- lite 结果的 `authorString` 是「姓 首字母」格式，`_creators` 把末位首字母认作 given；多词姓氏靠该首字母保留完整，
  `Jr` 等后缀归入 family，群体作者独立成条、不并入上一位作者。
- `pageSize` 超过 1000 会 200 + `{"errCode": 404}` 的静默空结果，故夹到 1000。
- `get` 接 DOI、`PMC…`/`PMID`、`europepmc/<id>` 与文章 URL（URL 解出标识符后当裸 id）。
