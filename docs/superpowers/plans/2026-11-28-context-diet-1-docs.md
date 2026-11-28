# Context Diet, Part 1 — Fact Layering (docs) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move every per-backend fact out of the always-loaded `AGENTS.md` and the two READMEs into one
opt-in file per backend, leaving an index table behind that a test keeps in sync with the registry.

**Architecture:** Three layers, one fact in one place: `AGENTS.md` holds a table (backend → module → base
class → gate → capability); `docs/backends/<name>.md` (+ `.en.md`) holds the mechanism for that one backend;
the module docstring holds why the file is shaped that way. `tests/test_agents_docs.py` compares the table and
the doc set against `config._registry()` in both directions, so neither can drift silently.

**Tech Stack:** Python 3.12, unittest, ruff, tiktoken (token counting), `argparse`-free static scripts.

**Spec:** `docs/superpowers/specs/2026-11-28-context-diet-design.md`

## Global Constraints

- All edits stay in this checkout; do not push.
- Every `.py` text is English. Docs are Chinese, and every `README*.md` / `docs/**` file has an English twin
  (`README.en.md`, `docs/x.en.md`) created in the same commit.
- Budgets are `cl100k_base` tokens measured by `scripts/context_cost.py`; nobody hand-counts.
- Test runner is `python3 -m unittest`, never pytest.
- `ruff check litcli tests` must stay clean.
- Do not change CLI surface anywhere in this part.
- The backend set is `config._registry()`: `zotero_local`, `arxiv`, `crossref`, `openalex`, `openlibrary`,
  `uspto`, `cnki`, `douban`, `scihub`, `zlibrary`, `doaj`, `europepmc`, `doab`, `zenodo`, `semanticscholar`,
  `opencitations`, `acm`, `aiaa`, `aip`, `aps`, `cambridge`, `ieee`, `iop`, `sciencedirect`, `springer`,
  `tandf`, `wiley`.

## Review Focus

1. **A backend added later with no doc and no table row** — a reviewer must see `test_agents_docs` fail.
2. **`Gate:` written as a synonym** (`cloudflare` for `cf`) — the pin is equality, and a synonym silently
   un-pins it.
3. **English twin missing for one file only** — the pairing test must name the file, not fail generically.
4. **A fact deleted in the move rather than relocated** — spot-check the four facts the spec calls out
   (sciencedirect `CPE00001`, wiley TDM (`tdm_token`), springer three-page probe / `sim-inst-token`,
   cambridge product-id→DOI) survive in the new doc.
5. **`AGENTS.md` losing the "add a backend" recipe** — the five steps must survive in `docs/contributing.md`
   with `_PUBLISHER_SPECS` and `_OPTIONAL_BACKENDS` named, and `AGENTS.md` must link to it.

---

### Task 1: Cost measurement tool and its budget

**Files:**
- Create: `scripts/context_cost.py`
- Create: `scripts/context_budget.toml`
- Modify: `pyproject.toml`'s `dev` extras
- Test: `tests/test_context_cost.py`

**Interfaces:**
- Produces: `context_cost.measure(path: Path) -> int` (cl100k tokens), `context_cost.violations(root: Path,
  budget: dict) -> list[str]` (one message per over-budget file, empty when within budget), and the CLI
  `python3 scripts/context_cost.py --check [--root R]` (exit 0 clean, 1 on any violation).

- [ ] **Step 1: Add the dependency and write the failing test**

Add to `pyproject.toml`'s `dev` extras:

```toml
dev = ["build>=1.2,<2", "ruff==0.17.3", "pyinstaller>=6.10,<7", "tiktoken>=0.7,<1"]
```

```python
# tests/test_context_cost.py
import importlib.util, pathlib, sys, tempfile, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("context_cost", ROOT / "scripts/context_cost.py")
cc = importlib.util.module_from_spec(spec); spec.loader.exec_module(cc)

class MeasureTest(unittest.TestCase):
    def test_counts_tokens_not_bytes(self):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write("x = 1\n")
        self.assertLess(cc.measure(pathlib.Path(f.name)), 10)

class ViolationsTest(unittest.TestCase):
    def test_reports_each_file_over_its_limit(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "big.py"
            p.write_text("a = 1\n" * 500)
            out = cc.violations(pathlib.Path(d), {"source": 50, "test": 50, "exceptions": {}})
        self.assertEqual(len(out), 1)
        self.assertIn("big.py", out[0])

    def test_exception_raises_that_files_limit(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "tests" / "x.py"
            p.parent.mkdir(); p.write_text("a = 1\n" * 500)
            out = cc.violations(pathlib.Path(d), {"source": 50, "test": 50,
                                                  "exceptions": {"tests/x.py": 9000}})
        self.assertEqual(out, [])
```

