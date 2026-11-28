Gate: browser
Key: a subject id, douban/<id>, subject/<id> or a Douban book URL

# Douban

豆瓣图书检索，只读、`item_type="book"`。无公开 API（`api.douban.com/v2/book/search` 缺 key 恒 400），故与知网同构，
用 Playwright 渲染。

- 反爬弱于知网：搜索页 SSR 直接把 `window.__DATA__`（顶层 `count` / `error_info` / `items`）注入页面，卡片里已有
  title / url / id / rating / abstract（一条「作者 / 出版社 / 出版年 / 定价」），所以 `headless` 默认 **True**。
- 只有被风控（`检测到异常流量`）才要可见浏览器；不绕过，重跑重试。
- `search` 只出**候选**卡片；评分留在 `extra`，不提升为题录字段。
- `get` 打开 `book.douban.com/subject/<id>/` 读 `#info`：块级元素，`innerText` 用 `\n` 分隔，**勿用 `|`**；
  `_parse_info` 逐行拆 `标签: 值`。
- 完整书目含作者列表/ISBN/出版社/页数/出版年，`get` 才补全。
- 解析拆纯函数（`window_data_to_items` / `_parse_info` / `_subject_to_item`）克 Playwright 适配
  （`_read_payload` / `_wait_for_info`）；`#info` 由 JS 后填，等的是内容而不是节点存在。
- 命中 `count: 0` 且无 `error_info` 是真无结果；没有 `__DATA__` 才是风控/改版，抛 `BotWall`。
- 只取公开书目元数据，低频检索。
