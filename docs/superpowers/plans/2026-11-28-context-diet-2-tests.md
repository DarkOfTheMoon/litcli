# Context Diet, Part 2 — Test Consolidation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Delete 89 copy-pasted publisher tests, keeping every site-distinct assertion in the shared
`tests/test_gated_sites.py` table, and extract the remaining in-family duplication into helpers.

**Architecture:** The five sites join the `Site` table that six sibling publishers already use. Each site first
contributes its extra fields and its unique assertions to the table, and only then loses its copied tests — so
the table is never behind the code it is supposed to pin.

**Tech Stack:** Python 3.12, unittest with `subTest`, `tests/http_stub.py`.

**Spec:** `docs/superpowers/specs/2026-11-28-context-diet-design.md`

## Global Constraints

- Test runner: `python3 -m unittest`. Never pytest.
- `ruff check litcli tests` stays clean.
- Source coverage must not fall: baseline per file is in `scripts/coverage_baseline.txt`
  (`sciencedirect` 92.37 %, `springer` 92.61 %, `wiley` 92.61 %, `cambridge` 98.21 %, `aip` 97.83 %,
  `_gated` 97.44 %, overall 88.744 %).
- **Per-file test counts are the target, and the ledger records every re-baseline.** A reviewer that proves a
  surviving verbatim duplicate (or a lost assertion) moves the number: `aip` 34→33, `sciencedirect` 65→66,
  `springer` 58→53 so far. "Green" alone is not enough — count with `grep -c "    def test_"`.
- Assertions are never dropped without landing in the table first, in the same commit.
- `sciencedirect` key assertions use `s.page_url` (which carries the PII), not `s.doi`.
- Every commit ends with `python3 -m unittest tests.test_gated_sites` green.

## Review Focus

1. **`aip` old-domain normalization and the three-step PDF fallback** — the site's oddest surface; losing it
   makes a `aip.scitation.org` URL fail silently.
2. **`wiley` `tdm_token`** — a whole alternate transport; if its tests are dropped the TDM path rots unnoticed.
3. **`springer` three page types and `sim-inst-token`** — the only thing telling an anonymous page from an
   unsubscribed session.
4. **`cambridge` product-id → DOI** — URL keys carry a product id, not a DOI; dropping this makes Cambridge
   URL input unusable.
5. **A `subTest` that runs zero iterations** — an empty or mistyped site list passes green while testing
   nothing; each task ends by asserting the new site name in the failure path once.

---

### Task 1: Extend the site table and parameterize the four generalized cases

**Files:**
- Modify: `tests/test_gated_sites.py` (`Site`, `SITES`), plus the tests listed below
- Test: `tests/test_gated_sites.py`

**Interfaces:**
- Produces: `Site(name, module, backend, doi, page_url, pdf_url, gate, modern_url=None)`;
  `Site.page(..., dc=True)` also emits a DC page carrying only `dc.title` / `dc.identifier`;
  `Site.refusal_no_session` / `Site.refusal_not_entitled` — the site's two refusal phrases for `Paywalled`
  assertions; they must not swap.
- The five new `SITES` entries use these values:

| name | gate | doi |
|---|---|---|
| `aip` | `cf` | `10.1063/1.5037640` |
| `cambridge` | `cf` | `10.1017/S0022112021000871` |
| `sciencedirect` | `cf` | `10.1016/j.compstruct.2019.111063` |
| `springer` | `cf` | `10.1007/s00158-019-02321-1` |
| `wiley` | `cf` | `10.1002/nme.6217` |

`sciencedirect`'s `page_url` must carry a PII (`https://www.sciencedirect.com/science/article/pii/S0263822319309574`).

- [ ] **Step 1: Extend the fixtures**

Add the three keyword fields with `None` defaults to `__init__`, keep the existing five `SITES` rows working,
then add the five rows above with their real module/backend/page_url/pdf_url and `gate="cf"`.

- [ ] **Step 2: Parameterize the four cases that currently assume one site**

`test_the_seed_hosts_are_the_exact_site_hosts` → per-site `subTest` over `SITES` comparing each `backend.SITE`
host against the site's own hosts. `URL→DOI` normalization, the challenge-page wording, and the
`SiteHostTest` host-set assertion each become a loop over `SITES` instead of a single-site body.

- [ ] **Step 3: Run and watch it fail**

Run: `python3 -m unittest tests.test_gated_sites -v`
Expected: FAIL — the new rows reach behaviour the table does not assert yet, and `aip`/`cambridge`/`springer`
expose `gate` mismatches (`springer` and `cambridge` carry `GATE_KIND = "cf"`).

- [ ] **Step 4: Add the 12 missing table assertions**

Capability set `{"read"}`; `access` is `entitled` and never `oa`; PDF anchor matched by item id / PII and not by
a sibling card; refusal message names a session / the site; the whole-page fallthrough names the wall.
These are the assertions currently living, copied, in the five site files.

