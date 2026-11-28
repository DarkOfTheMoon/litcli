Gate: none
Key: a local Zotero item key

# Zotero local library

Zotero 10 的本地 API（`localhost:23119/api`，`users/0` 是本机库别名），读 + 写 + 附件，**不需要 zotero.org
Web API key**。库没在跑时请求失败并提示先启动 Zotero。

- `search` 用 `qmode=everything`：默认的 `titleCreatorYear` 漏摘要字段，只在摘要里出现的中文/英文词要有它才命中。
  字段过滤折进单个 `q`。
- 写请求（POST/PATCH/DELETE）带 `If-Unmodified-Since-Version` 做并发控制，并回送 `Zotero-Server-ID`。
- `Zotero-Server-ID` 取自 `/api` 响应的响应头，不是 `/connector/ping` 的 body（后者是 HTML「Zotero is running」）；
  首次用到时发一次小 GET 取回并缓存。
- 读用 `localhost` 当 key；写需要本地授权 key：没配 `api_key` 时自动调 `/api/local/authorize` 弹 UI 授权，
  `litcli backends authorize zotero` 走同一条链并把 key 写回 `[backends.zotero].api_key`。
- 写入 body 是裸 JSON 数组（不是 Web API 的 `{"items": [...]}`）；200 也可能带 `failed`，原因在 `failed` 里，
  空 key 不算成功。
- `delete` 走 DELETE；`attach` 挂 link 模式附件：本地路径 → `linked_file`，URL → `linked_url`，不复制文件。
- `/items?collection=X` 实际被忽略、返回全库，集合成员要靠每条记录的 `collections` 字段本地归属；含子集合时先展开集合树。
- 附件读取：key 本身是附件则直接取它的文件，否则在父条目的子附件里找第一个 PDF。
- `ping()` 供 `backends status` 做一次单条 GET 的轻量探测。
