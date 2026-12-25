from datetime import UTC, datetime

import requests

import config
from services.board import BoardConst, BoardService
from services.chal import Compiler
from services.contests import ContestMode, ContestService, RegMode
from services.user import UserService

from .util import AccountContext, AsyncTest


class CustomTimezoneTest(AsyncTest):
    async def main(self):
        profile = {
            "reqtype": "profile", "acct_id": 1, "name": "admin",
            "photo": "", "cover": "", "motto": "",
        }
        with AccountContext("admin@test", "testtest") as admin:
            err, acct = await UserService.inst.info_acct(1)
            self.assertIsNone(err)
            self.assertEqual(acct.timezone, "")
            res = admin.post("acctedit", data=profile | {"timezone": "Mars/Olympus"})
            self.assertAPIReturnValue(res.text, ("Eparam", "Invalid time zone"))
            res = admin.post("acctedit", data=profile | {"timezone": "America/New_York"})
            self.assertAPIReturnSuccess(res.text)
            err, acct = await UserService.inst.info_acct(1)
            self.assertIsNone(err)
            self.assertEqual(acct.timezone, "America/New_York")
            res = admin.get("acctedit/1")
            self.assertIn('class="timezone" value="America/New_York"', res.text)
            self.assertIn('data-timezone="America/New_York" aria-pressed="true"', res.text)
            self.assertIn('System default (Asia/Taipei)', res.text)
            menu = res.text.split('<div id="timezoneMenu"', 1)[1].split('<div id="timezoneOptions"', 1)[0]
            self.assertIn('id="timezoneSearch" type="search"', menu)
            res = admin.post("acctedit", data=profile)
            self.assertAPIReturnSuccess(res.text)
            self.assertEqual((await UserService.inst.info_acct(1))[1].timezone, "America/New_York")

            await self._test_board(admin)
            await self._test_contest(admin)

            res = admin.post("acctedit", data=profile | {"timezone": ""})
            self.assertAPIReturnSuccess(res.text)
            self.assertEqual((await UserService.inst.info_acct(1))[1].timezone, "")

    async def _test_board(self, admin):
        board = {
            "reqtype": "add", "name": "Timezone board", "status": BoardConst.STATUS_ONLINE,
            "start": "2030-03-10T01:30", "end": "2030-03-10T03:30",
            "pro_list": "1", "acct_list": "1",
        }
        bad = admin.post("manage/board/add", data=board | {"start": "2030-03-10T02:30"})
        self.assertEqual(bad.json()["status"], "Eparam")
        self.assertIn("skipped when clocks move forward", bad.json()["data"])
        self.assertIn("account time zone to UTC", bad.json()["data"])
        bad = admin.post("manage/board/add", data=board | {
            "start": "2030-11-03T01:30", "end": "2030-11-03T03:30",
        })
        self.assertEqual(bad.json()["status"], "Eparam")
        self.assertIn("occurs twice", bad.json()["data"])
        self.assertIn("UTC-04:00 or UTC-05:00", bad.json()["data"])
        self.assertIn("account time zone to UTC", bad.json()["data"])
        res = admin.post("manage/board/add", data=board)
        self.assertAPIReturnSuccess(res.text)
        board_id = res.json()["data"]
        err, stored = await BoardService.inst.get_board(board_id)
        self.assertIsNone(err)
        self.assertEqual(stored["start"], datetime(2030, 3, 10, 6, 30, tzinfo=UTC))
        self.assertEqual(stored["end"], datetime(2030, 3, 10, 7, 30, tzinfo=UTC))
        res = admin.get(f"manage/board/update?board_id={board_id}")
        self.assertIn('value="2030-03-10T01:30:00"', res.text)
        self.assertIn('value="2030-03-10T03:30:00"', res.text)

    async def _test_contest(self, admin):
        res = admin.post("contests/manage/add", data={"reqtype": "add", "name": "Timezone contest"})
        self.assertAPIReturnSuccess(res.text)
        contest_id = res.json()["data"]
        settings = {
            "reqtype": "update", "name": "Timezone contest", "contest_mode": ContestMode.IOI,
            "contest_start": "2030-03-10T01:30", "contest_end": "2030-03-10T03:30",
            "reg_mode": RegMode.FREE_REG, "reg_end": "2030-03-10T06:00:00Z",
            "allow_compilers[]": [Compiler.GCC], "is_public_scoreboard": "true",
            "allow_view_other_page": "false", "hide_admin": "true",
            "submission_cd_time": 0, "freeze_scoreboard_period": 0,
        }
        res = admin.post(f"contests/{contest_id}/manage/general", data=settings)
        self.assertAPIReturnSuccess(res.text)
        err, contest = await ContestService.inst.get_contest(contest_id)
        self.assertIsNone(err)
        self.assertEqual(contest.contest_start, datetime(2030, 3, 10, 6, 30, tzinfo=UTC))
        self.assertEqual(contest.contest_end, datetime(2030, 3, 10, 7, 30, tzinfo=UTC))
        self.assertEqual(contest.reg_end, datetime(2030, 3, 10, 6, 0, tzinfo=UTC))
        self.assertEqual(contest.contest_duration, 3600)

        page = f"contests/{contest_id}/info"
        self.assertIn("2030-03-10 01:30:00", admin.get(page).text)
        guest = requests.get(f"http://localhost:5501/be/{page}", timeout=5)
        self.assertIn(contest.contest_start.astimezone(config.TIMEZONE).strftime("%Y-%m-%d %H:%M:%S"), guest.text)
