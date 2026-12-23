import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from handlers.chal_ws import ChalStateCallback
from services.chal import ChalService
from services.contests import ChallengeResultStyle


class TestChallengeWebSocketStyle(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.channel = ChalStateCallback()
        self.challenge = SimpleNamespace(chal_id=4, pro_id=7)
        self.options = {}
        self.access = SimpleNamespace(
            contest=SimpleNamespace(
                enable_system_test=True,
                pro_list={7: self.options},
                configured_session=lambda: SimpleNamespace(is_running=Mock(return_value=True)),
            ),
            session=SimpleNamespace(is_running=Mock(return_value=True)),
            resolved_at=None,
        )
        pretest = SimpleNamespace(is_system_test=lambda: False)
        system_test = SimpleNamespace(is_system_test=lambda: True)
        self.config = SimpleNamespace(
            testdatas={1: pretest, 2: system_test},
            subtask_configs={1: pretest, 2: system_test},
        )

    async def test_snapshot_styles_filter_system_tests(self):
        for style in ChallengeResultStyle:
            with self.subTest(style=style):
                self.options["challenge_style"] = style
                result = await self.channel._apply_contest_style(
                    self.challenge, self.config, self.access,
                    {"chal_id": 4, "total_result": {"status": 1},
                     "subtask_results": {"1": {"status": 1}, "2": {"status": 3}},
                     "testdata_results": {"1": {"status": 1}, "2": {"status": 3}}},
                )
                self.assertEqual(result["total_result"], {"status": 1})
                if style is ChallengeResultStyle.TOTAL_ONLY:
                    self.assertNotIn("subtask_results", result)
                else:
                    self.assertEqual(result["subtask_results"], {"1": {"status": 1}})

                if style is ChallengeResultStyle.STATE_COUNT:
                    self.assertEqual(result["testdata_results"], {"state_count": {1: 1}})
                elif style is ChallengeResultStyle.FULL:
                    self.assertEqual(result["testdata_results"], {"1": {"status": 1}})
                else:
                    self.assertNotIn("testdata_results", result)

    async def test_live_state_count_excludes_system_tests(self):
        self.options["challenge_style"] = ChallengeResultStyle.STATE_COUNT
        service = SimpleNamespace(get_testdata_results=AsyncMock(return_value=(
            None, {1: SimpleNamespace(state=1), 2: SimpleNamespace(state=3)},
        )))
        with patch.object(ChalService, "inst", service, create=True):
            hidden = await self.channel._apply_contest_style(
                self.challenge, self.config, self.access, {"chal_id": 4, "id": 2, "status": 3}
            )
            visible = await self.channel._apply_contest_style(
                self.challenge, self.config, self.access, {"chal_id": 4, "id": 1, "status": 1}
            )
        self.assertIsNone(hidden)
        self.assertEqual(visible, {"chal_id": 4, "state_count": {1: 1}})
