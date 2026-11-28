Gate: none
Key: an arXiv id (the stored key drops any version suffix)

# arXiv

arXiv 开放 API（Atom/XML）的元数据检索，只读；额外能给出 PDF 直链当附件。条目按 arXiv id 归一化。

- arXiv 按 IP 限速，连发会回 `HTTP 429 Rate exceeded.`；429/5xx 交基类指数退避重试。
- 429 耗尽后不抛裸状态码，而是明说「本网络被限流，稍等重试，或在 `[backends.arxiv]` 配 `mailto` 进礼貌池」。
- UA 描述性（工具名 + 可选联系邮箱），`[backends.arxiv].mailto` 同时进 UA；站内节律默认 3 秒一请求。
- 自由词走不转义的 `all:`（让 arXiv 按词 AND，用户的自然短语不会被当成精确串而 0 命中）。
- `ti:`/`au:` 的值加引号：多词值（如 `Droniou, J.`）不加引号会变成全库裸 OR。
- 年份翻译成 `submittedDate:[YYYY01010000 TO YYYY12312359]`，各条件用 `AND` 连。
- 请求里 key 原样进 `id:`（带版本也能命中）；只有存下的条目 key 去版本后缀（`2006.12345v1` → `2006.12345`），
  `get` 查不到抛 `KeyError`。
- `get_attachment` 直接下载 `arxiv.org/pdf/<id>`。