- [ ] **Step 2: Run it and watch it fail**

Run: `python3 -m unittest tests.test_context_cost -v`
Expected: FAIL — `scripts/context_cost.py` does not exist.

- [ ] **Step 3: Write the tool**

`scripts/context_cost.py`:

- `_enc()` lazily returns `tiktoken.get_encoding("cl100k_base")`; if the import fails, `raise SystemExit`
  with `"context_cost needs tiktoken: python3 -m pip install -e '.[dev]'"`.
- `measure(path) -> int` returns `len(_enc().encode(path.read_text(encoding="utf-8")))`.
- `violations(root, budget)` globs `litcli/**/*.py`, `tests/**/*.py`, and every path named in
  `budget["docs"]` (a list of globs: `AGENTS.md`, `README.md`, `README.en.md`, `skills/litcli/SKILL.md`,
  `config.example.toml`, `docs/backends/*.md`); picks the limit from `exceptions` (exact relative path) else
  `budget["test"]` for `tests/` else `budget["source"]`; returns
  `f"{rel}: {n} tokens > {limit}"` per offender, sorted.
- CLI: `--check` prints each violation to stderr as `[over budget] <message>` and exits 1, else prints
  `all {k} files within budget` and exits 0.

`scripts/context_budget.toml` — the frozen numbers from the spec:

```toml
source = 6000
test = 8000
docs = ["AGENTS.md", "README.md", "README.en.md", "skills/litcli/SKILL.md",
        "config.example.toml", "docs/backends/*.md"]
[exceptions]
"litcli/backends/_gated.py" = 8000
"tests/test_gated_sites.py" = 10000
"README.md" = 18000
"README.en.md" = 20000
"docs/backends/README.md" = 1500
"docs/backends/README.en.md" = 1500
"AGENTS.md" = 3000
```

Note: `docs/backends/*.md` matches the two index files too, so they carry explicit exceptions.

- [ ] **Step 4: Run the tests**

Run: `python3 -m unittest tests.test_context_cost -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Confirm the real tree against the budget and record what is red**

Run: `python3 scripts/context_cost.py --check`
Expected: exit 1 with 12 violations — eight over-limit `.py` files (`browser.py`, `browser_broker.py`,
`commands/fetch.py`, `commands/survey.py`, `test_browser.py`, `test_browser_broker.py`,
`test_cli_helpers.py`, `test_survey_run.py`) plus `AGENTS.md`, `skills/litcli/SKILL.md`, `README.md`,
`README.en.md`. Save the output to compare against at the end of this part.

- [ ] **Step 6: Commit**

```bash
git add scripts/context_cost.py scripts/context_budget.toml tests/test_context_cost.py pyproject.toml
git commit -m "chore(context): add the token-budget checker"
```

---

### Task 2: Backend index generator and a first doc to prove the shape

**Files:**
- Create: `scripts/docs_index.py`
- Create: `docs/backends/README.md`, `docs/backends/README.en.md`
- Create: `docs/backends/sciencedirect.md`, `docs/backends/sciencedirect.en.md`
- Test: `tests/test_backend_docs.py`

**Interfaces:**
- Produces: `docs_index.rows() -> list[str]` (one markdown row per registry entry, columns
  name / Gate / Key / capability, registry order), `docs_index.facts(name) -> tuple[str, str]`
  (the `Gate` and `Key` values derived from the class), and the CLI
  `python3 scripts/docs_index.py --write` (rewrites both index files).
- `facts()` rule: for a `GatedBackend` subclass, `Gate` is `cls.GATE_KIND` and `Key` is `cls.KEY_FORMS`
  (class wins, so a doc cannot disagree with the code); for anything else both are read back from the
  backend's own doc file's two pinned lines, so the index can never disagree with the docs. A doc that does
  not exist yet yields `("none", "—")` — tasks 2 and 3 write docs in stages and the placeholder keeps the
  index renderable between them. `docs_index` needs only `config` and the docs tree: no network, no
  instantiation.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_backend_docs.py
import importlib.util, pathlib, unittest
from litcli import config
ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("docs_index", ROOT / "scripts/docs_index.py")
di = importlib.util.module_from_spec(spec); spec.loader.exec_module(di)

class IndexTest(unittest.TestCase):
    def test_one_row_per_registry_entry_in_registry_order(self):
        names = [r.split("|")[1].strip().strip("`") for r in di.rows()[2:]]
        self.assertEqual(names, list(config._registry()))

    def test_a_gated_backend_row_reports_its_gate_kind(self):
        from litcli.backends.sciencedirect import ScienceDirectBackend
        gate, key = di.facts("sciencedirect")
        self.assertEqual(gate, ScienceDirectBackend.GATE_KIND)
        self.assertEqual(key, ScienceDirectBackend.KEY_FORMS)

    def test_an_ungated_backend_reports_none(self):
        self.assertEqual(di.facts("crossref")[0], "none")
