# 库内分析层实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给 `litcli` 加一族只读的 `analyze` 命令：结构、重要度排序、重复、标签词表、外部引用回声，全部基于按库版本失效的本地快照。

**Architecture:** `analyze` 只读 Zotero 本地 API，把条目/集合落进 `\~/.local/share/litcli/analysis.sqlite`（按 `Last-Modified-Version` 重建，原子替换），分析只读该快照；外部被引数据按 DOI 写进同一库并 30 天过期。打分是纯函数，结论只排序不删。

**Tech Stack:** Python 3.12、argparse、sqlite3（WAL）、httpx（经既有 `transport.client()`）、OpenAlex / Semantic Scholar。

**Spec:** `docs/superpowers/specs/2026-11-30-library-analysis-design.md`

## Global Constraints

- 全族只读：分析路径上不得调用任何写后端方法（`add`/`patch`/`delete`/`attach`）。
- `.py` 内文本英文；文档中文，`docs/**` 英文副本成对（`docs/analyze.md` + `docs/analyze.en.md`）。
- 一次改动一条提交，信息英文。
- 退出码：成功 0；未知集合 / Zotero 未运行 / 参数错 2；查询成功但零结果 1（`tree` 空库例外，见规格 §16.15）。
- 每条输出结尾必须有 `scanned=N with-doi=M coverage=X% requests={...} cache-hits=N`；富化命令再追加 `enriched=K needed=K`。
- 结论与理由必须引用真实数字；没有算出的轴在表里显示 `-`。
- 快照位置：`paths._data_dir() / "analysis.sqlite"`，可 `--drop`。
- 外部请求走 `transport.client()`，两个源各自计额，命中上限即停并报 `budget`。

## Review Focus

1. 空子树 / 单条子树：`tree`、`items`、`citations` 不崩，空库 `tree` 退 0 打 `[empty library]`。
2. 集合参数是重名、路径不唯一或不存在：列候选并退 2，不乱选。
3. 分析期间库被改动：快照按版本失效，旧版本结果不会被当成新库。
4. 无 DOI、无年份、坏年份行：排到尾部、打 `nodoi`、不参与 `a`/`c`。
5. 外部源全挂或额度耗尽：仍输出本地排序，尾行报 `budget`，不静默截断。

## 文件结构

- `litcli/backends/zotero_local.py` — 加 `iter_items_raw` / `iter_collections_raw` / `library_version`。
- `litcli/analysis/profile.py` — `AnalysisProfile` 与档位表。
- `litcli/analysis/score.py` — 分轴、结论、理由（纯函数）。
- `litcli/analysis/resolve.py` — 集合解析。
- `litcli/analysis/store.py` — SQLite 快照。
- `litcli/analysis/render.py` — 表格、JSON 行、尾行。
- `litcli/analysis/external.py` — OpenAlex/S2、额度、趋势。
- `litcli/commands/analyze/{cmd,tree,items,dupes,tags,citations}.py`
- `litcli/commands/parser/analyze.py` — 参数面。
- `litcli/cli.py` — 派发。
- `docs/analyze.md`、`docs/analyze.en.md`、`skills/litcli/SKILL.md`、`AGENTS.md`。

---

### Task 1: 后端的只读原始读取

**Files:**
- Modify: `litcli/backends/zotero_local.py`（在 `_paginate` 之后加方法）
- Test: `tests/test_zotero_raw.py`

**Interfaces:**
- Consumes: `self._paginate(path, params)`、`self._json_path(path, params)`。
- Produces:
  - `iter_items_raw(self, include_trashed: bool = False) -> list[dict]` — 全库顶层原始条目 dict。
  - `iter_collections_raw(self) -> list[dict]` — 全部原始集合 dict。
  - `library_version(self) -> str` — 取 `Last-Modified-Version`。

- [ ] **Step 1: 写失败测试**

```python
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from litcli.backends.zotero_local import ZoteroLocalBackend
from tests import http_stub

def backend():
    b = ZoteroLocalBackend(api_key="k")
    http_stub.speed_up(b)
    return b

class RawReads(unittest.TestCase):
    def test_items_paginate_and_filter_trashed(self):
        page1 = [{"key": f"K{i}", "data": {"key": f"K{i}", "deleted": i % 2 == 0}}
                 for i in range(100)]
        page2 = [{"key": "LAST", "data": {"key": "LAST"}}]
        b = backend()
        rec = http_stub.stub(b, (200, page1), (200, page2))
        rows = b.iter_items_raw()
        self.assertEqual(len(rows), 50)
        self.assertTrue(any("start=100" in u for u in rec.urls))
        self.assertTrue(all(not r["data"].get("deleted") for r in rows))

    def test_include_trashed_keeps_deleted(self):
        b = backend()
        http_stub.stub(b, (200, [{"key": "D", "data": {"key": "D", "deleted": 1}}]))
        self.assertEqual(len(b.iter_items_raw(include_trashed=True)), 1)

    def test_library_version_reads_header(self):
        b = backend()
        http_stub.stub(b, (200, [], {"Last-Modified-Version": "77"}))
        self.assertEqual(b.library_version(), "77")
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_zotero_raw.py -v`
Expected: FAIL `AttributeError: ... iter_items_raw`

- [ ] **Step 3: 实现**

