"""One long-lived, real Chrome the entitled readers fetch through.

Copying clearance cookies by hand is what this replaces: a Cloudflare/WAF clearance is bound
to the user agent *and* the egress IP, and it expires in minutes, so every copy is a race.
A browser that is already signed in keeps its own session, renews it, and passes the gates by
being a browser — ScienceDirect rejects even headless Chromium (verified 2026-11-24), so the
page itself is fetched through here and the cookies are never lifted into ``httpx``.

The instance is shared by every site and by every command: the browser belongs to a broker
(``litcli.browser_broker``) that one process per profile keeps, and a :class:`Session` is a
client holding a lease on it. ``lease_factory`` is injected so the whole module is testable
without a browser.
"""
from __future__ import annotations

import contextlib
import shutil
import socket
import time

from . import browser_broker, browser_fetch, browser_nav, debug, paths
from .browser_broker import _CHROME_BINARIES, BrowserUnavailable, _attach_engine

# The wait knobs are snapshots of the owning modules' values: patching one here does not move
# the loop that reads it, so patch ``browser_nav``/``browser_fetch`` instead.
from .browser_fetch import (
    _DOWNLOAD_WAIT as _DOWNLOAD_WAIT,
    _FALLBACK_WAIT as _FALLBACK_WAIT,
    _NAV_WAIT as _NAV_WAIT,
    _REDIRECT_GRACE as _REDIRECT_GRACE,
)
from .browser_nav import (
    _CHALLENGE_POLL as _CHALLENGE_POLL,
    _CHALLENGE_WAIT as _CHALLENGE_WAIT,
    _WARM_CYCLES as _WARM_CYCLES,
    PageResponse as PageResponse,
    PlaywrightError as PlaywrightError,
    PlaywrightTimeoutError as PlaywrightTimeoutError,
    TargetClosedError as TargetClosedError,
    looks_like_pdf as looks_like_pdf,
)
from .errors import Unavailable

#: Messages that mean the browser or its tab went away rather than the page answering badly.
_WENT_AWAY = ("Target closed", "has been closed", "has been disconnected",
              "Browser closed", "Context closed")


def _went_away(e: BaseException) -> bool:
    """Whether ``e`` is the browser leaving, which one rebind can repair."""
    return isinstance(e, TargetClosedError) or any(hint in str(e) for hint in _WENT_AWAY)


class _Runtime:
    """The client-side pair behind a lease: a CDP context and the way to let it go.

    The browser is the broker's, so ``stop`` only detaches the driver; the port is kept so the
    session can still name the broker after the context has gone.
    """

    def __init__(self, context, stopper=None, port=None):
        self.context = context
        self._stopper = stopper
        self.port = port

    def stop(self) -> None:
        try:
            if not self.port:  # no broker to talk to: closing the context is all there is
                self.context.close()
        finally:
            if self._stopper:
                self._stopper()


def session_from_config(cfg: dict, *, pinned: bool = False) -> Session | None:
    """The session ``[browser]`` asks for, or ``None`` when the section is off.

    ``[network].proxy`` is passed on: the clearance is bound to the egress IP, so the browser
    must leave by the same proxy as the request path. Without a real Chrome the ``chrome``
    channel is dropped (Playwright would refuse to launch) and the bundled Chromium is used.
    """
    section = cfg.get("browser") or {}
    if not section.get("enabled"):
        return None
    channel = section.get("channel", "chrome")
    if channel and not any(shutil.which(binary) for binary in _CHROME_BINARIES):
        debug.warn("no Chrome found; the browser session falls back to the bundled Chromium")
        channel = None
    profile = section.get("profile") or None
    _warn_once_about_the_dedicated_profile(profile)
    return Session(profile=profile,
                   headless=bool(section.get("headless", False)), channel=channel,
                   proxy=(cfg.get("network") or {}).get("proxy"),
                   profile_directory=section.get("profile_directory") or "Default",
                   profile_source="config" if profile else "default", pinned=pinned,
                   idle_minutes=float(section.get("idle_minutes", 10.0)))


#: One migration notice per process: the session is built once per backend, so a fetch over
#: a dozen sites would otherwise print the same sentence a dozen times.
_noticed_left_behind = False


def _warn_once_about_the_dedicated_profile(profile: str | None) -> None:
    global _noticed_left_behind
    if profile is None and not _noticed_left_behind and _dedicated_profile_left_behind():
        _noticed_left_behind = True
        debug.warn('the browser session now uses your own Chrome profile and the old '
                   'dedicated one is idle; set `profile = "dedicated"` to keep its sign-ins')


def _dedicated_profile_left_behind() -> bool:
    """Whether the old dedicated profile holds a real Chrome cookie store."""
    try:
        return (paths.browser_profile_dir() / "Default" / "Cookies").stat().st_size > 0
    except OSError:
        return False