```

- [ ] **Step 2: Run and watch it fail**

Run: `python3 -m unittest tests.test_backend_docs -v`
Expected: FAIL — `scripts/docs_index.py` missing.

- [ ] **Step 3: Write the generator**

`scripts/docs_index.py`: `facts()` as specified; `rows()` returns header (`| Backend | Gate | Key | Capability |`,
`|---|---|---|---|`) followed by one row per `config._registry()` item, capability from
`",".join(sorted(cls.capabilities))`; `--write` renders `rows()` into `docs/backends/README.md` under the
heading `# Backend reference (index)` and into `docs/backends/README.en.md` under `# Backend reference (index)`,
each followed by one line linking the sibling language file. The script must run with `sys.path` pointing at
the repo root so `litcli` imports.

- [ ] **Step 4: Write `docs/backends/sciencedirect.md` and its `.en.md`**

Both open with the two pinned lines, then the mechanism. Chinese version:

```markdown
Gate: cf
Key: a DOI or an article URL

# ScienceDirect

`10.1016/` 前缀的订阅全文，只读，只按 DOI / `PII:<id>` / 裸 PII / 整条 URL 解析，归一为 `pii:<ID>`。

- 未认证会话被 `X-ARTICLE-REDIRECT` 静默改写成 `/abs/`，只余题录——正常降级，不是错误。
- 页面被 Cloudflare 拦时是 403 + `cf-mitigated: challenge` + 正文 `Are you a robot` / `__cf_chl` /
  `CPE00001`；`challenge-platform` 不算，正常页面也带那脚本。这是站点对无 JS 客户端的验人，不是 IP 被拒。
- 服务出来的页面没有 `pdfUrl` 键：有权限时给 `/pdfft?md5=…&pid=…` 锚点，md5 是会话级短时令；相关文献
  卡片也带 `pdfft`，只认 PII 对得上的那条。
- PDF 另有第二道验收关（`craft/challenge/pdf`、`cra-ch-clearance`），页面级会话不足以让裸客户端取到
  `%PDF`，`fetch` 走后端自己的会话下载，被拦时报出链接。
- 会话靠 `cookie` + `user_agent` 成对携带：清关 Cookie 同时绑 UA 与出口 IP，寿命分钟到小时级，只给
  cookie 会在构造时报错。该区不认无头浏览器（2026-11-24 实测），只认可见浏览器里拿到的那份。
- 开放存档（bronze）文章没有 `pdfft` 锚点，给的是 `/am/pii/…` 接受稿链接：`fetch` 认它，按落地地址取字节。
- `fetch` 只对 `10.1016/` 自动试一次；配置了 `[backends.sciencedirect]` 才对所有 DOI 参与。
- 合规：只取机构已订阅的正文，单 DOI、低频。
```

English version mirrors it (same bullets, same facts, English).

- [ ] **Step 5: Generate the index and run the tests**

Run: `python3 scripts/docs_index.py --write && python3 -m unittest tests.test_backend_docs -v`
Expected: PASS (2 tests); `docs/backends/README.md` now has 27 backend rows.

- [ ] **Step 6: Commit**

```bash
git add scripts/docs_index.py docs/backends tests/test_backend_docs.py
git commit -m "docs(backends): add the per-backend reference and its index generator"
```

---

### Task 3: The remaining 26 backend docs

**Files:**
- Create: `docs/backends/<name>.md` and `.en.md` for every registry entry except `sciencedirect`
  (26 × 2 files)

**Interfaces:**
- Consumes: the shape proven in Task 2 — two pinned lines, then the mechanism; `Gate` matches
  `GATE_KIND` for a `GatedBackend` subclass, `Key` matches `KEY_FORMS`.