`iter_items_raw` 用 `self._paginate(f"/{self._users}/items", {"format": "json"})`，默认过滤 `data.get("deleted")`；
`iter_collections_raw` 用 `_paginate(f"/{self._users}/collections", {"format": "json"})`；
`library_version` 即现有 `_library_version` 的公开别名（不要复制逻辑）。

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_zotero_raw.py -v`
Expected: PASS 3 passed

- [ ] **Step 5: 提交**

```bash
git add litcli/backends/zotero_local.py tests/test_zotero_raw.py
git commit -m "feat(zotero): expose raw paged reads and the library version"
```

---

### Task 2: 打分与结论

**Files:**
- Create: `litcli/analysis/__init__.py`、`litcli/analysis/profile.py`、`litcli/analysis/score.py`
- Test: `tests/test_analysis_score.py`

**Interfaces:**
- Produces:
  - `profile.AnalysisProfile(weights: dict[str, float], type_weight: dict[str, float], year_min: int, year_max: int)`
  - `profile.ACADEMIC_TYPES = frozenset({"review", "monograph", "thesis"})`
  - `profile.DEFAULT_WEIGHTS = {"a": 4.0, "b": 0.5, "c": 3.0, "d": 1.0}`
  - `profile.for_rows(rows: list[dict]) -> AnalysisProfile` — 权重取默认，年份区间取这批条目的最小/最大出版年
  - `score.axes(row: dict, profile: AnalysisProfile, seed_refs: list[set[str]], refs: dict[str, set[str]]) -> dict[str, float | None]` — 键 `a`/`b`/`c`/`d`；`None` 表示"未测到"
  - `score.judge(parts: dict, item_type: str, enriched: bool) -> tuple[str, str]` — 返回 `(verdict, reason)`
  - `score.total(parts: dict, profile: AnalysisProfile) -> float`

- [ ] **Step 1: 写失败测试**

```python
import unittest
from litcli.analysis.profile import AnalysisProfile
from litcli.analysis import score

P = AnalysisProfile(weights={"a": 4.0, "b": 0.5, "c": 3.0, "d": 1.0},
                    type_weight={"review": 2.0}, year_min=1990, year_max=2010)

class Axes(unittest.TestCase):
    def test_classicness_is_citations_per_year_capped(self):
        self.assertAlmostEqual(score.axes({"year": "2020", "cited_by_count": 600}, P, [], {})["a"], 1.0)
        self.assertAlmostEqual(score.axes({"year": "2020", "cited_by_count": 60}, P, [], {})["a"], 0.5)
    def test_missing_year_scores_zero_a(self):
        self.assertEqual(score.axes({"year": "", "cited_by_count": 9}, P, [], {})["a"], 0.0)
    def test_b_is_position_in_subtree_years(self):
        self.assertAlmostEqual(score.axes({"year": "2000"}, P, [], {})["b"], 0.5)
        self.assertEqual(score.axes({"year": "1990"}, P, [], {})["b"], 0.0)
    def test_c_is_share_of_own_refs_shared_with_seeds(self):
        refs = {"10.1/x": {"r1", "r2", "r3", "r4"}}
        parts = score.axes({"doi": "10.1/x"}, P, [{"r1", "r2"}], refs)
        self.assertAlmostEqual(parts["c"], 0.5)
    def test_d_uses_type_weight_and_floors_academic(self):
        self.assertEqual(score.axes({"type": "review"}, P, [], {})["d"], 2.0)
        self.assertEqual(score.axes({"type": "thesis"}, P, [], {})["d"], 1.0)
        self.assertEqual(score.axes({"type": "journalArticle"}, P, [], {})["d"], 0.2)

class Verdicts(unittest.TestCase):
    def test_floor_overrules_missing_percentile(self):
        v, why = score.judge({"a": 0.6, "c": 0.0, "d": 0.2}, "article", True)
        self.assertEqual(v, "core")
        self.assertIn("a=0.60", why)
    def test_zero_evidence_non_academic_is_weak(self):
        self.assertEqual(score.judge({"a": 0.0, "c": 0.0, "d": 0.2}, "article", False)[0], "weak")
    def test_unmeasured_axes_are_weak_for_non_academic(self):
        self.assertEqual(score.judge({"a": None, "c": None, "d": 0.2}, "article", False)[0], "weak")
    def test_unenriched_can_never_be_core(self):
        self.assertEqual(score.judge({"a": 0.9, "c": 0.5, "d": 0.2}, "article", False)[0], "edge")
    def test_academic_type_never_weak(self):
        self.assertEqual(score.judge({"a": 0.0, "c": 0.0, "d": 1.0}, "thesis", False)[0], "edge")
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_analysis_score.py -v`
Expected: FAIL `ModuleNotFoundError`

- [ ] **Step 3: 实现**

`a` 复用 `scoring._classicness`（`PER_YEAR_CAP = 20`，已封顶 0..1），在 `score.py` 内用
`SimpleNamespace(year=..., cited_by_count=...)` 调它，别复制常数；无年份给 `None`，被富化但源无记录也给 `None`。
`b` 按 `(year - profile.year_min) / max(1, profile.year_max - profile.year_min)` 截到 `[0, 1]`，
缺年份 0.5。`c` 无 DOI 或不在 `refs` 里给 `None`；否则 `|refs[doi] ∩ union(seed_refs)| / max(1, |refs[doi]|)`。
`d = profile.type_weight.get(row.get("type") or "", 0.2)`，`ACADEMIC_TYPES` 保底 1.0。
`judge` 依规格 §16.1/§16.2：先把 `None` 当 0 参与比较；`item_type in ACADEMIC_TYPES` 保底 `edge`；
`a == 0 and c == 0` 且非学术类 → `weak`；`enriched and (a >= 0.5 or c >= 0.3)` → `core`；其余 `edge`。
`reason` 形如 `"a=0.60 c=0.00 d=1.00 citations=154 age=17"`，未测到的轴写 `a=-`。

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_analysis_score.py -v`
Expected: PASS 10 passed

- [ ] **Step 5: 提交**

