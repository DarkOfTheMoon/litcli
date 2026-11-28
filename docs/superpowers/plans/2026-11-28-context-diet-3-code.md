# Context Diet, Part 3 — Code Deduplication and Splits Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Delete nine dead symbols, fold twelve copy-pasted helpers and eleven copy-pasted `_on_*` guards into
the shared base, and split the three over-limit modules (with their tests) so no file has to be read whole.

**Architecture:** Dedupe first (fewer lines means less to move), then split top-down: extract hooks out of the
three oversized `get`/`get_attachment` methods, move ranking out of `commands/` into the domain layer, then cut
`survey` and `browser_broker` along their existing seams with re-exports left behind.

**Tech Stack:** Python 3.12, unittest, ruff, `coverage`.

**Spec:** `docs/superpowers/specs/2026-11-28-context-diet-design.md`

## Global Constraints

- Run `python3 -m unittest tests.test_gated_sites` before every commit in Tasks 2–4; the publisher arms break
  first if a helper move is wrong.
- After every task: the owning test module green, the full suite green, `ruff check litcli tests` clean,
  `coverage report` no file below `scripts/coverage_baseline.txt`.
- When a module is split, **every public name the old module exposed stays importable from it** (re-export).
  `publishers.py` reaches `module.normalize_key` by module name; nothing may move a name out of sight.
- `.py` text is English throughout.
- One task per commit. A task that finds it needs another task's output stops and reorders rather than
  reaching across.
