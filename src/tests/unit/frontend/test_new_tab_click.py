import asyncio
import unittest

from tests.unit.frontend.headless_chrome import (
    CTRL,
    META,
    NO_MODIFIER,
    STARTUP_TIMEOUT,
    Browser,
    HarnessError,
    Tab,
    find_chrome,
)
from tests.unit.frontend.shell_site import Site

BOARD_LINK = "#index-navlist li.board a"
LEAVE = "#index-navlist li.leave"
BULLETIN = "#index-navlist a.message"


@unittest.skipUnless(find_chrome(), "Google Chrome or Chromium is not installed")
class NewTabClickTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        async def start_site():
            return Site()

        async def stop_site():
            cls.site.close()

        runner = asyncio.Runner()
        cls.addClassCleanup(runner.close)
        cls.site = runner.run(start_site())
        cls.addClassCleanup(lambda: runner.run(stop_site()))
        cls.browser = Browser(runner.get_loop(), find_chrome())
        cls.addClassCleanup(cls.browser.close)
        cls.idle_tabs = set(cls.browser.pages())
        cls.require_jquery()

    @classmethod
    def require_jquery(cls):
        """Without it index.js never runs, and every click would look like native behavior."""
        tab = Tab(cls.browser, cls.site.url("/chal/"))
        state = cls.browser.poll(
            lambda: tab.eval("location.href === 'about:blank' ? '' : `${document.readyState} ${typeof jQuery}`"),
            lambda state: state.startswith("complete"),
            STARTUP_TIMEOUT,
        )
        if not state.endswith("function"):
            raise HarnessError("jQuery did not load from its CDN (cdnjs.cloudflare.com)")

    def open_tab(self, path):
        """A fresh tab on `path`, loaded and subscribed to bulletins, with no other tab around."""
        for target in self.browser.pages().keys() - self.idle_tabs:
            self.browser.call("Target.closeTarget", {"targetId": target})
        self.browser.poll(lambda: self.site.bulletin_sockets, lambda sockets: not sockets)
        self.site.sign_requests.clear()
        self.site.bulletins = 0

        tab = Tab(self.browser, self.site.url(path))
        loaded = self.browser.poll(
            lambda: self.shown_page(tab) is not None and bool(self.site.bulletin_sockets), bool, STARTUP_TIMEOUT
        )
        if not loaded:
            raise HarnessError(f"{path} did not finish loading")
        # The notification blinks. Without animation it is steadily visible until it is dismissed.
        tab.eval("jQuery.fx.off = true")
        self.known_tabs = set(self.browser.pages())
        return tab

    def new_tabs(self):
        return [url for target, url in self.browser.pages().items() if target not in self.known_tabs]

    @staticmethod
    def shown_page(tab):
        """The page whose content the shell currently shows, or None before any is loaded."""
        return tab.eval("document.querySelector('#content')?.dataset.page ?? null")

    def assert_eventually(self, probe, expected, message=None):
        self.assertEqual(self.browser.poll(probe, lambda value: value == expected), expected, message)

    def show_bulletins(self, tab, count):
        for _ in range(count):
            self.site.publish_bulletin()
        self.assert_eventually(
            lambda: tab.eval(f"jQuery('{BULLETIN}:visible').text()"), f"NEW Bulletin *{count}", "notification"
        )

    def test_ctrl_click_opens_the_destination_in_a_new_tab_and_leaves_the_current_tab_alone(self):
        for kind, start, link, destination in (
            ("site path", "/chal/", BOARD_LINK, "/board/"),
            ("query-only, relative to the current URL", "/chal/", "#query", "/chal/?page=2"),
            ("into a contest", "/chal/", "#enter-contest", "/contests/7/info/"),
            ("out of a contest", "/contests/7/info/", "#leave-contest", "/info/"),
            ("element nested in the link", "/chal/", "#nested b", "/board/"),
        ):
            with self.subTest(kind):
                tab = self.open_tab(start)
                before = tab.state()

                tab.click(link, CTRL)

                self.assert_eventually(self.new_tabs, [self.site.url(destination)], "new tabs")
                self.assertEqual(tab.state(), before)

    def test_meta_click_on_a_link_is_left_to_the_browser(self):
        # Only Chrome for macOS turns Meta+click into a new tab; elsewhere it follows the link in
        # the same tab. Which of the two happens is the browser's business. The site's part is to
        # let the browser act and to do nothing itself, so hold the navigation and check that.
        tab = self.open_tab("/chal/")
        tab.hold_navigations()
        before = tab.state()

        tab.click(BOARD_LINK, META)

        self.assert_eventually(tab.link_navigations, [self.site.url("/board/")], "links followed by the browser")
        self.assertEqual(tab.state(), before)

    def test_plain_click_loads_the_destination_without_reloading_the_page(self):
        for kind, link, destination in (
            ("site path", BOARD_LINK, "board/"),
            ("query-only", "#query", "chal/?page=2"),
        ):
            with self.subTest(kind):
                tab = self.open_tab("/chal/")
                before = tab.state()

                tab.click(link)

                self.assert_eventually(lambda: self.shown_page(tab), destination.replace("/", ""), "page shown")
                after = tab.state()
                self.assertEqual(after["url"], self.site.url(f"/{destination}"))
                self.assertEqual(after["history length"], before["history length"] + 1)
                self.assertEqual(after["document"], before["document"], "the page was reloaded")
                self.assertEqual(self.new_tabs(), [])

    def test_plain_click_across_the_contest_boundary_loads_a_new_document_in_the_same_tab(self):
        for kind, start, link, destination in (
            ("into a contest", "/chal/", "#enter-contest", "/contests/7/info/"),
            ("out of a contest", "/contests/7/info/", "#leave-contest", "/info/"),
        ):
            with self.subTest(kind):
                tab = self.open_tab(start)
                old_document = tab.state()["document"]

                tab.click(link)

                self.assert_eventually(
                    lambda: (tab.state()["document"] != old_document, self.shown_page(tab)),
                    (True, destination.strip("/")),
                    "new document, page shown",
                )
                self.assertEqual(tab.state()["url"], self.site.url(destination))
                self.assertEqual(self.new_tabs(), [])

    def test_plain_click_on_a_link_with_a_target_is_left_to_the_browser(self):
        tab = self.open_tab("/chal/")
        before = tab.state()

        tab.click("#targeted")

        self.assert_eventually(self.new_tabs, [self.site.url("/board/")], "new tabs")
        self.assertEqual(tab.state(), before)

    def test_leave_signs_out_without_opening_a_tab_whatever_modifier_is_held(self):
        for name, modifier in (("plain", NO_MODIFIER), ("Ctrl", CTRL), ("Meta", META)):
            with self.subTest(name):
                tab = self.open_tab("/chal/")
                tab.hold_navigations()
                tab.eval("addEventListener('click', event => { window.lastClick = event; }, true)")

                tab.click(LEAVE, modifier)

                self.assert_eventually(tab.script_navigations, [self.site.url("/sign/")], "navigation after sign-out")
                self.assertEqual(self.site.sign_requests, ["signout"])
                self.assertEqual(self.new_tabs(), [])
                if modifier == META:
                    # Chrome opens a tab for this on macOS only, so check that it has no link to follow.
                    self.assertTrue(
                        tab.eval("lastClick.defaultPrevented || !lastClick.target.closest('a[href]')"),
                        "on macOS the browser would open the link in a new tab",
                    )

    def test_modified_click_on_the_bulletin_notification_opens_info_outside_the_current_tab(self):
        def ctrl_destinations(tab):
            return self.new_tabs()

        def meta_destinations(tab):
            # As for ordinary links: where Meta+click is not "new tab", the held navigation counts.
            return self.new_tabs() or tab.link_navigations()

        for name, start, modifier, destinations in (
            ("Ctrl", "/board/", CTRL, ctrl_destinations),
            ("Meta", "/board/", META, meta_destinations),
            ("Ctrl, already on info", "/info/", CTRL, ctrl_destinations),
        ):
            with self.subTest(name):
                tab = self.open_tab(start)
                tab.hold_navigations()
                self.show_bulletins(tab, 1)
                before = tab.state()

                tab.click(BULLETIN, modifier)

                self.assert_eventually(lambda: destinations(tab), [self.site.url("/info/")], "destinations opened")
                self.assertEqual(tab.state(), before)

    def test_plain_click_on_the_bulletin_notification_shows_info_in_the_current_tab(self):
        tab = self.open_tab("/board/")
        self.show_bulletins(tab, 1)

        tab.click(BULLETIN)

        self.assert_eventually(
            lambda: (tab.state()["url"], self.shown_page(tab)), (self.site.url("/info/"), "info"), "URL, page shown"
        )
        self.assertEqual(self.new_tabs(), [])

    def test_plain_click_on_the_bulletin_notification_while_on_info_shows_the_new_bulletin(self):
        tab = self.open_tab("/info/")
        self.show_bulletins(tab, 1)

        tab.click(BULLETIN)

        self.assert_eventually(
            lambda: (tab.state()["url"], tab.eval("document.querySelector('#content')?.dataset.bulletins")),
            (self.site.url("/info/"), "1"),
            "URL, bulletins listed on the page",
        )
        self.assertEqual(self.new_tabs(), [])

    def test_clicking_the_bulletin_notification_hides_it_and_restarts_its_count(self):
        for name, modifier in (("plain", NO_MODIFIER), ("Ctrl", CTRL), ("Meta", META)):
            with self.subTest(name):
                tab = self.open_tab("/board/")
                tab.hold_navigations()
                self.show_bulletins(tab, 2)

                tab.click(BULLETIN, modifier)

                self.assertFalse(tab.eval(f"jQuery('{BULLETIN}').is(':visible')"), "still visible")
                self.show_bulletins(tab, 1)