```bash
git add litcli/analysis tests/test_analysis_score.py
git commit -m "feat(analysis): score items by classicness, subtree position, seed co-citation and type"
```

---

### Task 3: 集合解析

**Files:**
- Create: `litcli/analysis/resolve.py`
- Test: `tests/test_analysis_resolve.py`

**Interfaces:**
- Produces:
  - `class Ambiguous(Exception)`，属性 `candidates: list[str]`
  - `resolve(nodes: list[dict], spec: str) -> str` — 返回集合 key；`nodes` 项形如 `{"key", "name", "parent"}`

- [ ] **Step 1: 写失败测试**

```python
import unittest
from litcli.analysis.resolve import Ambiguous, resolve

NODES = [{"key": "R", "name": "燃烧", "parent": ""},
         {"key": "A", "name": "LBM", "parent": "R"},
         {"key": "B", "name": "LBM", "parent": "R"}]

class Resolve(unittest.TestCase):
    def test_key_wins(self):
        self.assertEqual(resolve(NODES, "A"), "A")
    def test_unique_name(self):
        self.assertEqual(resolve(NODES, "燃烧"), "R")
    def test_unique_path(self):
        self.assertEqual(resolve([{"key": "A", "name": "LBM", "parent": ""}], "LBM"), "A")
    def test_duplicate_name_lists_candidates(self):
        with self.assertRaises(Ambiguous) as cm:
            resolve(NODES, "LBM")
        self.assertEqual(sorted(cm.exception.candidates), ["A", "B"])
    def test_missing_exits_with_candidates(self):
        with self.assertRaises(Ambiguous) as cm:
            resolve(NODES, "NOPE")
        self.assertEqual(cm.exception.candidates, [])
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_analysis_resolve.py -v`
Expected: FAIL `ModuleNotFoundError`

- [ ] **Step 3: 实现**

顺序：精确 key → 唯一名字 → 唯一完整路径（`parent / name` 链）；同名多于一个时抛 `Ambiguous` 并把它们的路径列表放进去；
找不到也抛 `Ambiguous`（候选为空）。

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_analysis_resolve.py -v`
Expected: PASS 5 passed

- [ ] **Step 5: 提交**

```bash
git add litcli/analysis/resolve.py tests/test_analysis_resolve.py
git commit -m "feat(analysis): resolve a collection by key, unique name or unique path"
```

---

### Task 4: 快照存储

**Files:**
- Create: `litcli/analysis/store.py`
- Test: `tests/test_analysis_store.py`

**Interfaces:**
- Consumes: Task 1 的 `iter_items_raw` / `iter_collections_raw` / `library_version`。
- Produces:
  - `Store(path: Path)`，`Store.path` 可读（`cache --drop` 与统计要用）
  - `Store.ensure(backend, *, rebuild: bool = False) -> str` — 返回当前版本；版本不同即重建；损坏自动重建一次
  - `Store.items(*, include_trashed: bool = False) -> list[dict]`、`Store.collections() -> list[dict]`、`Store.meta() -> dict`
  - `Store.get_external(doi: str, *, ttl_days: int = 30) -> dict | None`、`Store.put_external(doi: str, payload: dict)`
  - `Store.drop()`、`Store.stats() -> dict`

- [ ] **Step 1: 写失败测试**

```python
import sqlite3, tempfile, unittest
from pathlib import Path
from unittest import mock
from litcli.analysis.store import Store

def fake_backend(version="1", items=None):
    b = mock.Mock()
    b.library_version.return_value = version
    b.iter_items_raw.return_value = items or [
        {"key": "K1", "data": {"key": "K1", "itemType": "journalArticle", "title": "T",
                               "date": "2001", "DOI": "10.1/x", "collections": ["C1"], "tags": []}}]
    b.iter_collections_raw.return_value = [{"key": "C1", "data": {"key": "C1", "name": "N", "parentCollection": False}}]
    return b

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "analysis.sqlite"
    def tearDown(self):
        self.dir.cleanup()

    def test_builds_and_reads(self):
        s = Store(self.path)
        self.assertEqual(s.ensure(fake_backend()), "1")
        self.assertEqual([r["key"] for r in s.items()], ["K1"])
        self.assertEqual(s.collections()[0]["name"], "N")

    def test_same_version_does_not_rebuild(self):
        s = Store(self.path); b = fake_backend()
        s.ensure(b); b.iter_items_raw.reset_mock()
        s.ensure(b)
        b.iter_items_raw.assert_not_called()

    def test_version_change_rebuilds(self):
        s = Store(self.path)
        s.ensure(fake_backend("1"))
        s.ensure(fake_backend("2", items=[]))
        self.assertEqual(s.items(), [])

    def test_corrupt_file_rebuilds_once(self):
        self.path.write_bytes(b"not a database")
        s = Store(self.path)
        self.assertEqual(s.ensure(fake_backend()), "1")

    def test_external_ttl(self):
        s = Store(self.path); s.ensure(fake_backend())
        s.put_external("10.1/x", {"cited_by": 3})
        self.assertEqual(s.get_external("10.1/x")["cited_by"], 3)
        with mock.patch("litcli.analysis.store._now", return_value=10 ** 10):
            self.assertIsNone(s.get_external("10.1/x"))
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_analysis_store.py -v`
Expected: FAIL `ModuleNotFoundError`

- [ ] **Step 3: 实现**

建库在 `path.with_suffix(".tmp")` 上做完再 `os.replace`；`PRAGMA journal_mode=WAL`。
表：`items(key PRIMARY KEY, type, title, doi, year, date_added, deleted, collections_json, tags_json, creators_json, venue)`、
`collections(key PRIMARY KEY, name, parent)`、`meta(k PRIMARY KEY, v)`、`external(doi PRIMARY KEY, cited_by, refs_json, series_json, citing_json, trend, fetched_at)`。
`ensure` 先 `library_version()`，与 `meta["version"]` 相同且库文件在即返回；`rebuild=True` 或版本不同或文件不可读都走重建：
读 meta 抛 `sqlite3.DatabaseError` 时先 `unlink` 库文件（含 `-wal`/`-shm`）再建，重建后仍坏才向上抛。
`_now()` 返回 `time.time()`，供测试打桩。
集合 `parentCollection` 为 `False` 时存空串。快照一律收回收站条目（`deleted` 列记 0/1），
`items()` 默认过滤——这样 `--include-trashed` 不用第二次重建。重建用 `iter_items_raw(include_trashed=True)`，
落库时按 `data["deleted"]` 写 `deleted` 列。`items()` 行形状是扁平的
`{"key", "type", "title", "doi", "year", "date_added", "tags", "collections"}`（从 `data` 摊平，`tags` 只留标签串）。
`year` 用 `re.search(r"\d{4}", data.get("date") or "")` 取第一个 4 位数字，取不到存空串。

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_analysis_store.py -v`
Expected: PASS 5 passed

