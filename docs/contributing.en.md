# Contributing

[简体中文](contributing.md)

This file is the one home of "how to change this repo": running commands, committing, adding a backend,
releasing. Architecture and the backend index live in [`AGENTS.md`](../AGENTS.md).

## Running and commands

**Dependencies are not a constraint**: the network layer always uses `httpx` (connection pool / HTTP/2 /
proxy / explicit timeouts), retries go to `tenacity` (exponential backoff on 429 and 5xx), site pacing goes to
`pyrate-limiter`, HTML/XML parsing goes to `lxml`; `tomllib`, `subprocess` and other standard-library modules
are used as they are. The selection criterion is "does it solve the problem well", not the dependency count.
The package needs Python >= 3.15 (`requires-python`; CI runs 3.15.2 only) and the local system Python is 3.12,
so install a 3.15 and run `python3` from it (`uv python install 3.15`, or the distribution package).
Production uses a standard package install (`pyproject.toml` declares the entry
point `litcli = "litcli.cli:main"`); **the system Python is subject to PEP 668 (externally-managed)**, so
`install.sh` uses **`pip install --break-system-packages --user .` (not editable)**: the install
**copies** the source into a frozen snapshot under `~/.local`, decoupling the production `litcli` from the
repo source (source edits during production do not touch the installed version); re-run the install to publish
a new version. Dependencies go into the user site (`--user`) too, never into system packages. Development runs
`./bin/litcli` inside the repo (separate source use, no interference). PDF text extraction needs `pdftotext`
(poppler-utils) installed on the system.

```bash
# production (recommended): ./install.sh = pip install --break-system-packages --user . (snapshot copy, no venv)
./install.sh
litcli <subcommand>

# development: run inside the repo (no install, any cwd; isolated from the production snapshot)
./bin/litcli <subcommand>            # wrapper: puts the project root into sys.path
python3 -m litcli.cli <subcommand>  # equivalent

# run the whole suite (unittest, not pytest)
python3 -m unittest discover -s tests

# run one module
python3 -m unittest tests.test_backends

# run one test case
python3 -m unittest tests.test_models.TestModels.test_to_csl

# lint (ruff; the rule set is pinned in pyproject.toml's [tool.ruff], no external config)
ruff check litcli tests

# verify a published Release (consumer view: download the attachments, check SHA256, install into a temp venv and run real commands)
scripts/verify_release.sh vX.Y.Z
```

CLI help is `./bin/litcli --help`.

## Test conventions

- The runner is `unittest`; always `python3 -m unittest`, never pytest. The full suite is
  `python3 -m unittest discover -s tests`.
- When a feature turns "some input → the unified model" in the domain layer, prefer a pure function (no I/O,
  no network) so it can be unit-tested offline; all existing tests use constructed data and never touch a real
  library. Split site parsing into "pure function + thin adapter", with the pure function pinning the page
  layout.
- Network backends use `tests/http_stub.stub()` to inject the `httpx` transport, never a socket; patch a
  backend helper on the **command module that uses it** (e.g. `litcli.commands.data.get_backend`), not on
  `litcli.cli`.
- Every backend module's module-level docstring has at least three lines; `tests/test_agents_docs.py` pins
  that.
- `tests/test_docs.py` pins the same number of headings at each level in the two READMEs and an English twin
  for every `.md` link in `README`/`docs/**`; `tests/test_skill_commands.py` pins the command table and backend
  names in `skills/litcli/SKILL.md`. Changing the corresponding surface turns both red, so do not edit one
  side only.
- All `.py` text is English: comments, docstrings, and every user-visible string (`print`/argparse `help`/
  `raise` messages) — CLI output is English too. The exception is **sample strings in the site's own
  language** (fixture HTML for CNKI / Douban / Z-Library / DOAB, page hints, challenge-page bodies), which
  stay in the original language or the parsing assertions no longer match the real page. AGENTS.md, `skills/`
  and `config.example.toml` stay Chinese; `README.md` (Chinese) and `README.en.md` (English entry page) are
  maintained as a pair, and neither moves without the other. Identifiers are always English; the language
  follows the carrier and is never mixed.

## Skill distribution

`skills/litcli/SKILL.md` is the **sole source** of the academic-library-interop skill (plain markdown, not
bound to an agent). `install.sh` distributes it in each detected agent's own format (Claude skill directory /
Codex prompt / Cursor `.mdc` / Gemini context marker block) and always leaves a neutral copy at
`~/.local/share/litcli/skill/SKILL.md`. When adding a distribution target, edit `install.sh`'s `install_skill`
branch; do not embed an agent name in the source path.

## Implementation conventions

- Every new output path goes through `litcli/paths.py` (`config_dir` / `safe_filename` / `target_path`); never
  assemble one by hand in a command.

## Committing

- **One commit per change**: review, fixes and doc completion all finish before the one commit; when something
  needs changing, `commit --amend` then `push --force-with-lease`, with no `fix:`/`style:` patch commits. The
  order is review → fix → full test run → one commit → push; use a local commit as a checkpoint when afraid of
  losing work, then amend and push once the review is done.
- Commit messages are English; MR titles and descriptions are Chinese. In MR descriptions, always escape `~`
  as `\~`.
- When adding a field to `AcademicItem`, check in the same change whether `to_csl`/`from_csl`/`merge_items`
  should know about it.

## Adding a backend

Pick the base class by shape, and finish all five steps to call it added:

1. **Pick the base class**: an ordinary HTTP source subclasses `HttpBackend`; a subscription publisher
   (pages carrying `citation_*` and PDF anchors, with or without a bot gate) always subclasses
   `_gated.GatedBackend` — which itself derives from `_entitled.EntitledBackend`; page parsing, PDF choice,
   OA marking, refusal reasons and gate judgement all live in the base, and the subclass writes only site
   facts (hosts, URL shapes, PDF paths, title suffixes). A Playwright-rendered source subclasses
   `PlaywrightBackend` in `backends/playwright.py`. **The old "a publisher subclasses `_entitled`" recipe is
   stale.**
2. **Implement**: write `search`/`get` (publishers also add `get_attachment`), `normalize_key` and a
   module-level docstring, and override `capabilities` (read-only is `{"read"}`; graph axes also get their
   `GraphSource` methods).
3. **Register**: add an ordinary no-key source to `config._OPTIONAL_BACKENDS` (name and class name); add a
   publisher to `publishers._PUBLISHER_SPECS` (normalizer, URL shapes, DOI prefixes, hint). Both paths are
   finally exposed as registry keys by `config._registry()`.
4. **Change the four checklists in the same commit**: `README.md` + `README.en.md`,
   `skills/litcli/SKILL.md`, `config.example.toml`, and the corresponding parsing cases under `tests/`.
5. **Write the mechanism doc**: a `docs/backends/<name>.md` and `.en.md` pair whose first two lines are the
   pinned `Gate: <gate>` and `Key: <the shape normalize_key actually produces>`, then the mechanism and the
   traps; finally run `python3 scripts/docs_index.py --write` to refresh `docs/backends/README.md`.

`Gate` uses only the words from the code (`cf` / `waf` / `anubis` / `altcha` / `ddos-guard` / `browser` /
`none`), never a synonym; a `GatedBackend` subclass's `Gate` must equal its `GATE_KIND` and its `Key` must
equal its `KEY_FORMS`.

## Releasing

Cut a version only when the user explicitly asks — daily changes stop at commit, push and a green CI, with no
incidental release. Releases go through `scripts/release.sh`; never edit the version or tag by hand. The flow
is the gates (on master and level with origin, clean worktree, green tests, clean ruff, a buildable package,
a non-empty `[Unreleased]` in `CHANGELOG.md`, target tag unused) → edit `litcli/_version.py` and turn
`[Unreleased]` into a dated version section → commit `chore(release): bump to X.Y.Z, harvest changelog` (with
`--bump none` it is `chore(release): cut release vX.Y.Z, harvest changelog`) → tag → build `dist/` (sdist +
wheel) and `SHA256SUMS`. Check `ruff` and the `build` module first (when missing the script points at
`pip install -e '.[dev]'`). `--check`/`--dry-run` only run the gates and the rehearsal; `--push` is what goes
outward: push master + tag to `origin`, and to the `github` mirror remote when configured; only with
`GITEE_TOKEN` or `~/.config/litcli/gitee.token` does it create a Gitee Release and attach artifacts; when no
token exists at cut time, use `--release-only` later to create the already-pushed tag's release without
changing the commit; it likewise requires HEAD to equal that tag and a clean worktree, **reuses an existing
Release** after rebuilding `dist/` before uploading missing attachments, treats a failed attachment as failure,
and still runs the consumer verification. Binary artifacts ship only with `--binary`; with `--binary` the
script waits for CI's other-platform installer (needs `gh`) and aborts on a red CI or a missing artifact (the
tag is already pushed; use `--release-only` once fixed). After publishing it automatically runs
`scripts/verify_release.sh` for consumer verification, and a failure counts as a failed release. `github` is
the CI mirror repo, **hard-coded by name** in `release.sh`'s push list; another remote is not pushed
automatically, so push it yourself if it should stay in sync. Daily changes do **not** add to CHANGELOG as
they go; fill `[Unreleased]` in one go when cutting.

### Binary installers

`packaging/` is every input to the frozen build — `entry.py` (the PyInstaller entry), `litcli.spec` (onedir,
`collect_all` for playwright/jieba), `installer/linux-header.sh` (the self-extracting installer preamble; the
build appends the tar.gz after `__PAYLOAD__`), `installer/litcli.iss` (Inno Setup, per-user install into
`%LOCALAPPDATA%\Programs\litcli`). Build with `scripts/build_binary.sh` (Linux) / `scripts/build_binary.ps1`
(Windows); both install, run and uninstall it themselves as acceptance. Chromium is not bundled; it is
downloaded by `litcli backends install-browser` or the installer's optional task and lands in the Playwright
cache; `backends install-browser --check` starts it headless once and reports the version, and CI's `binary`
job always runs it after the real download (driver path resolution in the frozen package is the easiest link
in that chain to break).

A `--binary` release must supply both the Linux `.run` and the Windows `setup.exe`: this machine can only
build its own platform's one, so the other comes from CI (fetch the `installer-windows-latest` artifact after
pushing) or `--installer <path>` (built by hand on a Windows machine); a missing script for either platform
refuses the release, and `--release-only` fetches it the same way. **Do a manual Windows acceptance before
publishing too** (CI only does a silent install and cannot cover the wizard): double-click through the whole
wizard → in a new terminal `litcli --version` and `litcli backends` work (PATH takes effect, no admin) → with
the Chromium task ticked, `litcli backends install-browser --check` starts successfully → after an uninstall
from Control Panel both the directory and the PATH entry are gone.
