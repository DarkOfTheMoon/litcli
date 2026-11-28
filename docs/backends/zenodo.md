Gate: none
Key: a numeric record id, zenodo/<id>, a zenodo.org record URL or a DOI

# Zenodo

Zenodo（CERN 开放仓库）的记录检索与文件解析，只读、免 key，全部开放许可。数据集、软件、学位论文、报告等都在这里注册
DOI，是文章索引覆盖不到的材料。

- `resource_type.type` 映射 `item_type`（dataset / software / thesis / …）。
- `get` 接数字 id、`zenodo/<id>`、`zenodo.org/(api/)records/<id>` URL，以及 `10.5281/zenodo.<id>` 这类 DOI。
- PDF 文件（按 `key` 后缀判断——搜索结果里 `mimetype` 常缺、内容 URL 以 `/content` 结尾）进 `attachments`，
  供 `fetch` 取开放文件。
- 解析为纯函数 `record_to_item`。
- 匿名检索 `size` > 25 会 400，故按 25 一批分页。
- `--year` 写进查询的 `publication_date` 区间，再本地按整年兜底。