- [ ] **Step 5: 提交**

```bash
git add litcli/analysis/store.py tests/test_analysis_store.py
git commit -m "feat(analysis): version-keyed sqlite snapshot with atomic rebuild and external ttl"
```

---

### Task 5: 渲染与尾行

**Files:**
- Create: `litcli/analysis/render.py`
- Test: `tests/test_analysis_render.py`

**Interfaces:**
- Produces:
  - `tail(scanned: int, with_doi: int, requests: dict[str, int], hits: int, *, enriched: int | None = None) -> str`
  - `item_row(row: dict, parts: dict, verdict: str, reason: str) -> dict` — JSON 行，含 `key`/`doi`/`title`/`score`/`axes`/`verdict`/`reason`/`seed_ref`
  - `table(rows: list[dict]) -> str`

- [ ] **Step 1: 写失败测试**

```python
import unittest
from litcli.analysis import render

class Render(unittest.TestCase):
    def test_tail_reports_coverage_and_budget(self):
        line = render.tail(10, 4, {"openalex": 3}, 2, enriched=1)
        self.assertIn("coverage=40%", line)
        self.assertIn("openalex=3", line)
        self.assertIn("enriched=1 needed=10", line)

    def test_row_omits_dash_for_missing_axes_in_json(self):
        row = render.item_row({"key": "K", "doi": "", "title": "T"}, {"a": None, "b": 0.5, "c": None, "d": 0.2},
                              "weak", "a=0")
        self.assertEqual(row["doi"], "")
        self.assertEqual(row["seed_ref"], "K")
        self.assertIsNone(row["axes"]["a"])

    def test_table_shows_dash_for_none(self):
        text = render.table([{"score": 0.0, "verdict": "weak", "key": "K", "cited": None,
                              "age": None, "type": "article", "co": None, "title": "T",
                              "flags": "nodoi"}])
        self.assertIn(" - ", text)
        self.assertIn("nodoi", text)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_analysis_render.py -v`
Expected: FAIL `ModuleNotFoundError`

- [ ] **Step 3: 实现**

`tail` 覆盖率取整并对 0 扫描记 0%；`requests` 按源名排序拼接；`enriched` 缺省不打印。
`item_row` 的 `seed_ref` 是 DOI 优先、否则 Zotero key。表格列固定顺序
`score verdict flags key cited age type co title`，`flags` 用 `row.get("flags", "")`（无 DOI 写 `nodoi`），
其余 `None` 显示 `-`，标题截 70 字。

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_analysis_render.py -v`
Expected: PASS 3 passed

- [ ] **Step 5: 提交**

```bash
git add litcli/analysis/render.py tests/test_analysis_render.py
git commit -m "feat(analysis): render evidence rows and the coverage/budget tail"
```

---

### Task 6: 外部回声与额度

**Files:**
- Create: `litcli/analysis/external.py`
- Test: `tests/test_analysis_external.py`

**Interfaces:**
- Consumes: `transport.client()`、`Store.get_external`/`put_external`。
- Produces:
  - `class Budget(caps: dict[str, int])`，`consume(source: str) -> bool`、`spent() -> dict[str, int]`、`hit_cap: bool`
  - `PAYLOAD_TIMEOUT = 15.0`
  - `fetch_work(doi: str, budget: Budget) -> dict | None` — 返回 `{"cited_by", "series", "citing", "trend", "refs"}`
  - `trend(series: dict[str, int], current_year: int) -> str` — `growth` / `flat` / `decay` / `unknown`

- [ ] **Step 1: 写失败测试**

```python
import json, unittest
from unittest import mock
from litcli.analysis import external

WORK = {"cited_by_count": 154,
        "counts_by_year": [{"year": y, "cited_by_count": 1} for y in range(2010, 2021)]
                        + [{"year": y, "cited_by_count": 10} for y in range(2021, 2026)],
        "referenced_works": ["https://openalex.org/W1"],
        "cited_by_api_url": "https://api.openalex.org/works?filter=cites:W9&per-page=3",
        "publication_year": 2009}

def client_returning(payload, status=200):
    resp = mock.Mock(status_code=status)
    resp.json.return_value = payload
    c = mock.Mock(); c.get.return_value = resp
    return c

