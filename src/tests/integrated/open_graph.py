import datetime

import requests
from tornado.escape import xhtml_escape

import config
from services.board import BoardConst, BoardService
from services.bulletin import BulletinService
from services.chal import ChalConst, ChalService, Compiler
from services.contests import ContestMode, ContestService, ContestTimeMode
from services.pro import ProConst, ProService
from services.rate import RateService
from services.user import UserService
from .util import AccountContext, AsyncTest


class OpenGraphTest(AsyncTest):
    def _assert_preview(self, path, *, session=requests, **expected):
        origin = f"http://localhost:{config.PORT}"
        response = session.get(f"{origin}/{path}", headers={"X-Forwarded-Proto": "https"})
        self.assertEqual(response.status_code, 200)
        head = response.text.split("<head>", 1)[1].split("</head>", 1)[0]
        self.assertIn(f"<title>{xhtml_escape(config.SITE_TITLE)}</title>", head)
        for field, value in expected.items():
            self.assertIn(f'<meta property="og:{field}" content="{xhtml_escape(value)}">', head)
        return head

    async def main(self):
        for page in ("", "info/", "proset/", "chal/", "rank/1/", "users/", "about/"):
            with self.subTest(page=page):
                self._assert_preview(page, title=config.SITE_TITLE, description=config.SITE_DESC)
        self._assert_preview(
            "info/?preview=1",
            url=f"https://localhost:{config.PORT}/info/",
            image=f"https://localhost:{config.PORT}/src/img/board.png",
            **{"image:alt": "Blue sky and clouds"},
        )
        missing = f"http://localhost:{config.PORT}/be/contests/2147483647/unknown"
        response = requests.get(missing, headers={"req-by-frontend": "true"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.text.rstrip().endswith("404"))
        self.assertNotIn('property="og:', response.text)

        for content, excerpt in (("內文", "內文"), ("文" * 250, "文" * 250), ("文" * 251, "文" * 247 + "...")):
            err, bulletin_id = await BulletinService.inst.add_bulletin('通知 "A" & B', content, 1)
            self.assertIsNone(err)
            self._assert_preview(f"bulletin/{bulletin_id}/", title='通知 "A" & B', description=excerpt)

        now = datetime.datetime.now(datetime.UTC)
        start = now - datetime.timedelta(days=1)
        end = now + datetime.timedelta(days=1)
        for status in (BoardConst.STATUS_ONLINE, BoardConst.STATUS_HIDDEN):
            err, board_id = await BoardService.inst.add_board("測試排行", status, start, end, [], [])
            self.assertIsNone(err)
            title = "測試排行" if status == BoardConst.STATUS_ONLINE else config.SITE_TITLE
            desc = "Leaderboard | Online" if status == BoardConst.STATUS_ONLINE else config.SITE_DESC
            self._assert_preview(f"board/{board_id}/", title=title, description=desc)

        err, admin = await UserService.inst.info_acct(1)
        self.assertIsNone(err)
        err, contest_id = await ContestService.inst.add_default_contest(admin, "測試比賽")
        self.assertIsNone(err)
        err, contest = await ContestService.inst.get_contest(contest_id)
        self.assertIsNone(err)
        contest.contest_start, contest.contest_end = start, end
        contest.contest_mode = ContestMode.ACM
        contest.contest_time_mode = ContestTimeMode.FLEXIBLE
        contest.contest_duration = 7200
        contest.is_public_scoreboard = False
        errors, _ = await ContestService.inst.update_contest(admin, contest)
        self.assertEqual(errors, [])
        window = " to ".join(t.astimezone(config.TIMEZONE).isoformat(sep=" ", timespec="minutes") for t in (start, end))
        contest_description = f"ICPC | Flexible time (2:00:00 per contestant) | Private scoreboard | {window}"
        for subpage in ("", "info/", "scoreboard/", "manage/general/", "chal/1/"):
            self._assert_preview(
                f"contests/{contest_id}/{subpage}", title="測試比賽", description=contest_description,
            )

        err, acct_id = await UserService.inst.sign_up("og-preview@test", "test", "OG 測試")
        self.assertIsNone(err)
        err, acct = await UserService.inst.info_acct(acct_id)
        self.assertIsNone(err)
        err, pro_id = await ProService.inst.add_pro("測試題目", ProConst.STATUS_ONLINE)
        self.assertIsNone(err)
        err, hidden_id = await ProService.inst.add_pro("隱藏題目", ProConst.STATUS_HIDDEN)
        self.assertIsNone(err)
        err, public_problems = await ProService.inst.list_pro(ProConst.PRO_STATUS_NORMAL_USER)
        self.assertIsNone(err)
        total_problems = len(public_problems)
        self._assert_preview(
            f"acct/{acct_id}/",
            description=f"Accepted: 0/{total_problems} | AC Ratio: 0.0% (0/0)",
            image=f"https://www.gravatar.com/avatar/{acct_id}?d=identicon&f=y&s=480",
        )

        acct.motto = '喜歡 "AC" & 程式'
        acct.photo = "https://example.test/account.png"
        err, _ = await UserService.inst.update_acct(acct)
        self.assertIsNone(err)
        chal_id = await self._insert_challenge(acct_id, pro_id, ChalConst.STATE_AC)
        await self._insert_challenge(acct_id, pro_id, ChalConst.STATE_WA)
        await self._insert_challenge(acct_id, pro_id, ChalConst.STATE_AC)
        hidden_chal_id = await self._insert_challenge(acct_id, hidden_id, ChalConst.STATE_AC)
        contest_chal_id = await self._insert_challenge(acct_id, pro_id, ChalConst.STATE_AC, contest_id)
        await RateService.inst.refresh_acct_rate(acct_id)

        self._assert_preview(
            f"pro/{pro_id}/",
            title=f"{pro_id} - 測試題目",
            description=f"AC rate: 66.67% (2/3) | TopCoder: {acct.name}",
        )
        self._assert_preview(f"chal/{chal_id}/", title=f"Challenge #{chal_id} - 測試題目", description="Submitter: OG 測試 Status: AC Score: 100")
        self._assert_preview(
            f"acct/{acct_id}/",
            title=acct.name,
            description=f"{acct.motto} | Accepted: 1/{total_problems} | AC Ratio: 66.7% (2/3)",
            image=acct.photo,
            **{"image:alt": f"Profile photo for {acct.name}"},
        )
        for path in (
            f"pro/{hidden_id}/", f"chal/{hidden_chal_id}/", f"chal/{contest_chal_id}/",
            "pro/2147483648/",
        ):
            self._assert_preview(path, title=config.SITE_TITLE, description=config.SITE_DESC)
        self._assert_preview(
            f"contests/{contest_id}/pro/{hidden_id}/", title="測試比賽", description=contest_description,
        )
        with AccountContext("admin@test", "testtest") as session:
            for path in (f"board/{board_id}/", f"pro/{hidden_id}/"):
                origin = f"http://localhost:{config.PORT}"
                response = session.get("", full_url=f"{origin}/{path}")
                self.assertEqual(response.status_code, 200)
                self.assertIn(f'<meta property="og:title" content="{config.SITE_TITLE}">', response.text)

    async def _insert_challenge(self, acct_id, pro_id, state, contest_id=0):
        db = ChalService.inst.db
        chal_id = await db.fetchval(
            "INSERT INTO challenge (acct_id, pro_id, compiler_type, contest_id) VALUES ($1, $2, $3, $4) RETURNING chal_id",
            acct_id, pro_id, Compiler.GPP, contest_id,
        )
        await db.execute(
            "INSERT INTO total_result (chal_id, state, time, memory, rate) VALUES ($1, $2, 0, 0, $3)",
            chal_id, state, 100 if state == ChalConst.STATE_AC else 0,
        )
        return chal_id
