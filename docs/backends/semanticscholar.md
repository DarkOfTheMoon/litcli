Gate: none
Key: a DOI, a 40-character paper id or a paper URL

# Semantic Scholar

Semantic Scholar 图谱 API，只读、免 key（`x-api-key` 可提速率）。OpenAlex 之后的第一兜底。

- 三轴全答：`related` 用它的推荐端点当语义邻居的替身。
- 标识符归一为 `DOI:<doi>` / 40 位 paperId / 论文 URL 三形态；404 转 `NotFound`。
- 边上没有排序参数，故本地按被引降序后截断。
- 推荐端点可能把种子自己带回来，按 paperId 或 DOI 去掉。
- 共享的无 key 池被限得很狠，所以链上排在 OpenAlex 之后而不是之前。
- 页面没有合法 PDF 时才带附件；链接优先落到 DOI。
- `search` 是自由词检索，字段过滤不参与。
