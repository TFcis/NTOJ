"""Drives a private headless Chrome over the DevTools protocol, one blocking call at a time.

Everything runs on the event loop passed in, so a server on the same loop answers
the browser while a call waits.
"""

import asyncio
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from collections import defaultdict
from pathlib import Path

from tornado.websocket import websocket_connect

TIMEOUT = 5
STARTUP_TIMEOUT = 30

NO_MODIFIER = 0
CTRL = 2
META = 4


class HarnessError(Exception):
    """The environment is broken; the result says nothing about the page under test."""


def find_chrome():
    names = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
    return next(filter(None, map(shutil.which, names)), None)


class Browser:
    def __init__(self, loop, executable):
        self._loop = loop
        self._profile = tempfile.TemporaryDirectory(prefix="ntoj-chrome-", ignore_cleanup_errors=True)
        self._process = subprocess.Popen(
            [
                executable,
                "--headless=new",
                f"--user-data-dir={self._profile.name}",
                "--remote-debugging-port=0",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-gpu",
                "--window-size=1600,900",
                # jQuery and Bootstrap are the only third-party resources the tests depend on.
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE cdnjs.cloudflare.com",
                "about:blank",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self._connection = None
        self._reader = None
        self._last_id = 0
        self._replies = {}
        self._events = defaultdict(list)
        try:
            self._loop.run_until_complete(self._connect())
        except BaseException:
            self.close()
            raise

    async def _connect(self):
        port_file = Path(self._profile.name, "DevToolsActivePort")
        deadline = time.monotonic() + STARTUP_TIMEOUT
        while True:
            lines = port_file.read_text().splitlines() if port_file.exists() else []
            if len(lines) == 2:
                break
            if self._process.poll() is not None:
                raise HarnessError(f"Chrome exited with code {self._process.returncode} during startup")
            if time.monotonic() > deadline:
                raise HarnessError("Chrome did not open its DevTools port")
            await asyncio.sleep(0.05)
        self._connection = await websocket_connect(f"ws://127.0.0.1:{lines[0]}{lines[1]}")
        self._reader = asyncio.ensure_future(self._read_messages())

    async def _read_messages(self):
        while (raw := await self._connection.read_message()) is not None:
            message = json.loads(raw)
            if "id" in message:
                reply = self._replies.pop(message["id"], None)
                if reply is not None and not reply.done():
                    reply.set_result(message)
                continue
            self._events[message.get("sessionId")].append(message)
            if message["method"] == "Fetch.requestPaused":
                self._post(
                    "Fetch.failRequest",
                    {"requestId": message["params"]["requestId"], "errorReason": "Aborted"},
                    message["sessionId"],
                )

    def _post(self, method, params, session):
        self._last_id += 1
        message = {"id": self._last_id, "method": method, "params": params}
        if session:
            message["sessionId"] = session
        self._connection.write_message(json.dumps(message))
        return self._last_id

    def call(self, method, params=None, session=None):
        async def roundtrip():
            reply = self._loop.create_future()
            self._replies[self._post(method, params or {}, session)] = reply
            return await asyncio.wait_for(reply, STARTUP_TIMEOUT)

        message = self._loop.run_until_complete(roundtrip())
        if "error" in message:
            raise HarnessError(f"{method}: {message['error']['message']}")
        return message["result"]

    def events(self, session):
        return self._events[session]

    def pages(self):
        """Open tabs as {target id: URL}."""
        targets = self.call("Target.getTargets")["targetInfos"]
        return {target["targetId"]: target["url"] for target in targets if target["type"] == "page"}

    def poll(self, probe, accept, timeout=TIMEOUT):
        """Probe until `accept` holds or time runs out; return the last value either way."""
        deadline = time.monotonic() + timeout
        while not accept(value := probe()) and time.monotonic() < deadline:
            self._loop.run_until_complete(asyncio.sleep(0.03))
        return value

    def close(self):
        try:
            if self._connection is not None:
                # A graceful exit also removes the temporary files Chrome keeps outside the profile.
                self.call("Browser.close")
                self._process.wait(10)
        except (HarnessError, TimeoutError, subprocess.TimeoutExpired):
            pass
        finally:
            if self._process.poll() is None:
                # Chrome leads its own process group, so this reaches its helpers and nothing else.
                os.killpg(self._process.pid, signal.SIGKILL)
                self._process.wait()
            if self._reader is not None:
                self._loop.run_until_complete(asyncio.wait([self._reader], timeout=TIMEOUT))
                self._connection.close()
            self._profile.cleanup()


class Tab:
    def __init__(self, browser, url):
        self._browser = browser
        self.id = browser.call("Target.createTarget", {"url": "about:blank"})["targetId"]
        self._session = browser.call("Target.attachToTarget", {"targetId": self.id, "flatten": True})["sessionId"]
        for domain in ("Page", "Runtime", "Network"):
            self._call(f"{domain}.enable")
        self._call("Emulation.setFocusEmulationEnabled", {"enabled": True})
        self._call("Page.navigate", {"url": url})

    def _call(self, method, params=None):
        return self._browser.call(method, params, self._session)

    def eval(self, expression):
        params = {"expression": expression, "returnByValue": True}
        try:
            reply = self._call("Runtime.evaluate", params)
        except HarnessError as error:
            # The document was replaced while it was being read. Read the new one.
            if "navigated" not in str(error):
                raise
            reply = self._call("Runtime.evaluate", params)
        if "exceptionDetails" in reply:
            raise HarnessError(f"{expression}: {reply['exceptionDetails']}")
        return reply["result"].get("value")

    def _params_of(self, method):
        return [event["params"] for event in self._browser.events(self._session) if event["method"] == method]

    def state(self):
        """Everything that a click which leaves this tab alone must leave equal.

        Chrome reports requests and navigations in order with command replies, so a state
        read after a click includes whatever that click started.
        """
        url, history_length, document = self.eval("[location.href, history.length, performance.timeOrigin]")
        return {
            "url": url,
            "history length": history_length,
            "document": document,
            "content requests": [
                request["request"]["url"]
                for request in self._params_of("Network.requestWillBeSent")
                if request["type"] in ("XHR", "Fetch")
            ],
            "navigations by script": self.script_navigations(),
        }

    def script_navigations(self):
        return [
            navigation["url"]
            for navigation in self._params_of("Page.frameRequestedNavigation")
            if navigation["reason"] != "anchorClick" and navigation["disposition"] == "currentTab"
        ]

    def link_navigations(self):
        """Destinations the browser itself followed as its default action for a clicked link."""
        return [
            navigation["url"]
            for navigation in self._params_of("Page.frameRequestedNavigation")
            if navigation["reason"] == "anchorClick"
        ]

    def hold_navigations(self):
        """Abort document loads in this tab, so that it can still be inspected after requesting one."""
        self._call("Fetch.enable", {"patterns": [{"resourceType": "Document"}]})

    def click(self, selector, modifiers=NO_MODIFIER):
        target = json.dumps(selector)
        point = self.eval(
            f"""(() => {{
                const element = document.querySelector({target});
                if (!element) return null;
                const box = element.getBoundingClientRect();
                const x = box.x + box.width / 2, y = box.y + box.height / 2;
                return element.contains(document.elementFromPoint(x, y)) ? {{x, y}} : null;
            }})()"""
        )
        if point is None:
            raise HarnessError(f"nothing to click at {selector}")
        mouse = {**point, "button": "left", "clickCount": 1, "modifiers": modifiers}
        self._call("Input.dispatchMouseEvent", {**mouse, "type": "mousePressed"})
        self._call("Input.dispatchMouseEvent", {**mouse, "type": "mouseReleased"})
