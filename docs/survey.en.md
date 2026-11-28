# survey: the subject-survey subsystem

[简体中文](survey.md)

`survey` turns one question into a project that can run for days: it walks the citation graph hop by hop,
writes the full texts and metadata it collects to disk, and leaves every step resumable and auditable. The
command entry is the `litcli/commands/survey/` package (`cmd`/`loop`/`copy`/`deps`/`project`/
`report`), project state `litcli/project.py`, admission
`litcli/admission.py`, scoring `litcli/scoring.py`, effort levels `litcli/effort.py`, and the event format
`litcli/survey_events.py`.

## A project on disk

A project is `$XDG_DATA_HOME/litcli/projects/<first-six-words-slug>/` (on Windows,
`%LOCALAPPDATA%\litcli\projects\`; `--root` points elsewhere):

- `project.toml`: the question, seeds, year window, container, type weights, evidence floor `floor`, effort
  level, status.
- `seen.jsonl`: every candidate's verdict (`admit` / refusal) and reason, append-only.
- `trace.jsonl`: every step event (`start` / `candidate` / `admit` / `download` / `error` / `hop_end` /
  `stop`), append-only.
- `corpus/`: the metadata sidecars and full texts collected.
- `$.lock`: one `run` per project at a time; its presence exits 2.
- `$.stop`: the `survey stop` sentinel, read and removed by the loop at its next hop boundary.

Every write lands via a sibling `.tmp` and `os.replace` so an interruption leaves no half line; a torn line is
reported with its file and line number rather than silently dropped.

## Commands

- `survey new "<question>" [--seed DOI|TITLE]... [--year A-B] [--type T] [--container NAME]
  [--floor 0..1] [--effort LEVEL]`: creates the project and prints only its name. Without `--seed` it first
  runs an opening search and takes the top 3; when the whole page is off the question it re-reads 10 rows per
  source, and if still nothing clears the floor it exits 2 (no project; the candidates are listed with DOIs
  for `--seed`). Typed seeds that carry none of the question only warn — a broad classic the user chose may
  legitimately start the walk.
- `survey run <project> [--effort LEVEL] [--format jsonl|md]`: resumes from the last checkpoint; stdout is
  JSONL events, `--format md` switches to per-hop tables.
- `survey status <project> [--why]`: one JSON line (status, floor, seed coverage and `weak`, hops, admitted,
  last stop with the frontier it left and the best evidence, remaining budget, `corpus` count). `--why`
  switches to the audit text.
- `survey stop <project>`: writes `$.stop`.

## What a hop does

1. Rebuilds the frontier from `seen.jsonl` and `trace.jsonl`: admitted rows whose hop never ended; already
   expanded ones are not expanded again, so a resume expands nothing twice.
2. Reads refs / citing / related neighbours of the frontier, splitting the room across the sources that
   declare that axis and can be addressed; a repeated identity takes no share.
3. Scores every candidate on `scoring.score`'s five axes: cluster co-citation, question coverage, recency,
   classicness, declared type; the total is only a ranking.
4. `admission.decide` applies the hard filters (identity, already judged, year/container) and finally
   judges on **evidence** (a citation from inside the collection, a shared reference, question coverage)
   against `floor` — not on the total, or any recent highly-cited work about another field would enter.
5. Rows above the floor join the admission pool; `admission.rank` takes `admit` of them, evidence first and
   the total only between equals. A near miss pushed out by the cap stays on the frontier as an expansion
   start (`expand`) and is neither collected nor downloaded.
6. Collected rows download their full text; a failure is recorded as `error:<type>` so a resume skips the
   copy.

Hops / admissions / neighbours per direction / dry streak / per-site request allowances / maximum hops are set
by the effort level (see `effort._TABLE`); allowances count requests, cache hits are free and retries are
charged. A hot question walks until the budget or saturation, a cold one stops itself after a few dry hops.

## Stop reasons and exit codes

Stop reasons: `saturated` (the normal ending), `budget`, `max_hops`, `stopped`, `interrupted`. A run exits 1
when no real copy landed at all — a metadata sidecar alone does not count, because every admitted candidate
writes one before its download is even tried; a second Ctrl-C / SIGTERM during the run exits 130 / 143 with
status `stopped`, and the same command resumes. `status`'s `last_stop` carries the frontier count and best
evidence it left, so "dried up" reads differently from "work still queued".

## Conventions

- Pure functions first: `scoring` does no I/O and `admission` reads only the `evidence` passed in; network and
  disk go through the injected `Deps`.
- Evidence is 0..1, not the score total; `--floor` takes the closed range 0..1 (0 is accepted) and defaults to
  `0.2`. A legacy project's `threshold` is a total on another scale — `status` reports `floor_legacy` for
  where the number came from and never silently rescales it.
- The full-text chain shares the legal order with `fetch`; `--scihub` and the publisher sessions take part as
  usual, and no restricted content is grabbed.
