import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from services.chal import ChalConst, ChalService, MessageType
from services.judge import JudgeServerService
from services.rate import RateService


class TestJudgeSummary(unittest.IsolatedAsyncioTestCase):
    async def test_summary_releases_challenge_when_cache_update_fails(self):
        judge = JudgeServerService(AsyncMock(), "judge", "", "", "", 0)
        judge.chal_map[4] = {"acct_id": 1, "pro_id": 2, "contest_id": 0}
        judge.running_chal_cnt = 1
        summary = json.dumps({
            "chal_id": 4, "task": "summary", "result": {
                "total_result": {
                    "status": ChalConst.STATE_AC, "time": 1, "memory": 1, "score": 100,
                    "message_type": MessageType.NONE,
                },
                "subtask_results": {},
                "testdata_results": {},
            },
        })
        rate = SimpleNamespace(refresh_acct_rate=AsyncMock(side_effect=OSError("cache unavailable")))
        chal = SimpleNamespace(update_total_result=AsyncMock())
        with patch.object(ChalService, "inst", chal, create=True), patch.object(
            RateService, "inst", rate, create=True,
        ):
            with self.assertRaises(OSError):
                await judge.response_handle(summary)
        chal.update_total_result.assert_awaited_once()
        self.assertNotIn(4, judge.chal_map)
        self.assertEqual(judge.running_chal_cnt, 0)
