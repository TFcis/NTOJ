"""Serves the real shell page and static files; page contents and accounts are canned."""

import json
from pathlib import Path
from types import SimpleNamespace

import tornado.httpserver
import tornado.template
import tornado.testing
import tornado.web
import tornado.websocket

from tests.unitmain import install_test_config

install_test_config()

from services.contests import ContestTimeMode
from utils.open_graph import get_open_graph

STATIC_DIR = Path(__file__).resolve().parents[3] / "static"

# A non-root base, so that a destination that forgets base_url is a visible mistake.
BASE = "/oj"

CONTENT = """
<div id="content" data-page="{path}{query}" data-bulletins="{bulletins}">
  <p><a id="nested" href="/oj/board/"><b>nested</b></a></p>
  <p><a id="query" href="?page=2">query</a></p>
  <p><a id="enter-contest" href="/oj/contests/7/info/">enter contest</a></p>
  <p><a id="leave-contest" href="/oj/info/">leave contest</a></p>
  <p><a id="targeted" href="/oj/board/" target="_blank">targeted</a></p>
</div>
"""


class ShellHandler(tornado.web.RequestHandler):
    async def get(self, path):
        in_contest = path.startswith("contests/7/")
        loader = tornado.template.Loader(str(STATIC_DIR / "templ"), namespace={"url": lambda p: BASE + p})
        og = await get_open_graph("", f"{self.request.protocol}://{self.request.host}{BASE}", path, None)
        self.finish(
            loader.load("index.html").generate(
                og=og,
                user=SimpleNamespace(acct_id=1, name="tester", is_kernel=lambda: False),
                base_url=BASE,
                ask_cnt=0,
                reply=False,
                is_in_contest=in_contest,
                contest_manage=False,
                contest_ask_cnt=0,
                contest_notification_cnt=0,
                contest_id=7 if in_contest else 0,
                contest=SimpleNamespace(contest_id=7, contest_time_mode=ContestTimeMode.FIXED),
                contest_session=SimpleNamespace(is_started=lambda: True, is_ended=lambda: True),
                contest_access=SimpleNamespace(is_admin=False, is_participant=True, has=lambda permission: True),
            )
        )


class ContentHandler(tornado.web.RequestHandler):
    def initialize(self, site):
        self.site = site

    def get(self, path):
        page = self.get_argument("page", None)
        query = f"?page={page}" if page else ""
        self.finish(CONTENT.format(path=path, query=query, bulletins=self.site.bulletins))


class SignHandler(ContentHandler):
    def get(self):
        super().get("sign")

    def post(self):
        self.site.sign_requests.append(self.get_argument("reqtype"))
        self.finish(json.dumps({"status": "S", "data": None}))


class SocketHandler(tornado.websocket.WebSocketHandler):
    def initialize(self, site):
        self.site = site

    def on_message(self, raw):
        message = json.loads(raw)
        if message["type"] == "register" and message["data"] == "bulletinsub":
            self.site.bulletin_sockets.add(self)

    def on_close(self):
        self.site.bulletin_sockets.discard(self)


class Site:
    def __init__(self):
        self.sign_requests = []
        self.bulletins = 0
        self.bulletin_sockets = set()
        app = tornado.web.Application(
            [
                (rf"{BASE}/src/(.*)", tornado.web.StaticFileHandler, {"path": str(STATIC_DIR)}),
                (rf"{BASE}/be/ws", SocketHandler, {"site": self}),
                (rf"{BASE}/be/sign", SignHandler, {"site": self}),
                (rf"{BASE}/be/(.*)", ContentHandler, {"site": self}),
                (rf"{BASE}/(.*)", ShellHandler),
            ],
            log_function=lambda handler: None,
        )
        socket, port = tornado.testing.bind_unused_port()
        self._server = tornado.httpserver.HTTPServer(app)
        self._server.add_socket(socket)
        self._origin = f"http://127.0.0.1:{port}"

    def url(self, path):
        return f"{self._origin}{BASE}{path}"

    def publish_bulletin(self):
        self.bulletins += 1
        for socket in self.bulletin_sockets:
            socket.write_message({"type": "bulletinsub", "data": "1"})

    def close(self):
        self._server.stop()