- [ ] **Step 1: Write the 16 non-publisher docs**

`zotero_local`, `arxiv`, `crossref`, `openalex`, `openlibrary`, `uspto`, `cnki`, `douban`, `scihub`,
`zlibrary`, `doaj`, `europepmc`, `doab`, `zenodo`, `semanticscholar`, `opencitations` — Chinese and English
each. Gates: `cnki` `browser`, `scihub` `ddos-guard`, `zlibrary` `browser`, `doab` `anubis`, all others
`none`. Content comes from the current `AGENTS.md` lines plus each module's docstring; keep the trap facts
(`cnki` `kw` needs `*` and a visible browser; `douban` `__DATA__` and `innerText` newlines; `zlibrary`
front-host rotation and the quota; `doab` `/rest` refuses bare clients; `europepmc` Turnstile plus its
`authorString` parse; `opencitations` DOI-pairs only; `arxiv` 429 handling).

- [ ] **Step 2: Write the 10 remaining publisher docs**

`acm`, `aiaa`, `aip`, `aps`, `cambridge`, `ieee`, `iop`, `springer`, `tandf`, `wiley` — Chinese and English
each. Gates: `ieee` `waf`, all others `cf` except `springer` and `cambridge` which carry `cf` in code but are
documented for their no-Cloudflare page behaviour — where code and behaviour disagree the `Gate:` line
follows the code and the body explains it.

Carry forward, verbatim in substance: `wiley` `tdm_token` (`api.wiley.com/onlinemedia/…`, bypasses Cloudflare,
PDF 401/403 when unsubscribed, page path still tried first, `pdfdirect` rewrite), `springer` three page types
(`/article/`, `/chapter/`, `/referenceworkentry/`) and `sim-inst-token`, `cambridge` product-id→DOI and the
`/abs/` short page, `aip` three-step PDF fallback and the old `aip.scitation.org` DOI extraction.

- [ ] **Step 3: Refresh the index**

Run: `python3 scripts/docs_index.py --write`

- [ ] **Step 4: Verify pairing and budget**

Run: `python3 -c "
import pathlib
z={p.name for p in pathlib.Path('docs/backends').glob('*.md') if not p.name.endswith('.en.md')}
e={p.name[:-3] for p in pathlib.Path('docs/backends').glob('*.en.md')}
print('missing en:', sorted(z-e)); print('orphan en:', sorted(e-z))"`
Expected: both lists empty.

Run: `python3 scripts/context_cost.py --check 2>&1 | grep docs/backends`
Expected: no `docs/backends/` line (every doc within 1 500 tokens).

- [ ] **Step 5: Commit**

```bash
git add docs/backends
git commit -m "docs(backends): document every remaining backend"
```

---

### Task 4: Pin the docs to the registry

**Files:**
- Create: `tests/test_agents_docs.py`

**Interfaces:**
- Consumes: `config._registry()`, `docs_index.facts()`, the `docs/backends/` tree.

- [ ] **Step 1: Write the tests**

