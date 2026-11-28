# The browser session and its supervisor

[简体中文](browser-session.md)

A subscription publisher's full text can only be fetched from a **real, signed-in browser**: a Cloudflare / WAF
clearance cookie is bound to the user agent *and* the egress IP and lives for minutes to hours, so copying
cookies by hand is a race lost per site. Here the browser keeps and renews its own session, pages and PDFs are
fetched inside it, and the credentials never leave it. Entry points `litcli/browser.py` (process and lease in
`browser_proc.py`/`browser_client.py`), `litcli/commands/browser.py`; supervisor
`litcli/browser_broker.py`.

## Profile and sign-in

- The default is **your own Chrome profile** (`[browser].profile` empty or `user`): the sign-ins are already
  there. `litcli browser login <site>` only opens the site and waits for Enter; `profile = "dedicated"` uses
  this tool's own directory instead.
- On **your own profile** Chrome refuses a debugging port (`--user-data-dir` naming its own default
  directory), so `login` opens a plain window and starts no session; `fetch` / `status` instead read the same
  cookies from a headless instance, and the sign-in still applies.
- The headless path gives the launched browser a private `XDG_CONFIG_HOME` (`data_dir()/browser-xdg`): it then
  treats your profile path as non-default, the debugging port opens, and cookies still land in your real
  profile (cookies live in the directory, not under the config home). The directory is also passed explicitly
  as `--user-data-dir=<profile>`, or Chrome makes a throwaway `scoped_dir` and loses it on open.
- `[browser].enabled` defaults to **false** (the manual cookie path); `browser login/status` turn it on
  temporarily.
- With `[browser].headless = true` a hidden instance is launched; a Chrome you start yourself is forwarded
  into it (no window appears).
- The browser uses `[network].proxy`: a clearance is bound to the egress IP, so both sides must share it.

## The supervisor and leases

- One browser per profile, held by a resident broker (`browser_broker`). A command first attaches to a running
  broker (it recognises one even if the discovery file is gone) and reaps any extra instance on the same
  profile; changing `[browser].profile` stops the old profile's browser and its supervisor before starting a
  new one.
- A client takes a **lease** by keeping one `hello` control connection open: EOF is the release, which the
  kernel performs even when the client is SIGKILLed. The broker is a supervisor, not a proxy — data goes
  straight from the client to the CDP port, leaving `Session.page` / `Session.download` untouched.
- When your own Chrome is already running on the profile without a debugging port, `login` / `status` raise
  `ProfileBusy` and exit **1**, telling you to close it or start it with `--remote-debugging-port=0`. Exit 2
  is only for `login` having to replace a hidden browser another command holds and not getting it released.
- On a protocol-version mismatch the broker is replaced only when no one holds a lease; otherwise it carries
  on with a warning.
- With nobody using it for `[browser].idle_minutes` (default 10; `0` disables idle exit) the broker exits on
  its own.

## Ending a session and `browser stop`

A command ending only drops its lease; the browser (and the broker) stay for the next command. `browser stop`
ends the session, and what happens to the browser depends only on whose it is:

| Browser origin | After `stop` |
|---|---|
| Attached to your own Chrome | left running, printing `your Chrome was left running` |
| A headless instance we launched | closed |
| A windowed instance we launched | left running with its pid printed; close the window to end it |

## Fetching pages and PDFs

- A challenge page is waited on (`browser_fetch.py::_still_coming`); once it is a document — an inline viewer, a `/abs/` page
  the site sent us back to, a sign-in page — the verdict is taken at once, never a fixed number of seconds
  guessing between "no entitlement" and "downloading". PDFs wait up to five minutes.
- Landed, missing or failed alike: before ending, the session's page goes to `about:blank` and closes, so a
  dead unentitled page and a `--pdf-renderer` are not left behind.
- A pre-signed resource address (`X-Amz-Expires`) gets a hint: it expires in minutes and a rerun gets a new
  one.
- The browser is the **fallback after a plain download fails**, not the main path: when it fails too the
  plain attempt's error is raised, because "there is a wall here" is the reason the reader needs. It also
  backs up no-key OA hosts that answer 403 to every no-JS client (e.g. MDPI).

## Inspecting and signing in

`litcli browser status` starts a session first when there is none, reports `profile` / `source` /
`profile_directory` / `mode` / `headless` / `leases` in the header, then answers `signed in` / `signed out` /
`gated` / `no answer` per site. `gated` means the first screen is the site's bot gate (a managed challenge
would normally flip itself; the probe waits it out first and re-navigates if it does not, so a reported
`gated` is a real failure). The site list is `SITES` in `commands/browser.py`; ScienceDirect additionally
checks the `SD_REMOTEACCESS` cookie as positive evidence of a sign-in.

## Conventions

- Sliders/challenges are never solved programmatically; wait for the page, and hand unsolvable sites to a
  human in a visible window.
- Sessions never copy cookies across profiles; after an upgrade the old dedicated directory's sign-ins do not
  migrate, and keeping them means setting `profile = "dedicated"` explicitly.