class External(unittest.TestCase):
    def test_budget_stops_at_cap(self):
        b = external.Budget({"openalex": 1})
        self.assertTrue(b.consume("openalex"))
        self.assertFalse(b.consume("openalex"))
        self.assertTrue(b.hit_cap)

    def test_trend_thresholds(self):
        up = {str(y): 10 for y in range(2021, 2026)} | {str(y): 2 for y in range(2016, 2021)}
        self.assertEqual(external.trend(up, 2026), "growth")
        self.assertEqual(external.trend({}, 2026), "unknown")

    def test_fetch_work_builds_payload(self):
        with mock.patch.object(external.transport, "client", return_value=client_returning(WORK)):
            out = external.fetch_work("10.1/x", external.Budget({"openalex": 5}))
        self.assertEqual(out["cited_by"], 154)
        self.assertEqual(out["trend"], "growth")
        self.assertEqual(out["series"]["2025"], 10)
        self.assertEqual(out["refs"], ["W1"])

    def test_capped_source_returns_none(self):
        b = external.Budget({"openalex": 0})
        self.assertIsNone(external.fetch_work("10.1/x", b))

    def test_missing_citing_url_skips_the_second_request(self):
        work = {k: v for k, v in WORK.items() if k != "cited_by_api_url"}
        c = client_returning(work)
        with mock.patch.object(external.transport, "client", return_value=c):
            out = external.fetch_work("10.1/x", external.Budget({"openalex": 5}))
        self.assertEqual(c.get.call_count, 1)
        self.assertEqual(out["citing"], [])

    def test_network_error_returns_none(self):
        c = mock.Mock(); c.get.side_effect = OSError("down")
        b = external.Budget({"openalex": 5})
        with mock.patch.object(external.transport, "client", return_value=c):
            self.assertIsNone(external.fetch_work("10.1/x", b))
        self.assertEqual(b.spent(), {"openalex": 1})
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_analysis_external.py -v`
Expected: FAIL `ModuleNotFoundError`

- [ ] **Step 3: 实现**

用 `client = transport.client()` 取客户端（不写 `with`，测试桩是普通 `Mock`），`get(..., timeout=PAYLOAD_TIMEOUT)`。
`fetch_work` 先 `consume("openalex")`（额度用光直接 `None`，不花请求），
`GET https://api.openalex.org/works/doi:<doi>?select=cited_by_count,counts_by_year,referenced_works,cited_by_api_url`；
非 200 返回 `None`。`series` 由 `counts_by_year` 折成 `{年: 数}`，`refs` 取 `referenced_works` 的 OpenAlex 短 id（`W…` 尾段）
作为字符串集合——`c` 轴按它算交集，所以两个源必须同一形状；`citing` 取施引接口前 3 条题名；
OpenAlex 无 `cited_by_api_url` 时不发第二个请求、`citing` 为空（§16.5 的 S2 回退只在 OpenAlex 有记录而施引接口缺数据时启用，
计数仍记在 `semantic_scholar` 名下）。`trend` 按规格 §16.6：两窗口均值比，分母 0 时全 0 记 `unknown`。
任何网络异常都吞成 `None` 而不是抛出（额度已花，照实计入 `spent()`）。

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_analysis_external.py -v`
Expected: PASS 6 passed

- [ ] **Step 5: 提交**

```bash
git add litcli/analysis/external.py tests/test_analysis_external.py
git commit -m "feat(analysis): fetch citation echoes under a per-source budget"
```

---

### Task 7: `analyze tree` 与 `analyze tags`

**Files:**
- Create: `litcli/commands/analyze/__init__.py`、`litcli/commands/analyze/cmd.py`、`litcli/commands/analyze/tree.py`、`litcli/commands/analyze/tags.py`
- Test: `tests/test_analyze_tree_tags.py`

**Interfaces:**
- Consumes: `Store.ensure`、`Store.items`、`Store.collections`、`config.get_backend`、`render.tail`。
- Produces:
  - `cmd.shared(cfg, args) -> tuple[Store, object]` — 取 zotero 后端、`ensure_running()`、
    用 `paths._data_dir() / "analysis.sqlite"` 的 `Store.ensure(backend, rebuild=getattr(args, "rebuild", False))`；
    返回 `(store, backend)`。Zotero 未运行由 `ensure_running` 抛出、由 `cli` 转成退出码 2。
  - `tree.run(store, args) -> int`、`tree.cmd(cfg, args) -> int`（后者 = `shared` + `run`）
  - `tags.run(store, args) -> int`、`tags.cmd(cfg, args) -> int`

  之后每个命令模块都是同一个形状：`run` 收已建好的快照便于测试，`cmd` 是 CLI 入口。

- [ ] **Step 1: 写失败测试**

```python
import tempfile, unittest
from pathlib import Path
from unittest import mock
from litcli.analysis.store import Store
from litcli.commands.analyze import tree, tags

ITEMS = [
    {"key": "K1", "data": {"key": "K1", "itemType": "journalArticle", "title": "A", "date": "2001",
                           "collections": ["C1"], "tags": [{"tag": "#nosource", "type": 0}, {"tag": "LBM", "type": 1}],
                           "dateAdded": "2020-01-01"}},
    {"key": "K2", "data": {"key": "K2", "itemType": "journalArticle", "title": "B", "date": "2002",
                           "collections": ["C1", "C2"], "tags": [], "dateAdded": "2021-01-01"}},
]
COLLS = [{"key": "C1", "data": {"key": "C1", "name": "燃烧", "parentCollection": False}},
         {"key": "C2", "data": {"key": "C2", "name": "精神", "parentCollection": False}}]

def store():
    d = tempfile.TemporaryDirectory(); p = Path(d.name) / "a.sqlite"
    b = mock.Mock(); b.library_version.return_value = "1"
    b.iter_items_raw.return_value = ITEMS; b.iter_collections_raw.return_value = COLLS
    s = Store(p); s.ensure(b); return s, d

