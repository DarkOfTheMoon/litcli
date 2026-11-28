Gate: none
Key: a DOI, doi:<DOI>, a doi.org URL or crossref:<DOI>

# Crossref

`api.crossref.org/works` 的权威开放元数据（论文、图书、会议录、专利等），只读，免 key；`mailto` 换更好的额度。

- 检索走 `query.bibliographic`，`--title/--author/--container` 映射为 `query.title` / `query.author` /
  `query.container-title`；`--year` 译成 `from-pub-date` + `until-pub-date` 的整年区间。
- 摘要里的 JATS/HTML 标签会剥掉。
- 访问只能向后：用出版方沉积的 `reference[]` 答 `refs`，Crossref 没有前向（cited-by）端点。
- 参考文献条目有 DOI 就用 DOI；没有的保留其非结构化文本当题名，够排序与展示。
- key 是 DOI：`doi:` / `DOI:` / `https://doi.org/` / `crossref:` 前缀都剥掉再查——整串带前缀会被当作
  「doi:10.…」这样的 DOI 而 404。
- 记录类型映射到 CSL：`posted-content` 是预印本，仍记 `article`。
- 专利记录在这里趋近 0，专利以 `uspto` 为主通道。
