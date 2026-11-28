Gate: browser
Key: a CNKI result URL, or free text to run as a search

# CNKI

知网中文题录检索，只读。不继承 HTTP 基类：走 Playwright 驱动**可见** Chromium，复用用户**已登录**的独立 profile
（`~/.config/litcli/cnki-chrome`，不碰主 Chrome）。只从结果列表页取公开题录，不抓受限全文。

- 知网对无头访问必弹滑块（探针实测落在 `/verify/home`），故 `headless` 默认 False；遇到滑等用户在可见浏览器里
  手动完成，**不程序化绕过**。
- `kw` 简单检索把整串当一个模糊词（`风电叶片复合材料疲劳损伤寿命预测` 连写 0 命中）；空格与 `+` 是「或」，
  `*` 才是「与」。
- 提交前用 `kw_expression` 把每个 ≥5 字的 CJK 连写切词（jieba），再以 `*` 相连；查询本身已带 `*`/`+`/AND/OR/NOT
  时原样保留。jieba 缺失则连写原样送去。
- 解析拆两层：纯函数 `rows_to_items`（虚拟行 dict → 条目，离线可测）克薄适配 `_virtualize_rows`；知网改版只改适配层。
- 中文作者整串 CJK 作 family，`given` 留空。
- 结果没渲染出来时分两种：仍在滑块上抛 `BotWall`，否则抛「布局可能变了」。
- `get` 开详情页读标题；落到滑块或登录页时不编造记录，抛明确的 `KeyError`。
