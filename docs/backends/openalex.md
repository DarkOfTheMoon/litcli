Gate: none
Key: a DOI, a doi.org URL, an openalex.org work URL or a bare W-id

# OpenAlex

`api.openalex.org` 的开放学术图谱（论文、图书、专利），只读。摘要给的是倒排索引，要重建成文本。

- 引文图谱三轴全答，且是唯一一个内联答三轴的源：`refs` / `citing` / `related` 都能从这里走。
- 免 key 的日额度按**出口 IP 共享**，429 文案是 `Insufficient budget`，UTC 零点重置，退避无用；配
  `[backends.openalex] api_key`（以 `?api_key=` 追加）换成 key 自己的额度。
- 403 的 body 里写着真因（`key_not_activated` 等），会连同状态一起带进消息，不再被读成「机器人墙」。
- `url` 存真实落地页（`https://doi.org/<doi>` → OA 落地页 → openalex.org 页），不存裸 DOI。
- `per_page` 服务端上限 200；`filter` 按逗号切分，含逗号的值（如作者 `Bonaventura, J.`）必须加双引号，否则整条查询 400。
- `references` / `related` 读父 work 内联的 W-id 列表，按 50 个一批并行拉全量再按被引截断：被引排序必须先取全量，
  否则会漏掉内联列表后段的高被引文献。`references` 恒按被引降序，`related` 默认保持内联序。
- 批次失败只赔该批；一个 id 都没回来才把异常上抛，否则 429 与「没有参考文献」在 CLI 同形。
- `citing` 走 `filter=cites:<W-id>&sort=cited_by_count:desc` 单请求拿全量。
- 没有 DOI 的 work 用 W-id 当 key，`get` 仍可寻址。
- `get_attachment` 取 `best_oa_location` 的合法 OA PDF 链接。