- **Do not touch** (the spec's list): `transport.Session`, `_cf_gate`'s meta regex and challenge
  markers, `litcli/backends/_parse.py::extract_pdf_url`'s related-card judgement, `browser_broker`'s
  `_pid_alive`/`_running_on`/`_launch_detached`/`_await_port` bodies, `completions`' bash/zsh templates,
  `aggregate`'s identity merge, survey's `decide`/`rank`/`scoring` five axes, `fulltext._default_resolvers`
  order, `browser.Session._retrying`/`_navigate_warm`/`_settle`, `models.to_csl`/`from_csl`,
  `paths.safe_filename`. `_gated.py` is not split.

## Review Focus

1. **A forgotten re-export** — every `oldmod.name` access must still resolve; the split tasks end with a grep
   for `from .<oldmod> import` across the tree and an import smoke test.
2. **`run_loop`'s `struck`/`stop` short-circuits** — the four extracted blocks share loop state; a block that
   starts returning instead of assigning changes the stopping order.
3. **The broker's port announcement race** — `serve` writes the session file between `_bring_up` and `_loop`;
   moving `_bring_up` must not move that ordering.
4. **`_text` call sites that relied on a local override** — the base version must be behaviourally identical
   or the override stays with a comment saying why.
5. **`--download` removal leaving a stale flag in fish completion** — `_boolean_flag` hard-codes it, so it must
   go in the same commit.

---

### Task 1: Delete the dead symbols

**Files:**
- Modify: `litcli/browser.py::alive_elsewhere`, `litcli/models.py::_combine_authors`, `litcli/completions.py::_pos`,
  `litcli/citation.py::item_to_csl`, `litcli/backends/zotero_local.py::_ZOTERO_RESPONSE_FIELDS`,
  `litcli/cache.py::clear`, `litcli/completions.py::_boolean_flag`,
  the eight `is_open_access` re-exports under `litcli/backends/`
- Test: whatever imports them today

**Interfaces:**
- `completions._boolean_flag` is *kept* (fish rendering calls it) but stops hard-coding flags: it reads
  `spec["booleans"]` instead of the literal set.

- [ ] **Step 1: Grep each symbol before deleting**

For every name, `grep -rn "\b<name>\b" litcli tests docs skills README*.md config.example.toml` and record the
hits. A name with a production caller is not dead; drop it from the task rather than forcing it.

- [ ] **Step 2: Delete**

Nine deletions: `browser.alive_elsewhere`, `models._combine_authors`, `completions._pos`, `citation.item_to_csl`,
`zotero_local._ZOTERO_RESPONSE_FIELDS`, `cache.clear`, and the eight
`from ._gated import is_open_access as is_open_access` lines. The three direct callers, in `IeeeTest`,
switch to the instance method (`backend.is_open_access(page)`) in the same commit.

- [ ] **Step 3: `_boolean_flag` reads the spec**

Change the body to `return flag in spec["booleans"]` and pass `spec` in at the call site.

- [ ] **Step 4: Verify**

`python3 -m unittest discover -s tests 2>&1 | tail -3` → `OK`; `ruff check litcli tests` clean;
`python3 -m unittest tests.test_completions tests.test_citation tests.test_zotero_collections
tests.test_zotero_write -v` → PASS.

- [ ] **Step 5: Commit**

```bash
git add -A litcli tests
git commit -m "refactor: drop nine dead symbols; make _boolean_flag read the spec"
```

---

### Task 2: Fold the duplicated parse helpers into `_parse`

**Files:**
- Create: `litcli/backends/_parse.py` (the helpers, module level); `_gated.py` re-exports the set
- Modify: `litcli/backends/sciencedirect.py`, `wiley.py`, `springer.py`, `cambridge.py`, `aip.py`,
  `acm.py`, `aiaa.py`, `aps.py`, `ieee.py`, `iop.py`, `tandf.py`, `_entitled.py`
- Test: `tests/test_gated_sites.py`, per-site tests

**Interfaces:** these already exist and are the target names —
`_parse.py::_text`, `_parse.py::_unescaped_when_safe`, `_parse.py::_fields` (the meta reader),
`_parse.py::doi_from` (takes an optional `prefix_re`), `_gated.py::GatedBackend._pdf_link`.
These do not exist yet and move in: `_as_list(value)` (3 copies: `sciencedirect`/`wiley`/`springer`),
`metas(page_html) -> dict[str, list[str]]` (4 copies, incl. `scihub`; it exists as `_cf_gate.py::metas`,
which `_parse` imports as `_metas`), `_ld_record(page_html, want="")` (3; the name the per-site `_json_ld`
landed under), `_ld_fields(rec) -> dict` (3), `_record_doi(rec)` (2), `_creators_from_ld(rec) -> list` (2),
`_dc_fields(metas) -> dict` (2). The nested `def first(*names)` inside `_meta_fields`/`_dc_fields` folds
into `_parse.py::_first`.

- [ ] **Step 1: Hoist the seven missing helpers**

Move one copy of each into `backends/_parse.py`, module level. `_ld_fields` and `_pdf_link` exist in another
form there already only where noted (`_ld_record` under that name replaces each site's `_json_ld`); take the
most complete copy and keep both behaviours under the shared name where the copies differ, saying in the
docstring why. `_pages` is not a pure move: the two
copies strip their arguments and fall back to `first or single`, the base version to `single or first`. The
third argument is `citation_pages` in `_fields` and `pagination` in `_ld_fields` — a range the site printed
— so it must beat a lone first page: keep `single or first` and carry the copies' `strip` in.

- [ ] **Step 2: Repoint the call sites, one module at a time**

`sciencedirect`, `wiley`, `springer` each delete their block of copies and call the shared ones (their
`_meta_fields` call becomes `_fields`); `scihub` drops its `_metas`/`doi_from`. Run
`python3 -m unittest tests.test_gated_sites` and that module's own test file after each. **`_cf_gate`'s regex
bodies are not touched** — only callers of the moved helpers move.

- [ ] **Step 3: Verify**

`grep -rn "def _as_list\|def metas\|def _pages\|def _ld_record\|def _ld_fields\|def _meta_fields\|def _record_doi\|def _creators_from_ld\|def _dc_fields\|def doi_from" litcli/backends/` → `_parse.py` only (`metas` in `_cf_gate.py`; `def _meta_fields` folding into `_fields` leaves no hit, which
is the expected answer), with `_gated.py` re-exporting (plus `crossref._pdf_links`
and `zotero_local.first_digit_year`, which are different functions). Full suite green; `coverage report` no
file lower than baseline; ruff clean.

- [ ] **Step 4: Commit**

```bash
git add litcli/backends tests
git commit -m "refactor(gated): hoist the twelve duplicated parse helpers into the base"
```

---

### Task 3: Conflict delete the eleven `_on_*` guards and the four forwarders

**Files:**
- Modify: `litcli/backends/{acm,aiaa,aip,aps,cambridge,ieee,iop,sciencedirect,springer,tandf,wiley}.py`
- Test: `tests/test_gated_sites.py`

**Interfaces:**
- Consumes: `matches_url` (`_entitled.EntitledBackend::matches_url`), which already reads `SITE`.
- `module.normalize_key` **stays defined** on every arm module: `publishers.py` calls it by module name.

- [ ] **Step 1: Delete each `def _on_<host>` and its uses**

Replace the call with `self.matches_url(url)`. Run the site table after each module.

- [ ] **Step 2: Delete the four dead forwarders per arm**

`extract_pdf_url` / `page_to_item` / `parse_cookie` / `load_cookie` become re-exports
(`from ._gated import extract_pdf_url, page_to_item, parse_cookie, load_cookie`), not wrappers — except on an
arm that overrides one, where the definition stays.

- [ ] **Step 3: Verify**

`grep -c "def _on_" litcli/backends/*.py` → 0. Full suite green; coverage not lower; ruff clean.

- [ ] **Step 4: Commit** — `git commit -m "refactor(gated): use the base guards instead of per-arm copies"`

---

### Task 4: Extract the three oversized `get` / `get_attachment` bodies into hooks

**Files:**
- Modify: `litcli/backends/_gated.py::GatedBackend.get_attachment` and the `sciencedirect`/`springer`/`wiley`
  overrides of it

**Interfaces:**
- Produces three overridable hooks on `GatedBackend`, each returning the page or the PDF URL:
  `_fetch_page(key) -> str`, `_select_pdf_url(page, item_id) -> str | None`, `_pdf_candidates(doc, item_id)`.

- [ ] **Step 1: Read all three methods in full before cutting**

Write down the branch order of each. Any step that differs between arms stays in that arm's override; only the
shared skeleton goes to the base.

- [ ] **Step 2: Introduce the hooks on the base and shrink each override to 5–8 lines**

- [ ] **Step 3: Verify each site's branch order still holds**

The per-site tests that survive Task 5/6 of the other plan (PDF order, refusal wording) are the check. Full
suite green, coverage not lower.

- [ ] **Step 4: Commit** — `git commit -m "refactor(gated): lift the page and PDF selection into hooks"`

---

### Task 5: Move the ranking domain out of `commands/`

**Files:**
- Create: `litcli/ranking.py`
- Modify: `litcli/commands/search.py` (leave re-exports), `litcli/scoring.py`'s `from .commands.search` import

**Interfaces:**
- Produces `litcli/ranking.py` holding `_TOKEN_RE`, the alias table, `coverage(text, terms)`,
  `overlap(...)`, `matches(item, ...)`, `relevance(item, ...)` with the signatures they have today.
- `litcli/scoring.py` imports `coverage, overlap` from `.ranking`; `commands/search.py` re-exports them.

- [ ] **Step 1: Move, keep imports working**

`git mv` is not usable (partial move); cut lines 17–~280 into the new module and leave
`from ..ranking import *`-equivalent explicit re-exports in `search.py`.

- [ ] **Step 2: Flip `scoring.py`'s reverse import to the new module**

- [ ] **Step 3: Verify**

`python3 -m unittest tests.test_ranking_snapshot tests.test_relevance tests.test_errors tests.test_scoring tests.test_cli_surface -v`
→ PASS with the snapshot unchanged (it is the guard that the move changed no behaviour).

- [ ] **Step 4: Commit** — `git commit -m "refactor: move ranking into the domain layer"`

---

### Task 6: Split `commands/survey.py` into a package

**Files:**
- Create: `litcli/commands/survey/__init__.py`, `survey/loop.py`, `survey/walk.py`, `survey/project.py`,
  `survey/report.py`, `survey/cmd.py`
- Modify: `litcli/commands/survey.py` → deleted, replaced by the package
- Split: `tests/test_survey_run.py` → `tests/test_survey_loop.py` (seed + expand) and
  `tests/test_survey_stop.py` (signals, lock, checkpoint)

**Interfaces:**
- `commands/survey/__init__.py` re-exports every name the old module exposed.
- `survey/walk.py`: `Deps`, `deps_from_config`, the session/landing/download helpers, `_askable`,
  `_again_later`, `_consumed` and `_frontier` — how a DOI is landed and how a frontier is computed.
- `survey/loop.py`: `_Walk`, `run_loop(...)` and the four blocks as module-level functions —
  `_gather_frontier`, `_expand_frontier`, `_admit`, `_record_stop`; imports from `walk.py`, never the reverse.

- [ ] **Step 1: Extract the four blocks from `run_loop` in place**

Do this *before* moving files. Each block becomes a function taking and returning the loop state it touches;
`run_loop` keeps the `struck` / `stop` sequencing. Run `tests.test_survey_run` after each of the four.

- [ ] **Step 2: Move the files**

`project.py` (floor/legacy floor, project read/write), `report.py` (`status`, `why`, the event writers),
`walk.py` (landing and frontier), `loop.py` (the loop), `cmd.py` (the four `cmd_survey_*`). `__init__.py`
re-exports. `loop.py` must land under the 6 000-token cap — with the whole of the above in it, it does not.

- [ ] **Step 3: Split the test file along the same seam**

- [ ] **Step 4: Verify**

`python3 -m unittest tests.test_survey_loop tests.test_survey_stop tests.test_survey_cmd tests.test_survey_e2e -v`
→ PASS; `python3 -c "import litcli.commands.survey as m; print(len(dir(m)))"` and compare against the old
module's `dir()` recorded in Step 1.

- [ ] **Step 5: Commit** — `git commit -m "refactor(survey): split run_loop and the module along its seams"`

---

### Task 7: Split `browser_broker.py` and `browser.py`

**Files:**
- Create: `litcli/browser_proc.py` (process/OS: discovery, launch, ports, reap, `prepare`),
  `litcli/browser_client.py` (`connect` / `shutdown` / `pin` / `status` / `read_session` / `Lease`)
- Modify: `litcli/browser_broker.py` → keeps `Broker`, `serve`, `main`, the exceptions bundler, re-exports
- Modify: `litcli/browser.py` (6 707 tokens) → keeps `Session` and the config entry points; page navigation
  and PDF download move to `litcli/browser_nav.py` and `litcli/browser_fetch.py`
- Split: `tests/test_browser_broker.py` → `tests/test_browser_proc.py` and `tests/test_browser_client.py`

**Interfaces:**
- `browser_broker` and `browser` re-export every name they expose today; `config.py`,
  `commands/browser.py` and `commands/fetch.py` import unchanged.

- [ ] **Step 0: Split `browser.py` first**

Move the navigation helpers (`_navigate_warm`, `_settle`) and the download path out of `Session` into module
functions in `browser_nav.py` / `browser_fetch.py`, `Session` keeping thin delegating methods. Their bodies
are on the spec's do-not-touch list, so the move is copy-and-repoint, not a rewrite. Run
`tests.test_browser tests.test_browser_cmd tests.test_entitled_session` after it.

- [ ] **Step 1: Move the OS-level names out first**

`_running_on`, `_pid_alive`, `_wait_gone`, `_is_headless`, `_port_file`, `_stop_child`, `_await_port`,
`_launch_detached`, `_binary`, `_bundled_binary`, `_reap`, `live_port`, `profile_holder`, `prepare`,
`_lock`, `_unlock`, `profile_lock`. Run the broker tests.

- [ ] **Step 2: Move the client-side names**

`_conn`, `_error_of`, `_exchange`, `connect`, `shutdown`, `pin`, `status`, `read_session`, `_join`,
`_same_profile`, `_await_retired`, `_spawn_broker`, `_broker_argv`, `_child_stderr`, `Lease`. Run the tests.

- [ ] **Step 3: Leave `serve`'s ordering alone**

The session-file write stays between `_bring_up` and `_loop` in `serve`, in this module.

- [ ] **Step 4: Split the test file along the same seam, keeping `KillTest`, `MainEntryTest`,
  `CdpProbeTest`, the lock-mutex test and the Windows branches**

- [ ] **Step 5: Verify**

Full suite green. `grep -rn "browser_broker\." litcli tests` — every attribute still resolves; run
`python3 -m unittest tests.test_browser_proc tests.test_browser_client tests.test_browser_cmd -v`.

- [ ] **Step 6: Commit** — `git commit -m "refactor(browser): split the broker into proc, client and server"`

---

### Task 8: Split `commands/parser.py` and `commands/fetch.py`

**Files:**
- Create: `litcli/commands/parser/__init__.py` plus one module per command family (`search.py`, `data.py`,
  `fetch.py`, `survey.py`, `browser.py`, `graph.py`, `diagnostics.py`, `common.py` for the global flags)
- Create: `litcli/commands/fetch/probe.py`, `fetch/emit.py`, `fetch/__init__.py`
- Split: `tests/test_cli_helpers.py` 655-line `FetchFulltextTest` into probe / emit / chain three files

**Interfaces:**
- `commands/parser/__init__.py` re-exports `build_parser`; `commands/fetch/__init__.py` re-exports
  `cmd_fetch`.
- Tests patch on the module that uses a name (`litcli.commands.fetch` stays the patch target after re-export).

- [ ] **Step 1: Split the parser by family, one family per commit-sized step**

Each module exposes `add_<family>(sub)` called from `build_parser`.

- [ ] **Step 2: Split fetch into probe / emit, re-exporting from `fetch/__init__.py`**

- [ ] **Step 3: Split the test file to mirror it**

- [ ] **Step 4: Verify parser surface unchanged**

`python3 bin/litcli --help` and every subcommand's `--help` render; `python3 -m unittest tests.test_cli_surface
tests.test_completions tests.test_cli_helpers -v` → PASS (completions introspects the parser, so it is the
strongest check that the tree is identical).

- [ ] **Step 5: Commit** — `git commit -m "refactor(commands): split the parser and fetch by family"`

---

### Task 9: Delete the `--download` no-op

**Files:**
- Modify: `litcli/commands/parser.py` (the `--download` action), `litcli/completions.py::_boolean_flag`,
  `litcli/backends/zlibrary.py` (docstring), `README.md` and `README.en.md` (the `fetch` row)
- Test: `tests/test_fetch_verbs.py::test_the_old_verb_and_flag_is_rejected`

- [ ] **Step 1: Remove the flag and its traces**

Parser argument, the zlibrary docstring, and both README parentheticals — rewritten as "`--download` was removed in 0.6; downloading is the default and
`--no-download` prints the link".

- [ ] **Step 2: Retarget the test**

`test_the_old_verb_and_flag_still_parse` asserts `fetch fulltext 10.1/x` still parses and that
`--download` now raises `SystemExit`.

- [ ] **Step 3: Verify**

`./bin/litcli fetch 10.1038/x --download` → exit 2 with `unrecognized arguments`; `./bin/litcli completions fish
| grep -c -- --download` → 0; `python3 -m unittest tests.test_fetch_verbs -voted` → PASS.

- [ ] **Step 4: Commit** — `git commit -m "refactor(fetch): drop the dead --download flag"`

---

### Task 10: Flatten the dispatch chain and drop the redundant `tag=` argument

**Files:**
- Modify: `litcli/cli.py::main` (its `if args.cmd` chain)
- Modify: `litcli/backends/_parse.py::normalize_key` (re-exported by `_gated`)

**Interfaces:**
- Produces a module-level `_DISPATCH: dict[str, tuple[dict | None, str | None]]` mapping `args.cmd` to
  `(subcommand table, subcommand attribute)`; a `None` table means "call directly".

- [ ] **Step 1: Build the table from the four existing sets**

`search`/`export`/`completions`/`backends` → `(None, None)` with `_TOP_LEVEL_COMMANDS` folded in; `fetch` →
`(None, None)`; the three families → their table and `"survey_cmd"` / `"browser_cmd"` / `"data_cmd"`; the graph
edges → their method table via a `graph.EDGE_METHODS` lookup wrapper.

- [ ] **Step 2: Replace the five `if`s with one lookup and one call**

- [ ] **Step 3: `normalize_key` infers its own tag**

`tag` becomes keyword-with-default: callers that pass it explicitly keep working, and the bad-key message uses
`tag or forms`' prefix as today. `GatedBackend.normalize_key` drops its `tag=self.KEY_PREFIX`
argument. Verify the message text is byte-identical for one malformed key per arm
(`python3 -m unittest tests.test_gated_sites -v` covers them).

- [ ] **Step 4: Verify**

`python3 -m unittest tests.test_cli_surface tests.test_cli_helpers -v` → PASS; every `--help` still renders.

- [ ] **Step 5: Commit** — `git commit -m "refactor(cli): one dispatch table instead of an if-chain"`

---

### Task 11: Whole-part verification

- [ ] **Step 1: Full suite, lint, coverage, budget**

`python3 -m unittest discover -s tests 2>&1 | tail -3` → `OK`; `ruff check litcli tests` clean;
`coverage run --branch --include='litcli/*' -m unittest discover -s tests && coverage report` — no file below
baseline, total ≥ 88.744 %; `python3 scripts/context_cost.py --check` → exit 0.

- [ ] **Step 2: Dogfood**

`./bin/litcli --help`, `./bin/litcli search "graph neural network" --limit 3`, `./bin/litcli fetch --help`,
`./bin/litcli backends list`, `./bin/litcli browser status` — the surface must read exactly as before.

- [ ] **Step 3: Failure paths**

`./bin/litcli fetch 10.1038/x --download` (removed flag) and `./bin/litcli data get bad::key` (malformed
bare key) both exit 2 with a sentence, no traceback.
