# litcli — search, cite and fetch scholarly literature

[简体中文](README.md) · [English](README.en.md)

> Gitee ([`simult/litcli`](https://gitee.com/simult/litcli)) is the release home; this GitHub repo is a
> mirror that runs CI, so [downloads live on Gitee](https://gitee.com/simult/litcli/releases) (each release
> ships a wheel, an sdist and `SHA256SUMS`). Full detail is in the [Chinese README](README.md) and
> [AGENTS.md](AGENTS.md).

One record model across many sources: Zotero, arXiv, Crossref, OpenAlex, CNKI, Douban and open-access
corpora. Built for you and your agent: search, read full text, export CSL JSON for `pandoc --citeproc`,
write back to your own library.

- **No Better BibTeX needed** — `export --format csljson` produces CSL JSON directly.
- **No zotero.org account** — writes go through Zotero 10's local API; one runtime authorization.
- **Works without Zotero** — the public backends alone can search, fetch and export.
- **No captcha bypassing** — proof-of-work walls are solved locally with `hashlib`, human sliders are
  handed back to you, and results that are public copies without an open licence are labelled as such.

## Quick start (no Zotero required)

```bash
python3 -m venv .venv && . .venv/bin/activate                    # or use an environment you have
pip install .                                                    # Debian/Ubuntu PEP 668: use ./install.sh
litcli search "graph neural network" --limit 5            # every source by default; column 1 is `source/key`
litcli data get 10.1038/s41598-024-80509-9 --backend crossref --format json
litcli export 10.1038/s41598-024-80509-9 --backend crossref --format csljson
litcli fetch 10.1038/s41598-024-80509-9            # saves to the current directory
```

`search` covers every source by default; `--backend` narrows it. `--format json` prints one record per line and an
empty result prints `[]`. The table marks each row's copy type after the key — `[oa]` openly licensed,
`[entitled]` a subscription copy through your institution, `[public]` a public copy without an open licence,
`[local]` your own library; JSON has the same in `access`. `[public]` also triggers a stderr line naming
Sci-Hub / Z-Library and saying **not an open-access licence**. `fetch` writes into the current directory
(`--out DIR` overrides), prints only the path on stdout and its reasons on stderr; exit codes `0` file saved /
`1` nothing found / `2` error.

## Install

**Preferred: the binary installer — no Python, no source checkout.** Releases ship an
installer with a `SHA256SUMS` next to it.

```bash
# Linux: self-extracting, installs under ~/.local/opt/litcli-<version>, links ~/.local/bin/litcli
sh litcli-<version>-linux-x86_64.run        # --with-browser also downloads Chromium for CNKI/Douban
sh litcli-<version>-linux-x86_64.run --uninstall
```

On Windows run `litcli-<version>-windows-x86_64-setup.exe` (per-user install under
`%LOCALAPPDATA%\Programs\litcli`, no admin); the Chromium download is an optional wizard checkbox.

The installer holds frozen bytecode and shared objects and needs no Python on the target machine.
Chromium is not bundled (~150 MB per engine); install it when using CNKI or Douban, from the wizard
or later:

```bash
litcli backends install-browser
litcli backends install-browser --check   # self-test: launch it headless and report the version
```

Browsers live in Playwright's own cache (`~/.cache/ms-playwright` / `%LOCALAPPDATA%\ms-playwright`),
survive upgrades and are kept on uninstall.

**From source** (to change code or run the tests):

```bash
pip install .                        # into the current environment (venv, Python 3.15+)
./install.sh                         # Debian/Ubuntu PEP 668: --user snapshot into ~/.local
export PATH="$HOME/.local/bin:$PATH"  # if ~/.local/bin is not on PATH yet (persist it in your shell rc)
litcli backends                      # self-test: configured backends and their capabilities
```

`install.sh` copies the source into `~/.local` and decouples production from the checkout; rerun it to
upgrade. Development uses `./bin/litcli` in the repo. PDF text extraction needs `pdftotext`
(poppler-utils) and degrades to empty text without it. CNKI and Douban additionally need
`./install.sh --with-cnki` / `--with-douban` (Playwright).

**Windows, from source**: `install.sh` and the completion scripts are POSIX-only; use
`py -m venv .venv`, `.\\.venv\\Scripts\\Activate.ps1` and `pip install .`, or `bin\\litcli.cmd` inside
the checkout. PDF previews need `pdftotext.exe` from poppler on `PATH`; completion covers
bash/zsh/fish only (generate it under Git Bash) and the config lands in `%APPDATA%\litcli\config.toml`.

Uninstall with `pip uninstall --break-system-packages litcli` (PEP 668 machines; not needed in a
venv) and remove `~/.config/litcli` and `~/.local/share/litcli`.

Everything stays local: citations go into your own Zotero library and the only outbound traffic is to
the upstream APIs. `install.sh`
also distributes `skills/litcli/SKILL.md` to any detected agent and keeps a neutral copy under
`~/.local/share/litcli/skill/`; `--no-skills` / `--skills-only` / `--skills <list>` control that.

## Commands

`--backend` narrows to one source (unset means every configured source plus the keyless OA corpora); a key may
also carry its source prefix (`openalex/W123`, `zotero/AB12`), which routes by prefix with `--backend` still
winning. `--all` and `--backend` are mutually exclusive. Aggregation de-duplicates (same work across sources
becomes one row, DOI/ISBN first) and tags `extra["sources"]`. The first column of a result row is `source/key`;
both forms are accepted. Exit codes: `0` success (including no results), `2` error or unsupported backend,
`1` for `fetch` meaning "no fulltext".

Search fans out: **a single failing source is silent by default** — `--verbose` (or `LITCLI_VERBOSE=1`) names
which source failed and why. When every source failed it says so even without the flag and exits `2`, since that
is not "nothing found". Commands whose result you need always speak up on failure. Metadata reads are cached
for a day in `~/.cache/litcli/cache` (only successful metadata reads are kept; `--no-cache` bypasses);
sources are queried four at a time under a 45-second overall limit, so a stuck source is given up on. `search`, `fetch`, `export`, `refs`, `citing`, `related` are read-only; `data` writes.

The table adds a short abstract snippet under each title (160 chars) and orders results by relevance (a title
hit outweighs an abstract hit, covering every token adds more, ties go to citations then year); `--sort cited`
switches to a pure citation ranking. Spellings of one thing count as the same word: plurals, compounds
(`viscoelastic` carries `elastic`) and topic aliases (reduced-order / ROM / PCA / microfluidic), method names
compressed to acronyms. Field filters are sent to the
backends and re-checked locally, so a source that ignores one cannot leak records. A citation badge reads
`[cited N via source]` and says `(sources disagree)` when sources report different counts.

### How each backend maps a filter

A backend without the field folds it into free text, or ignores it:

- **crossref** → `query.title` / `query.author` / `query.container-title` / `filter=from-pub-date,until-pub-date`
- **openalex** → `filter=title.search:` / `raw_author_name.search:` / `publication_year:`; `container` folds into free text
- **arxiv** → `ti:` / `au:` / `submittedDate:[…]`, AND-joined into `search_query`
- **zotero** → everything folds into a single `q` (`qmode=everything`, all fields)

**Commands** (read-only unless marked as a write)

| Command | What it does |
|---|---|
| `litcli search "X" [--all] [--backend B] [--type T] [--limit N] [--no-cite] [--format table\|json\|csl]` | candidate search; field filters and sorting above; `--no-cite` omits the in-table citation |
| `litcli refs <key>` / `citing <key>` / `related <key>` (all take `--limit N`, `--sort cited`, `--format table\|json\|csl`) | cited works / citing works / semantic neighbours — the sources are asked in preference order (openalex → semanticscholar → opencitations → crossref → europepmc); `refs` and `related` keep asking the rest and merge them in by identity up to `--limit` (`citing` takes only the first answer), a throttled one says `[skipped]` and the next is asked, and `--backend` or a `source/` prefix pins one source with no merging; with no neighbour list `related` falls back to a title-term search and says so |
| `litcli export <key>... [--format csljson\|bibtex\|ris\|text] [--no-cite]` | citations; `csljson` feeds `pandoc --citeproc`. arXiv keys normalise to a DOI only with `--backend openalex\|crossref` |
| `litcli fetch <DOI or publisher article URL> [--out DIR] [--no-download] [--lines N] [--email ADDR] [--scihub]` (the old `fetch fulltext <doi>` is still accepted; `--download` and its only abbreviation `--down` were removed in 0.6 — downloading is the default and `--no-download` prints the link) | save the fulltext: local store → Unpaywall → OpenAlex → Europe PMC → Zenodo → each publisher's subscription copy (tried automatically for its DOI prefixes, see the backend docs) → landing page; `--lines` also previews the first N text lines, `--email` is the Unpaywall/OpenAlex polite-pool address |
| `litcli fetch --book "title\|ISBN" [--backend zlibrary\|doab\|openlibrary] [--limit N] [--pick N]` | book candidates → pick → full metadata → save the file (an ISBN takes this path automatically); `--limit` candidates, `--pick` chooses one |
| `litcli data get <key> [--format table\|json\|csl]` · `data tree` | read one record; browse the collection tree |
| `litcli backends list` · `backends status` | diagnostics: configured backends and capabilities / authorization and reachability |
| `litcli completions <bash\|zsh\|fish>` | print a self-contained completion script; `eval "$(...)"` then TAB |
| `litcli data members <coll> [--no-recursive] [--limit N] [--format table\|json]` | list a collection's records (recurse by default, `--no-recursive` lists one level) |
| `litcli backends install-browser [--check] [--dry-run] [--with-deps]` | download the browser; `--check` launches it headless, `--dry-run` only shows the source, `--with-deps` apt-installs OS libraries |
| `litcli --version` | print the version and exit |
| `litcli --no-cache <command>` | bypass the response cache (`LITCLI_NO_CACHE=1` does the same) |
| `litcli --verbose <command>` | per-source failure lines for a search (silent by default; `LITCLI_VERBOSE=1` does the same), stderr only |
| `litcli --debug <command>` | requests, status, duration, pacing waits and retries on stderr (`LITCLI_DEBUG=1` does the same); exceptions also print the stack, stdout is untouched |

**Writes** (Zotero only; read-only backends answer `[skipped]` and exit 2)

| Command | What it does |
|---|---|
| `litcli backends authorize zotero` | one-off write authorization (local dialog) |
| `litcli data add --title "..." --creator "Family, Given" [--year ..] [--doi ..] [--type ..] [--url ..] [--abstract ..] [--collection KEY ..] [--to KEY] [--force]` / `data add --pdf\|--csl <file> [--yes]` | ingest metadata (dedupe gate, `--force` skips), heuristics from page 1 (y/N unless `--yes`), or CSL JSON. `--to` merges into an existing item instead: blanks only, missing authors appended, collections unioned |
| `litcli data set <key> --title ..` (also `--abstract/--doi/--url/--year/--creator/--collection`; `--collection ""` files it nowhere) · `data del <key>` · `data attach <key> <path\|URL>` | edit, delete, attach a file |
| `litcli data collection create <name> [--parent KEY]` · `rename <key> <name>` · `del <key>` | create a collection (optionally under a parent), rename it, delete it (to the trash; its items stay) |

### Surveying a subject

A survey turns "collect the literature around a subject" into a long-running project: `survey new` writes the
project (seeds, year window, evidence floor, effort level) to `project.toml` (an opening search where every hit
is off the subject is retried once), `survey run` casts the citation graph one hop at a time, lands every
admitted fulltext and its metadata in `corpus/`, and records every step in `trace.jsonl` so a walk can be
resumed and audited. Structure and stop reasons are in [docs/survey.md](docs/survey.en.md).

| Command | What it does |
|---|---|
| `litcli survey new "<subject>" [--seed DOI|TITLE]... [--year A-B] [--type T] [--container JOURNAL] [--floor 0..1] [--effort LEVEL]` | create a project; prints only its name; without `--seed` it takes the first 3 search hits as seeds and exits 2 listing the candidates when everything is off the subject |
| `litcli survey run <project> [--effort LEVEL] [--format jsonl\|md]` | resume from the last checkpoint; stdout is JSONL events, `--format md` prints one table per hop |
| `litcli survey status <project> [--why]` | one JSON line of status (floor, stop reason, quota); `--why` switches to a text audit view |
| `litcli survey stop <project>` | write `$.stop`; the walk ends at its next hop boundary |

The level decides how wide to walk, not how much to collect — a hot subject runs to its quota or saturation, a
cold one stops itself after a few barren hops (a row the admit cap demoted but the floor let through stays on the
frontier as an expansion point):

| Level | frontier/hop | admit/hop | edges/work | barren hops to stop | openalex cap | arxiv cap | per publisher | max hops |
|---|---|---|---|---|---|---|---|---|
| low | 4 | 2 | refs 10 / citing 10 / related 5 | 2 | 40 | 10 | 2 | 6 |
| medium | 8 | 5 | 20 / 20 / 10 | 3 | 200 | 40 | 6 | 20 |
| high | 16 | 8 | 30 / 30 / 15 | 4 | 600 | 100 | 15 | 50 |
| max | 24 | 12 | 50 / 50 / 25 | 6 | 1500 | 200 | 30 | 120 |

The quota counts requests: a cache hit costs nothing, a retry still costs. One `run` per project at a time (an
existing `$.lock` exits 2); resume with the same command. `run` exits 1 when not one copy landed in `corpus/`,
and 130/143 when a second Ctrl-C/SIGTERM aborts it, with the status settled to `stopped`.

## Backends and entitlement boundaries

Zotero, arXiv, Crossref and OpenAlex are enabled by default. Every other backend works with a one-off `--backend`
without any config. The keyless OA corpora (`doaj`/`europepmc`/`doab`/`zenodo`) need no config to take part in
`--all` and the default `fetch` chain; `config.toml` is for tuning them or opting other backends (`uspto`,
`cnki`, `douban`) into the aggregation.

Each backend's gate, session shape and key form are in [docs/backends/](docs/backends/README.en.md).

| Backend | Capability | Entitlement |
|---|---|---|
| `zotero` (registry key `zotero_local`) | read / write / attachment | your local library |
| `arxiv` · `crossref` · `openalex` | read | free, no key |
| `doaj` · `europepmc` · `doab` · `zenodo` | read | open access (OA), no key |
| `semanticscholar` · `opencitations` | read | free, no key |
| `openlibrary` · `uspto` | read | free (uspto needs a free key) |
| `cnki` | read | CNKI web index |
| `douban` | read | Douban web |
| `sciencedirect` · `wiley` | read | subscription content via your institution's entitlement (not OA); even OA articles need the session |
| `springer` · `cambridge` | read | same; open-access / CC-licensed articles need neither config nor session |
| `aip` · `acm` · `aps` · `iop` · `tandf` · `aiaa` · `ieee` | read | same; even OA articles need the session |
| `scihub` | read | public copy (non-OA), opt-in via `--scihub`; DOI only |
| `zlibrary` | read | public copy (non-OA) |

Publishers only serve what your institution subscribes to or what is OA, one DOI at a time, at low frequency;
a 403 is not a blocked IP.

**Rather than copying cookies, use the browser session**: with Chrome installed, set
`[browser].enabled = true` (off by default — without it `fetch` builds no session, and
`browser login` / `status` only switch it on for their own run), then run `litcli browser login
sciencedirect` (see `litcli browser status` for the site names) and sign in institutionally once in the
window that opens. **Your own Chrome profile is the default** (`[browser].profile` empty or `user`): the
sign-ins are already in it, and `login` only opens the site. `fetch` then pulls these publishers' fulltext
through the same profile — the credentials never leave the browser and renew themselves.
`profile = "dedicated"` switches to this tool's own directory (sign-ins separate from your Chrome);
migration after an upgrade, `browser stop`, leases and page handling are in
[docs/browser-session.md](docs/browser-session.en.md).

## Configuration

`~/.config/litcli/config.toml` (`%APPDATA%\litcli\config.toml` on Windows; `$LITCLI_CONFIG`
overrides); with no file, a built-in default of Zotero + arXiv + Crossref + OpenAlex applies.
Every backend a file lists is enabled; to keep a section's fields but turn it off, write
`enabled = false` in it (this also covers the keyless OA corpora).
Every field is documented in [`config.example.toml`](config.example.toml).

```toml
[backends.zotero]
type = "zotero_local"
base = "http://localhost:23119/api"     # the write key is written by `litcli backends authorize zotero`

[network]
# proxy = "http://127.0.0.1:7890"       # campus / VPN; HTTP_PROXY / HTTPS_PROXY are read by default
```

## Known limits

- Unauthorized writes fail with `HTTP 401` (exit code 2) and never touch the library.
- Patent search needs a free USPTO key — patent records under keyless public sources are near zero.
- Europe PMC returns JATS **text**, not a typeset PDF; Unpaywall landing pages fall through to the end of the chain.
- Sci-Hub resolves DOIs only (no keyword search); Z-Library has an anonymous daily download quota, relaxed by
  setting `email`/`password`.
- The binary installer ships no Chromium: CNKI/Douban need `litcli backends install-browser` first.
- `api_key`, Z-Library credentials and the publisher `cookie` / `cookie_file` values are stored in plain text:
  `backends authorize` chmods the config 0600, values you edit by hand and an exported cookies.txt are not
  covered, and on Windows chmod only clears the read-only bit — there the `%APPDATA%` ACL is what isolates it.
- arXiv may answer 406 in constrained sandboxes; `--all` skips failing backends and continues.

## Layout

Layers: domain (pure functions first) → transport → backends (read/write declared through `capabilities`) →
config → CLI. `cli.py` in `litcli/` is entry only; commands live in `commands/`, sources in `backends/`;
`tests/` is fully offline and `skills/litcli/` is the skill source. Layer duties and per-backend details are in
[`AGENTS.md`](AGENTS.md), which is also the checklist for a new backend.

## Development

```bash
python3 -m pip install -e '.[dev]'      # maintainer tools: build + a pinned ruff + pyinstaller (no runtime deps)
python3 -m unittest discover -s tests   # the whole suite is offline (stubs / MockTransport)
ruff check litcli tests                 # rules are pinned in pyproject.toml
scripts/release.sh --check              # release gates
```

`release.sh` preflights `ruff` and `build` (and prints that install line when either is missing); a `--binary`
release additionally needs the [GitHub CLI](https://cli.github.com) (`gh`) to fetch the other platform's installer.

CI runs on the GitHub mirror (`master` and `v*` tags: lint, tests, packaging); releases are cut from the
Gitee repo and verified against the published assets afterwards. Changes are listed in
[`CHANGELOG.md`](CHANGELOG.md).
