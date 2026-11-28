Gate: none
Key: a DOI, doi:<DOI>, a doi.org URL or opencitations:<DOI>

# OpenCitations

OpenCitations COCI，CC0、免 key、**只有 DOI 对**（Crossref 沉积的参考文献图）。只答 `refs` 与 `citing`，
没有题录。

- `capabilities` 没有 `read`：`get` 只是把 DOI 原样还原成裸条目，填不了裸行。
- 正好用在元数据源被限流或宕机时；DOI 回到走查后由 `expansion._titled` 用一个带 `read` 的源补题录。
- 行是 `citing`/`cited` 两列，各取对向那一列。
- DOI 里的 `/:;()._` 不转义。
- `search` 只对以 `10.` 开头的查询作答，关键词返回 `[]`。
- 从不带附件，全文链不受影响。