def _wait_replaced(control_port: int, profile, timeout: float = 8.0) -> None:
    """Wait for a broker that was told to leave, and the browser it was taking down with it.

    The shutdown reply comes before the teardown runs, and the teardown's SIGTERM needs a
    moment: asking for the next broker at once would meet a browser still holding the profile.
    A browser that stays (one the user started) answers on its port, and that ends the wait.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if browser_broker.live_port(profile) is not None:
            return
        try:
            socket.create_connection(("127.0.0.1", control_port), timeout=0.2).close()
        except OSError:
            if browser_broker.profile_holder(profile) is None:
                return
        time.sleep(0.05)


def _others_on(control_port: int) -> int:
    """How many leases the broker serves besides ours; 0 when it cannot say (so: replace)."""
    with contextlib.suppress(browser_broker.BrokerUnavailable, OSError, ValueError, KeyError,
                             TypeError):
        return int(browser_broker.status(control_port)["leases"]) - 1
    return 0


class Session:
    """A client of the browser broker: it holds a lease, and the browser is the broker's.

    Cheap to construct; :meth:`start` is the expensive part (it may start a broker). One session
    never drives another's tab: every session opens its own page and parks only that one.
    """

    def __init__(self, profile: str | None = None, headless: bool = False,
                 channel: str | None = None, proxy: str | None = None,
                 profile_directory: str = "Default", profile_source: str = "default",
                 pinned: bool = False, lease_factory=None, idle_minutes: float = 10.0):
        self._profile = paths.resolve_browser_profile(profile)
        self._profile_directory = profile_directory
        self._profile_source = profile_source
        self._headless = headless
        self._channel = channel
        self._proxy = proxy
        self._pinned = pinned
        self._idle_minutes = idle_minutes
        self._lease_factory = lease_factory
        self._user_profile = False  # computed per lease: the warm-up only applies to theirs
        self._lease: browser_broker.Lease | None = None
        self._runtime: _Runtime | None = None
        self._page_: object | None = None

    @property
    def mode(self) -> str:
        """``attached`` (someone else's browser), ``launched`` (ours), or ``none``."""
        if self._lease is None:
            return "none"
        return "attached" if not self._lease.owns else "launched"

    # -- lifetime --------------------------------------------------------------

    def alive(self) -> bool:
        """Whether a browser session answers right now.

        With a lease the broker itself is asked. Without one the discovery file is probed
        through a throwaway lease, so a dead file (or a port nothing listens on) reads as dead
        without this session adopting anything.
        """
        if self._lease is not None:
            return self._lease.live()
        info = browser_broker.read_session()
        if not info:
            return False
        try:
            lease = browser_broker.connect(info["control_port"], headless=self._headless)
        except browser_broker.BrokerUnavailable:
            return False
        lease.close()
        return True

    def ensure(self) -> None:
        """Take a lease on the profile's broker, starting one when there is none."""
        lease = self._new_lease()
        if lease.version != browser_broker.PROTOCOL_VERSION:
            if _others_on(lease.control_port) == 0:
                # Nobody else is reading it: replace it rather than leave a broker this
                # version cannot talk to. The browser itself is found again by its port.
                with contextlib.suppress(browser_broker.BrokerUnavailable, OSError):
                    browser_broker.shutdown(lease.control_port, force=True)
                lease.close()
                _wait_replaced(lease.control_port, self._profile)
                lease = self._new_lease()
            if lease.version != browser_broker.PROTOCOL_VERSION:
                debug.warn(f"the browser broker answers protocol {lease.version}, this litcli "
                             f"speaks {browser_broker.PROTOCOL_VERSION}; run `litcli browser "
                             "stop` to replace it")
        self._lease = lease
        self._user_profile = (self._profile_source == "default"
                              or paths.same_profile(self._profile,
                                                    paths.user_browser_profile_dir()))

    def _new_lease(self) -> browser_broker.Lease:
        if self._lease_factory is not None:
            return self._lease_factory(profile=self._profile, headless=self._headless,
                                       profile_directory=self._profile_directory,
                                       source=self._profile_source, pinned=self._pinned,
                                       channel=self._channel, proxy=self._proxy,
                                       idle_minutes=self._idle_minutes)
        return browser_broker.ensure_lease(
            self._profile, headless=self._headless,
            profile_directory=self._profile_directory, source=self._profile_source,
            pinned=self._pinned, channel=self._channel, proxy=self._proxy,
            idle_minutes=self._idle_minutes)

    def start(self) -> None:
        """Make sure a browser session is up and bind this session's driver to it."""
        if self._runtime is not None:
            return
        self.ensure()
        assert self._lease is not None
        self._bind(self._lease.cdpport)

    def _bind(self, port: int) -> None:
        self._runtime = _Runtime(*_attach_engine(port), port=port)

    def _recover(self) -> None:
        """Drop a dead engine and bind a fresh one, so the caller can retry once."""
        self._drop_runtime()
        self.ensure()
        assert self._lease is not None
        self._bind(self._lease.cdpport)

    def _drop_runtime(self) -> None:
        """Release the lease and stop the engine; the browser itself belongs to the broker."""
        runtime, self._runtime = self._runtime, None
        self._page_ = None
        with contextlib.suppress(Exception):
            if runtime is not None:
                runtime.stop()
        if self._lease is not None:
            with contextlib.suppress(Exception):
                self._lease.close()
            self._lease = None

    def reset(self) -> None:
        """Park this session's page on ``about:blank``.

        An answered file left up in the tab keeps a ``--pdf-renderer`` spinning after the driver
        has exited, and its signed address expires in minutes: the desktop then shows a dead
        link, which reads as a hung command. Another session's tab is left alone.
        """
        if self._lease is None and self._page_ is None:
            return  # nothing was started by this session: do not start one just to park it
        try:
            page = self._page_ if self._page_ is not None else self._page()
        except BrowserUnavailable:
            return
        with contextlib.suppress(Exception):
            page.goto("about:blank")

    def close(self) -> None:
        """Release the lease; the broker keeps the browser for the next command."""
        lease, self._lease = self._lease, None
        if lease is not None:
            with contextlib.suppress(Exception):
                lease.close()
        page, self._page_ = self._page_, None
        if page is not None:
            with contextlib.suppress(Exception):
                page.close()
        runtime, self._runtime = self._runtime, None
        if runtime is not None:
            with contextlib.suppress(Exception):
                runtime.stop()

    def terminate(self, force: bool = True) -> None:
        """Release the lease and ask the broker to stop.

        ``force`` stops it even while another lease is held; without it the broker stays for
        whoever still holds one. What happens to the browser is the broker's rule (its own and
        headless is killed, an attached one is kept).
        """
        port = self._lease.control_port if self._lease is not None else None
        self.close()
        if port is None:
            return
        with contextlib.suppress(browser_broker.BrokerUnavailable, OSError):
            browser_broker.shutdown(port, force=force)
        if force:
            # A forced stop takes the browser with it; the caller usually starts a new one at
            # once, and it must not arrive while the old one still holds the profile.
            _wait_replaced(port, self._profile)

    # -- work ------------------------------------------------------------------

    def _page(self):
        """This session's own tab, opened once and never somebody else's."""
        if self._runtime is None:
            self.start()
        assert self._runtime is not None
        if self._page_ is None:
            self._page_ = self._runtime.context.new_page()
        return self._page_

    def _retrying(self, work):
        """Run ``work``; a browser that went away is rebound and the work tried once more."""
        try:
            return work()
        except PlaywrightError as e:
            if not _went_away(e):
                raise
        self._recover()
        try:
            return work()
        except PlaywrightError as e:
            raise BrowserUnavailable(f"the browser session went away: {e}") from e

    def cookies(self, url: str) -> list[dict]:
        """The cookies the browser holds for ``url`` -- a signed-in visit's evidence."""
        if self._runtime is None:
            return []
        return self._runtime.context.cookies([url])

    def page(self, url: str) -> PageResponse:
        """Navigate and hand back the answer (one rebind-and-retry when the browser left).

        On the user's own profile a challenge that survives the retry gets warm-up cycles: the
        site root, then the address again. The challenge rides the signed-in chain, so the
        root's own exchange sets the clearance the article then loads with.
        """
        return self._retrying(lambda: self._navigate_warm(url))

    def _navigate_warm(self, url: str) -> PageResponse:
        """``browser_nav.navigate`` against this session's tab (the warm-up belongs to it)."""
        return browser_nav.navigate(self, url)

    def _navigate(self, url: str) -> PageResponse:
        """One navigation, challenge wait included: ``browser_nav.navigate_once``."""
        return browser_nav.navigate_once(self, url)

    def _goto(self, page, url: str):
        """Navigation that waits for the DOM only: ``browser_nav.goto``."""
        return browser_nav.goto(page, url)

    def _settle(self, page) -> str:
        """Read the document until the challenge is gone: ``browser_nav.settle``."""
        return browser_nav.settle(page)

    def download(self, url: str) -> bytes:
        """Navigate to a file URL and return its bytes (one rebind-and-retry when it left)."""
        try:
            return self._retrying(lambda: self._fetch(url))
        except PlaywrightError as e:
            # Closed mid-download: a failed copy, not a crash of the whole command.
            raise Unavailable(f"the session browser failed during the download: {e}") from e

    def _fetch(self, url: str) -> bytes:
        """The download path, clock rules included: ``browser_fetch.fetch``."""
        return browser_fetch.fetch(self, url)