- [ ] **Step 5: Run green and commit**

Run: `python3 -m unittest tests.test_gated_sites -v` → PASS (existing count + the new sites).

```bash
git add tests/test_gated_sites.py
git commit -m "test(gated): put aip, cambridge, sciencedirect, springer and wiley on the site table"
```

---

### Task 2: `aip` — 61 → 34 tests

**Files:**
- Modify: `tests/test_aip.py`
- Modify: `tests/test_gated_sites.py` (only if a step finds a gap)

**Interfaces:**
- Consumes: `Site(..., modern_url=...)` from Task 1.

- [ ] **Step 1: Land the site-specific assertions**

`aip.scitation.org` `/doi/<DOI>` and `/doi/pdf/<DOI>` both normalize to the DOI; the PDF fallback order is
`citation_pdf_url` → `/article-pdf/…` → `/doi/pdf/<DOI>` rewrite; a sibling card's PDF anchor is not taken;
the two refusal wordings (challenge vs unsubscribed) do not swap.

- [ ] **Step 2: Delete the copied tests**

Remove every test whose body is byte-identical to a `test_gated_sites` case: the `normalize_key` trio,
`get` meta parsing, `access`/capability, cookie construction error, `%PDF` verification, `tail_only`
fallthrough, and `NotFound` on 404.

- [ ] **Step 3: Verify count and coverage**

Run: `python3 -m unittest tests.test_aip -v` → PASS; `grep -c "    def test_" tests/test_aip.py` → **34**.
Run: `python3 -m unittest tests.test_gated_sites -v` → PASS.
Run: `coverage run --branch --include='litcli/*' -m unittest tests.test_aip tests.test_gated_sites`
then `coverage report --include='*aip.py'` → `litcli/backends/aip.py` ≥ 97 %.

- [ ] **Step 4: Commit**

```bash
git add tests/test_aip.py tests/test_gated_sites.py
git commit -m "test(aip): keep only the aip-specific cases"
```

---

### Task 3: `cambridge` — 67 → 40 tests

**Files:**
- Modify: `tests/test_cambridge.py`

- [ ] **Step 1: Land the site-specific assertions**

A URL key carrying a product id reads `citation_doi` off the page and yields the DOI; the
`/div-class-title-…` suffix is trimmed off `citation_pdf_url`; a `/abs/` short page is the unentitled landing;
a sibling card's CC badge does not mark this item OA; the `/abs/` wording and the session wording do not cross.

- [ ] **Step 2: Delete the copied tests**

Same classes as Task 2 Step 2, plus the duplicated three-page probes that the table now covers.

- [ ] **Step 3: Verify**

`grep -c "    def test_" tests/test_cambridge.py` → **40**; the two unittest runs PASS;
`coverage report --include='*cambridge.py'` ≥ 98 %.

- [ ] **Step 4: Commit** — `git commit -m "test(cambridge): keep only the cambridge-specific cases"`

---

### Task 4: `sciencedirect` — 73 → 65 tests

**Files:**
- Modify: `tests/test_sciencedirect.py`

- [ ] **Step 1: Land the site-specific assertions**

Every PII key form normalizes to `pii:<ID>` (use `s.page_url`); JSON-LD wins over meta when both appear;
`pdfft` anchors are matched by the item's own PII only; the robot-page markers (`Are you a robot`,
`__cf_chl`, `CPE00001`) each classify as a gate while `challenge-platform` alone does not.

- [ ] **Step 2: Delete the copied tests**

This file keeps the most — it drives the richest surface. Delete only the verbatim `normalize_key`,
meta-parsing, capability and cookie pairs.

- [ ] **Step 3: Verify**

`grep -c "    def test_" tests/test_sciencedirect.py` → **65**; runs PASS;
`coverage report --include='*sciencedirect.py'` ≥ 92 %.

- [ ] **Step 4: Commit** — `git commit -m "test(sciencedirect): keep only the sciencedirect-specific cases"`

---

### Task 5: `springer` — 71 → 58 tests

**Files:**
- Modify: `tests/test_springer.py`

- [ ] **Step 1: Land the site-specific assertions**

The three page types are probed in order and the one that answers becomes the item `url`; `nature.com`
`/articles/<slug>` synthesizes `10.1038/<slug>`; an empty `sim-inst-token` means anonymous; gold OA marks
`access=oa` and `provenance.stamp` does not overwrite it.

- [ ] **Step 2: Delete the copied tests** — the 32 tests shared with `wiley` by name go first.

- [ ] **Step 3: Verify** — `grep -c "    def test_" tests/test_springer.py` → **58**; runs PASS;
`coverage report --include='*springer.py'` ≥ 92 %.

- [ ] **Step 4: Commit** — `git commit -m "test(springer): keep only the springer-specific cases"`

---

### Task 6: `wiley` — 66 → 52 tests

**Files:**
- Modify: `tests/test_wiley.py`