class TreeCmd(unittest.TestCase):
    def test_tree_reports_cross_root_multi(self):
        s, d = store()
        with mock.patch("builtins.print") as pr:
            self.assertEqual(tree.run(s, mock.Mock()), 0)
        text = "\n".join(str(c.args[0]) for c in pr.call_args_list)
        self.assertIn("multi-collection=1", text)
    def test_empty_library_exits_zero(self):
        s, d = store(); s.items = lambda **kw: []
        with mock.patch("builtins.print"):
            self.assertEqual(tree.run(s, mock.Mock()), 0)

class TagsCmd(unittest.TestCase):
    def test_tags_split_workflow_and_automatic(self):
        s, d = store()
        with mock.patch("builtins.print") as pr:
            tags.run(s, mock.Mock(all_tags=False))
        text = "\n".join(str(c.args[0]) for c in pr.call_args_list)
        self.assertIn("#nosource", text)
        self.assertIn("untagged=1", text)
        self.assertNotIn("LBM", text)          # automatic, excluded by default
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_analyze_tree_tags.py -v`
Expected: FAIL `ModuleNotFoundError`

- [ ] **Step 3: 实现**

两者都从 `store.items(include_trashed=getattr(args, "include_trashed", False))` 取数。
`tree.run` 以根为起点递归，行格式 `key  条目(含子树)=N  子树=M  最新入库=D  name`；结尾汇总
`collections=N items=N multi-collection=N standalone=N`；空库打 `[empty library]` 退 0。
`tags.run` 按频次降序，workflow 由前缀 `#`、`/`、`⛔` 判定，`--all-tags` 才含 `type == 1`；
结尾 `tags=N untagged=N untagged-share=X%`。两者都接 `render.tail`。

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_analyze_tree_tags.py -v`
Expected: PASS 3 passed

- [ ] **Step 5: 提交**

```bash
git add litcli/commands/analyze tests/test_analyze_tree_tags.py
git commit -m "feat(analyze): tree and tag reports over the snapshot"
```

---

### Task 8: `analyze items`

**Files:**
- Create: `litcli/commands/analyze/items.py`
- Test: `tests/test_analyze_items.py`

**Interfaces:**
- Consumes: Task 2 的 `score.axes`/`score.judge`/`score.total`、Task 3 的 `resolve`、Task 6 的 `external`、Task 5 的 `render`。
- Produces: `items.run(store, backend, args) -> int`、`items.cmd(cfg, args) -> int`（同 Task 7 的两段式）。

- [ ] **Step 1: 写失败测试**

```python
import tempfile, unittest
from pathlib import Path
from unittest import mock
from litcli.analysis.store import Store
from litcli.commands.analyze import items

ITEMS = [{"key": f"K{i}", "data": {"key": f"K{i}", "itemType": "journalArticle", "title": f"T{i}",
                                   "date": "2000", "DOI": f"10.1/{i}", "collections": ["C1"], "tags": []}}
         for i in range(3)]
ITEMS.append({"key": "K3", "data": {"key": "K3", "itemType": "journalArticle", "title": "T3",
                                    "date": "1999", "collections": ["C1"], "tags": []}})
COLLS = [{"key": "C1", "data": {"key": "C1", "name": "LBM", "parentCollection": False}}]

def store():
    d = tempfile.TemporaryDirectory(); p = Path(d.name) / "a.sqlite"
    b = mock.Mock(); b.library_version.return_value = "1"
    b.iter_items_raw.return_value = ITEMS; b.iter_collections_raw.return_value = COLLS
    s = Store(p); s.ensure(b); return s, d

class ItemsCmd(unittest.TestCase):
    def test_seed_pinned_first_and_nodoi_marked(self):
        s, d = store()
        args = mock.Mock(collection="LBM", seed=["K0"], effort="low", limit=10,
                         format="table", out=None, include_trashed=False)
        with mock.patch("litcli.analysis.external.fetch_work", return_value=None), \
             mock.patch("builtins.print") as pr:
            self.assertEqual(items.run(s, mock.Mock(), args), 0)
        text = "\n".join(str(c.args[0]) for c in pr.call_args_list)
        self.assertLess(text.index("K0"), text.index("K1"))
        self.assertIn("seed", text)
        self.assertIn("nodoi", text)              # K3 无 DOI
    def test_unknown_collection_exits_two(self):
        s, d = store()
        args = mock.Mock(collection="NOPE", seed=[], effort="low", limit=10,
                         format="table", out=None, include_trashed=False)
        with mock.patch("builtins.print"):
            self.assertEqual(items.run(s, mock.Mock(), args), 2)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_analyze_items.py -v`
Expected: FAIL `ModuleNotFoundError`

- [ ] **Step 3: 实现**

解析集合（`Ambiguous` → 打印候选、退 2）→ 取子树条目 → 种子解析（`10.` 前缀或含 `/` 记 DOI，否则当 key）/置顶 →
按 `(d, b)` 降序富化（取回 `cited_by` 就写进临时行的 `cited_by_count`），到 `effort` 上限停并记 `budget` →
对每行算 `axes`/`judge`/`total` →
排序（种子 → 分数降 → key）→ `--format json` 打 `render.item_row`，否则 `render.table`；结尾 `render.tail`。
种子行的 `verdict` 固定写 `seed`、理由写 `seed=<ref>`，不做判断也不参与排序比较。
种子的 `refs` 从 `store.get_external(seed_doi)` 取，缓存缺失就先 `external.fetch_work` 补一次；
无 DOI 的种子标 `seed-nodoi`、不进 `seed_refs`（§16.3）。
外部模块按 `from ..analysis import external` 导入（测试要 patch `external.fetch_work` 这个名字）。`--out` 写文件。
子树内零条退 1 并打印 `matched 0`。

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_analyze_items.py -v`
Expected: PASS 2 passed