```python
# tests/test_agents_docs.py
import pathlib, unittest
from litcli import config
ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "backends"
GATES = {"cf", "waf", "anubis", "altcha", "ddos-guard", "browser", "none"}

def _pinned(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    return (lines[0].removeprefix("Gate: ").strip(),
            lines[1].removeprefix("Key: ").strip())

class DocSetTest(unittest.TestCase):
    def test_every_registered_backend_has_a_doc_and_an_english_twin(self):
        for name in config._registry():
            with self.subTest(backend=name):
                self.assertTrue((DOCS / f"{name}.md").is_file())
                self.assertTrue((DOCS / f"{name}.en.md").is_file())

    def test_no_doc_without_a_registered_backend(self):
        docs = {p.stem for p in DOCS.glob("*.md") if not p.name.endswith(".en.md")}
        self.assertEqual(docs - {"README"}, set(config._registry()))

    def test_gate_is_from_the_closed_set(self):
        for name in config._registry():
            with self.subTest(backend=name):
                self.assertIn(_pinned(DOCS / f"{name}.md")[0], GATES)

    def test_gated_backend_gate_matches_the_class(self):
        from litcli.backends._gated import GatedBackend
        for name, cls in config._registry().items():
            if not issubclass(cls, GatedBackend):
                continue
            with self.subTest(backend=name):
                self.assertEqual(_pinned(DOCS / f"{name}.md")[0], cls.GATE_KIND)

    def test_key_line_is_not_empty(self):
        for name in config._registry():
            with self.subTest(backend=name):
                self.assertTrue(_pinned(DOCS / f"{name}.md")[1])

    def test_backend_modules_have_a_real_docstring(self):
        import importlib
        for name in config._registry():
            with self.subTest(backend=name):
                cls = config._registry()[name]
                doc = importlib.import_module(cls.__module__).__doc__ or ""
                self.assertGreaterEqual(len(doc.strip().splitlines()), 3)

    def test_the_index_has_one_row_per_backend(self):
        text = (DOCS / "README.md").read_text(encoding="utf-8")
        rows = [l for l in text.splitlines() if l.startswith("| `")]
        self.assertEqual(len(rows), len(config._registry()))

    def test_the_index_has_no_placeholder_left(self):
        text = (DOCS / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("| — |", text)
```

- [ ] **Step 2: Run them against the tree built so far**

Run: `python3 -m unittest tests.test_agents_docs -v`
Expected: PASS (9 tests) — Task 3 already wrote every doc, so nothing is missing.

- [ ] **Step 3: Regenerate the index and confirm the placeholder is gone**

Run: `python3 scripts/docs_index.py --write && python3 -m unittest tests.test_agents_docs -v`
Expected: PASS (9 tests), `test_the_index_has_no_placeholder_left` included.

- [ ] **Step 4: Prove the pin bites**

Delete `docs/backends/ieee.md` temporarily, run the suite, confirm two failures name `ieee`, restore.

- [ ] **Step 5: Commit**

```bash
git add tests/test_agents_docs.py
git commit -m "test(docs): pin the backend docs to the registry"
```

---

### Task 5: Rewrite `AGENTS.md` down to an index

**Files:**
- Modify: `AGENTS.md` (all of it)
- Create: `docs/contributing.md`, `docs/contributing.en.md`
- Modify: `tests/test_docs.py` (heading parity, link twins, budget hook)

**Interfaces:**
- Consumes: `docs/backends/<name>.md` (Task 3), `docs/contributing.md` (this task).

- [ ] **Step 1: Add the doc-parity and budget tests to `tests/test_docs.py`**

```python
def test_both_readmes_have_the_same_number_of_headings_at_each_level(self):
    a = pathlib.Path("README.md").read_text(encoding="utf-8")
    b = pathlib.Path("README.en.md").read_text(encoding="utf-8")
    for level in ("#", "##", "###"):
        with self.subTest(level=level):
            self.assertEqual(_headings(a, level), _headings(b, level))

def test_every_doc_link_has_an_english_twin(self):
    for md in ["README.md", "README.en.md", *sorted(glob.glob("docs/**/*.md", recursive=True))]:
        for target in _doc_links(pathlib.Path(md)):
            with self.subTest(file=md, link=target):
                twin = target.replace(".en.md", ".md") if target.endswith(".en.md") \
                    else target.replace(".md", ".en.md")
                self.assertTrue(pathlib.Path(twin).exists(), target)

def test_the_tree_is_within_the_context_budget(self):
    r = subprocess.run([sys.executable, "scripts/context_cost.py", "--check"],
                       capture_output=True, text=True)
    self.assertEqual(r.returncode, 0, r.stderr)
```

with helpers `_headings(text, marks)` (count of lines starting with exactly that many `#` followed by a space)
and `_doc_links(path)` (relative `*.md` targets in markdown links, skipping `http`).

- [ ] **Step 2: Run and watch the parity test pass but the budget test fail**

Run: `python3 -m unittest tests.test_docs -v`
Expected: the budget test FAILs, naming `AGENTS.md` and both READMEs.

- [ ] **Step 3: Write `docs/contributing.md` and its `.en.md`**

Move these sections out of `AGENTS.md` verbatim in substance: running and commands, one-commit convention,
the five-step add-a-backend recipe, four-file checklist, test conventions, release flow. The recipe must name
`config._registry()`, `_OPTIONAL_BACKENDS` and `publishers._PUBLISHER_SPECS`, and must say a new publisher
subclasses `_gated.GatedBackend` (not `_entitled`) and adds a `docs/backends/<name>.md` pair.

- [ ] **Step 4: Rewrite `AGENTS.md`**

Keep: purpose, layer map, the 27-row table (name → module → `__bases__[0]` → Gate → capability), one line
per subsystem (`survey`, `browser`) pointing at `docs/survey.md` / `docs/browser-session.md`, and pointers to
`docs/contributing.md` and `docs/backends/README.md`. Delete the per-backend prose paragraphs. Fix the stale
"(only backends that support it)" claims on
`litcli/backends/base.py`'s `get_attachment`/`related`/`references` to name the axes freely.

- [ ] **Step 5: Verify**

Run: `python3 -m unittest tests.test_docs tests.test_agents_docs -v`
Expected: PASS; `AGENTS.md` under 3 000 tokens (`python3 scripts/context_cost.py --check` names it no more).

- [ ] **Step 6: Commit**

```bash
git add AGENTS.md docs/contributing.md docs/contributing.en.md tests/test_docs.py litcli/backends/base.py
git commit -m "docs: reduce AGENTS.md to an index and move the process to docs/contributing.md"
```

---

### Task 6: Trim the two READMEs

**Files:**
- Modify: `README.md` (backend section), `README.md` architecture section
- Modify: `README.en.md` (same sections, plus the language switcher lines)

- [ ] **Step 1: Reduce the backend table to three columns**

Backend / capability / entitlement only; the "what it fetches" column folds into the per-backend docs.
Add one line above the table: `每个后端的门槛、会话形态与键形状见 [docs/backends/](docs/backends/README.md)。`

- [ ] **Step 2: Move the anti-bot and browser mechanics paragraphs**

The `CPE00001` / TDM / `sim-inst-token` / WAF details move to the per-backend docs; the browser section keeps
the user-facing path (login once, profile defaults, `dedicated` escape hatch) and links
`docs/browser-session.md` for the mechanics.

- [ ] **Step 3: Verify**

Run: `python3 -m unittest tests.test_docs -v` and `python3 scripts/context_cost.py --check 2>&1 | grep README`
Expected: PASS and no README line; parity test still green.

- [ ] **Step 4: Dogfood the reader path**

Open `README.md` and follow the first four commands against the real CLI; report anything that no longer
matches. Then read `README.en.md` and confirm the same headings exist.

- [ ] **Step 5: Commit**

```bash
git add README.md README.en.md
git commit -m "docs(readme): move per-backend mechanics into docs/backends"
```

---

### Task 7: Trim the skill and the config example

**Files:**
- Modify: `skills/litcli/SKILL.md`, `config.example.toml`
- Test: `tests/test_skill_commands.py` (unchanged expectations — verify only)

- [ ] **Step 1: Compress `SKILL.md`**

Each backend paragraph becomes one line naming the backend and its key form, then a single pointer line to
`docs/backends/`. Commands table untouched.

- [ ] **Step 2: Compress `config.example.toml`**

Per-backend comment blocks shrink to the key names a user must set; the `[unpaywall]` section missing today
gets added (it is read at `litcli/commands/fetch/probe.py::_resolve_oa_email`); fix the `[browser].channel`
comment in `config.example.toml`, which claims a bundled Chromium fallback — the installer says Chromium is
not bundled.

- [ ] **Step 3: Verify**

Run: `python3 -m unittest tests.test_skill_commands tests.test_docs -v` and `ruff check litcli tests`
Expected: PASS and clean.

- [ ] **Step 4: Commit**

```bash
git add skills/litcli/SKILL.md config.example.toml
git commit -m "docs(skill, config): point at docs/backends and drop the duplicated mechanics"
```

---

### Task 8: Archive the landed plans and correct the specs

**Files:**
- Move: `docs/superpowers/plans/*.md` → `docs/superpowers/archive/`
- Modify: `docs/superpowers/specs/*.md` (status line and the stale facts)

- [ ] **Step 1: Archive**

`mkdir -p docs/superpowers/archive`, `git mv` both plan files there, prepend to each:
`> 已完成，接口以代码为准。` Add `docs/superpowers/archive/README.md` explaining why they are frozen.

- [ ] **Step 2: Correct the specs**

Set both status lines to `已实现（2026-11-28）` and fix the eight stale facts: `openalex` is no longer the only
discovery source; `threshold` is `floor`; `openalex_cap` is `graph_cap`; `pdf()` is `new_page()`;
`EVENTS` already carries `error`; `context.pages[0]`; the acceptance count 18 → 20; the hard-coded job temp path.

- [ ] **Step 3: Verify and commit**

Run: `python3 scripts/context_cost.py --check` (archive is out of scope, so no change expected) then commit.