- [ ] **Step 1: Land the site-specific assertions**

The whole TDM block (`api.wiley.com/onlinelibrary/tdm/v1/articles/<enc DOI>`, `Wiley-TDM-Client-Token`,
OA/entitled 401 vs 403 wording, the page path finishing before TDM, the TDM-only item when the page is
challenged), `pdfdirect` rewrite at all three levels, `challenge-platform` alone not being a gate, the
`access-denied` 302 landing.

- [ ] **Step 2: Delete the copied tests**

- [ ] **Step 3: Verify** — `grep -c "    def test_" tests/test_wiley.py` → **52**; runs PASS;
`coverage report --include='*wiley.py'` ≥ 92 %.

- [ ] **Step 4: Commit** — `git commit -m "test(wiley): keep only the wiley-specific cases"`

---

### Task 7: Extract the remaining in-family duplication

**Files:**
- Modify: `tests/test_cli_helpers.py` (six probe helpers, tail-chain tests)
- Modify: `tests/test_browser_broker.py` (port preamble)
- Modify: `tests/test_survey_run.py` (trace reset)
- Modify: `tests/test_browser_fetch.py` (`_REDIRECT_GRACE` patch on the in-place-answer case)
- Modify: `tests/http_stub.py` (404/5xx mixin, if it belongs there)

- [ ] **Step 1: Six probe helpers → one**

The five `_guarded_probe`-shaped bodies in `tests/test_fetch_probe.py` take the shape already there
(`_guarded_probe(name, target)`); convert them to calls with a `name` argument.

- [ ] **Step 2: Tail-chain tests → one parameterized case**

The five `test_a_link_that_answers_no_file_still_falls_through_the_chain`-shaped bodies in
`tests/test_cli_helpers.py` become one method looping over `(info, expected_kind)` pairs.

- [ ] **Step 3: Broker port preamble and survey trace reset**

Extract the repeated "start, await port, yield, kill" preamble in `tests/test_browser_broker.py` into
`_launch(self, tmp)`; the repeated trace-file reset in the survey loop tests becomes a `_reset_trace()`
method on the shared base.

- [ ] **Step 4: The 30-second test**

`tests/test_browser_fetch.py::test_an_answer_in_place_is_not_waited_out_to_the_cap` gains
`mock.patch.object(browser_fetch, "_REDIRECT_GRACE", 0)` the way its siblings already have it. Record the
wall-clock before and after (`python3 -m unittest tests.test_browser_fetch -v` timing line).

- [ ] **Step 5: Verify nothing was lost**

Run each touched module; the example count per file must be unchanged except where Step 2 merged (there it
drops by exactly the number of merged cases). Assertion count inside the merged method must equal the sum of
the ones deleted.

- [ ] **Step 6: Commit**

```bash
git add tests/
git commit -m "test: extract the remaining in-family duplication"
```

---

### Task 8: Close the three documented-but-unguarded paths

**Files:**
- Modify: `tests/test_cli_helpers.py` (export)
- Modify: `tests/test_cli_surface.py` or a new `tests/test_entrypoint.py` (`python -m litcli`)
- Modify: `tests/test_cli_helpers.py` or `tests/test_data.py` (`render_tree`)

Budget: 60 added lines total. Stop there.

- [ ] **Step 1: `cmd_export`**

Stub a backend via the existing `_run` helper, then for each of `csljson`, `bibtex`, `ris`, `text` assert the
output shape (one bare JSON object for a single key and a valid JSON list for several / contains `@` /
contains `TY  - ` / contains the author-date string).

- [ ] **Step 2: `render_tree`**

Three cases on the pure function: three-level nesting indents by depth, a cycle terminates, an empty tree
renders nothing.

- [ ] **Step 3: `python -m litcli`**

`subprocess.run([sys.executable, "-m", "litcli", "--version"], capture_output=True)` — assert exit 0 and the
version string, because that is how the frozen build launches.

- [ ] **Step 4: Verify and commit**

Run the three files; PASS. `coverage report --include='*export.py'` ≥ 85 %.

```bash
git add tests/
git commit -m "test: cover export, render_tree and the module entrypoint"
```

---

### Task 9: Whole-part verification

- [ ] **Step 1: Full suite**

Run: `python3 -m unittest discover -s tests 2>&1 | tail -3`
Expected: `OK`. The count is not a gate here — the per-file re-baselines in the ledger are, and `subTest`
expansion plus the plan-3 commits have moved the suite past the original 1 761 estimate.

- [ ] **Step 2: Lint and coverage**

`ruff check litcli tests` clean. `coverage run --branch --include='litcli/*' -m unittest discover -s tests`
then `coverage report` — compare every line of `scripts/coverage_baseline.txt`: no file lower, total ≥ 88.744 %.

- [ ] **Step 3: Commit any residual fix, then report**

If coverage fell anywhere, add the missing assertion and commit
`git commit -m "test: restore coverage lost in consolidation"`.