- [ ] **Step 5: 提交**

```bash
git add litcli/commands/analyze/items.py tests/test_analyze_items.py
git commit -m "feat(analyze): rank a subtree by evidence with seeds and a budget"
```

---

### Task 9: `analyze dupes`、`analyze citations`、`analyze cache`

**Files:**
- Create: `litcli/commands/analyze/dupes.py`、`litcli/commands/analyze/citations.py`、`litcli/commands/analyze/cache.py`
- Test: `tests/test_analyze_rest.py`

**Interfaces:**
- Consumes: `aggregate.norm_doi`/`norm_title`、`external.fetch_work`、`render.tail`、`Store.stats`/`drop`/`get_external`/`put_external`。
- Produces: `dupes.run(store, args) -> int`、`citations.run(store, backend, args) -> int`、
  `cache.run(store, backend, args) -> int`；三者各有同名 `cmd` 入口。

- [ ] **Step 1: 写失败测试**

```python
import tempfile, unittest
from pathlib import Path
from unittest import mock
from litcli.analysis.store import Store
from litcli.commands.analyze import cache, citations, dupes

ITEMS = [{"key": "A", "data": {"key": "A", "itemType": "journalArticle", "title": "Same", "date": "2001", "DOI": "10.1/x", "collections": ["C1"], "tags": []}},
         {"key": "B", "data": {"key": "B", "itemType": "journalArticle", "title": "Same", "date": "2001", "DOI": "10.1/X", "collections": ["C1"], "tags": []}},
         {"key": "C", "data": {"key": "C", "itemType": "journalArticle", "title": "NoDoi", "date": "2003", "collections": ["C1"], "tags": []}}]
COLLS = [{"key": "C1", "data": {"key": "C1", "name": "N", "parentCollection": False}}]

def store():
    d = tempfile.TemporaryDirectory(); p = Path(d.name) / "a.sqlite"
    b = mock.Mock(); b.library_version.return_value = "1"
    b.iter_items_raw.return_value = ITEMS; b.iter_collections_raw.return_value = COLLS
    s = Store(p); s.ensure(b); return s, d

class DupesCmd(unittest.TestCase):
    def test_same_doi_different_case_groups(self):
        s, d = store()
        with mock.patch("builtins.print") as pr:
            self.assertEqual(dupes.run(s, mock.Mock(format="table", out=None)), 0)
        text = "\n".join(str(c.args[0]) for c in pr.call_args_list)
        self.assertIn("A", text); self.assertIn("B", text)

    def test_no_duplicates_exits_one(self):
        s, d = store(); s.items = lambda **kw: ITEMS[2:]
        with mock.patch("builtins.print"):
            self.assertEqual(dupes.run(s, mock.Mock(format="table", out=None)), 1)

class CitationsCmd(unittest.TestCase):
    def test_reports_doi_coverage_and_skips_nodoi(self):
        s, d = store()
        args = mock.Mock(collection="N", effort="low", limit=10, format="table", out=None)
        with mock.patch("builtins.print") as pr, \
             mock.patch("litcli.analysis.external.fetch_work", return_value={"cited_by": 7, "trend": "flat", "citing": []}) as fw:
            self.assertEqual(citations.run(s, mock.Mock(), args), 0)
        self.assertEqual(fw.call_count, 2)          # C 无 DOI，不查
        self.assertIn("coverage=67%", "\n".join(str(c.args[0]) for c in pr.call_args_list))

class CacheCmd(unittest.TestCase):
    def test_stats_reports_counts(self):
        s, d = store()
        with mock.patch("builtins.print") as pr:
            self.assertEqual(cache.run(s, mock.Mock(), mock.Mock(stats=True, drop=False, rebuild=False)), 0)
        self.assertIn("items=3", str(pr.call_args_list[0].args[0]))

    def test_drop_removes_file(self):
        s, d = store()
        with mock.patch("builtins.print"):
            cache.run(s, mock.Mock(), mock.Mock(stats=False, drop=True, rebuild=False))
        self.assertFalse(s.path.exists())

    def test_rebuild_rebuilds_and_reports_version(self):
        s, d = store(); b = mock.Mock(); b.library_version.return_value = "9"
        b.iter_items_raw.return_value = ITEMS; b.iter_collections_raw.return_value = COLLS
        with mock.patch("builtins.print") as pr:
            self.assertEqual(cache.run(s, b, mock.Mock(stats=False, drop=False, rebuild=True)), 0)
        self.assertIn("version=9", str(pr.call_args_list[0].args[0]))
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_analyze_rest.py -v`
Expected: FAIL `ModuleNotFoundError`

- [ ] **Step 3: 实现**

`dupes`：先按 `norm_doi`、再按 `norm_title + 首作者` 分组，只输出成员 ≥2 的组，每组头条数后列 key、集合路径、类型、入库日；
零组退 1。
`citations`：解析集合（同 Task 8），只对有 DOI 的行经 `external.fetch_work` 富化（命中预算即停），
输出被引/近 5 年施引/趋势/前 3 施引标题，结尾用 `render.tail` 报 DOI 覆盖率；集合内无条目退 1。
`cache`：`--stats`（无旗标时的默认）打 `items=/collections=/external=/built=/version=`；
`--drop` 删主库及 `-wal`/`-shm`；`--rebuild` 先 `store.drop()` 再 `store.ensure(backend, rebuild=True)`，报新版本号。
规格 §6.6 是三条互斥旗标，`add_mutually_exclusive_group()`。

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_analyze_rest.py -v`
Expected: PASS 5 passed

- [ ] **Step 5: 提交**

```bash
git add litcli/commands/analyze tests/test_analyze_rest.py
git commit -m "feat(analyze): duplicate, citation-echo and snapshot-cache reports"
```

---

### Task 10: 参数面、派发与文档

**Files:**
- Create: `litcli/commands/parser/analyze.py`、`docs/analyze.md`、`docs/analyze.en.md`
- Modify: `litcli/commands/parser/__init__.py`、`litcli/cli.py`、`skills/litcli/SKILL.md`、`AGENTS.md`、
  `tests/test_cli_surface.py`（`EXPECTED` 加 `"analyze"`，`EXPECTED_PARENTS` 加六个子命令）
- Test: `tests/test_analyze_cli.py`、`tests/test_cli_surface.py`、`tests/test_skill_commands.py`

**Interfaces:**
- Consumes: Task 7/8/9 的 `cmd` 入口。
- Produces: `add_analyze(sub)`；`cli._ANALYZE_COMMANDS`，并登记进 `cli._DISPATCH`
  （`"analyze": (_ANALYZE_COMMANDS, "analysis_cmd")`）。

- [ ] **Step 1: 写失败测试**

```python
import unittest
from litcli.cli import build_parser

class Cli(unittest.TestCase):
    def test_analyze_subcommands_registered(self):
        p = build_parser()
        ns = p.parse_args(["analyze", "items", "LBM", "--seed", "K1", "--format", "json"])
        self.assertEqual(ns.analysis_cmd, "items")
        self.assertEqual(ns.collection, "LBM")
    def test_tree_takes_no_collection(self):
        self.assertEqual(build_parser().parse_args(["analyze", "tree"]).analysis_cmd, "tree")
    def test_cache_flags_are_mutually_exclusive(self):
        p = build_parser()
        self.assertTrue(p.parse_args(["analyze", "cache", "--stats"]).stats)
        with self.assertRaises(SystemExit):
            p.parse_args(["analyze", "cache", "--drop", "--rebuild"])
    def test_json_row_doi_is_a_survey_seed(self):
        p = build_parser()
        ns = p.parse_args(["survey", "new", "porous media", "--seed", "10.1/x"])
        self.assertEqual(ns.seed, ["10.1/x"])          # 规格 §16.4 的契约锚点
```

- [ ] **Step 2: 跑测试确认失败**

Run: `pytest tests/test_analyze_cli.py -v`
Expected: FAIL `SystemExit 2`（未知子命令）

- [ ] **Step 3: 实现**

`add_analyze` 注册 `tree`/`items`/`dupes`/`tags`/`citations`/`cache`；`items` 与 `citations` 收 `collection`，
`items` 收可重复 `--seed`。公共旗标 `--format table|json`、`--out`、`--no-cache`、`--include-trashed`
放进一个 `_common(p)` 辅助函数并**挂到每个子解析器上**（argparse 的父级选项在子命令之后就解析不到，
所以不能只挂在 `analyze` 上）；`items`/`citations` 另外带 `--effort`（`low|medium|high|max`，默认 `medium`）与 `--limit`（默认 100），
`cache` 带互斥的 `--stats`/`--drop`/`--rebuild`（默认 `--stats`）。
`cli.py` 加 `_ANALYZE_COMMANDS`（值分别是 `tree.cmd` 等六个 `cmd`），并在 `_DISPATCH` 加
`"analyze": (_ANALYZE_COMMANDS, "analysis_cmd")`——形状照 `"data"` 那行。
文档写命令、口径、覆盖率与额度含义；`SKILL.md` 加命令表条目；`AGENTS.md` 子系统节加 `analyze` 一行。

- [ ] **Step 4: 跑测试确认通过**

Run: `pytest tests/test_analyze_cli.py tests/test_cli_surface.py tests/test_skill_commands.py -v`
Expected: 三文件全绿；`test_cli_surface` 里 `analyze` 的 `--help`、退出码与 skill 表同步都覆盖到

- [ ] **Step 5: 提交**

```bash
git add litcli/commands/parser litcli/cli.py docs/analyze.md docs/analyze.en.md skills/litcli/SKILL.md AGENTS.md tests/test_analyze_cli.py
git commit -m "feat(analyze): wire the command family, its flags and its docs"
```

---

### Task 11: 全族冒烟与收尾

**Files:**
- Modify: `tests/test_analyze_items.py`（空子树、坏年份、只读三例）
- Test: 全量 `pytest`

- [ ] **Step 1: 补边界与只读测试**

在 `test_analyze_items.py` 加三例：空子树 `items.run` 与 `citations.run` 都退 1 并打印 `matched 0`；
`date: "Junk"`（取不出 4 位年份）的行按缺年份处理：`a is None`、`b == 0.5`、排到尾部、结论不为 `core`；
把后端换成 `mock.Mock(spec=["iter_items_raw", "iter_collections_raw", "library_version", "ensure_running"])`
重建快照后跑 `tree.run` 与 `items.run`，断言 `not hasattr(b, "add")` 等四个写方法（规格 §12）——
用 `mock.Mock(spec=...)` 才验得出来，普通 `Mock` 任意属性都有。

- [ ] **Step 2: 跑全量**

Run: `pytest -q`
Expected: 全绿（既有全量 + 新增），无新增 warning

- [ ] **Step 3: 本机真库人工核对**

Run: `./bin/litcli analyze tree | head -20`、`./bin/litcli analyze items LBM --limit 10`、`./bin/litcli analyze citations LBM --limit 5`
Expected: 树与集合数对得上（407），LBM 前 10 条是奠基/综述类，尾行有 coverage 与 requests

- [ ] **Step 4: 提交**

```bash
git add tests/test_analyze_items.py
git commit -m "test(analyze): pin empty-subtree and bad-year behaviour"
```
