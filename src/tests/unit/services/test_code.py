import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch, mock_open

from services.chal import Compiler
from services.code import CodeService
from services.contests import ContestService
from services.log import LogService
from services.pro import ProConst, ProService, ProType
from services.prospec.communication import communication_spec


class TestCodeService(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.chal = SimpleNamespace(
            chal_id=123, pro_id=2, acct_id=1, contest_id=0, compiler_type=Compiler.GPP,
        )
        self.acct = SimpleNamespace(acct_id=1, name='user', is_kernel=lambda: False)
        self.pro = SimpleNamespace(
            problem_type=ProType.BATCH, config=SimpleNamespace(spec_config=None),
        )
        self.service = CodeService(None, AsyncMock())
        self.service.rs.get.return_value = None
        self.get_pro = AsyncMock(return_value=(None, self.pro))
        self.get_contest = AsyncMock()
        self.add_log = AsyncMock()
        for cls, methods in (
            (ProService, SimpleNamespace(get_pro=self.get_pro)),
            (ContestService, SimpleNamespace(get_contest=self.get_contest)),
            (LogService, SimpleNamespace(add_log=self.add_log)),
        ):
            self.enterContext(patch.object(cls, 'inst', methods, create=True))

    async def get_code(self, **kwargs):
        return await self.service.get_code(self.chal, self.acct, '192.168.11.10', **kwargs)

    @patch('builtins.open', new_callable=mock_open, read_data='source')
    async def test_owner_gets_batch_source(self, source):
        self.assertEqual(await self.get_code(), (None, ProType.BATCH, {'main.cpp': 'source'}))
        self.get_pro.assert_awaited_once_with(2, ProConst.PRO_STATUS_NORMAL_USER)
        self.add_log.assert_not_awaited()
        source.assert_called_once()

    @patch('builtins.open', new_callable=mock_open, read_data='source')
    async def test_owner_gets_named_communication_sources(self, source):
        self.pro.problem_type = ProType.COMMUNICATION
        self.pro.config.spec_config = communication_spec.get_default_config()
        self.pro.config.spec_config.submission_format = ('alice.%l', 'bob.%l')
        self.assertEqual(await self.get_code(), (
            None, ProType.COMMUNICATION, {'alice.cpp': 'source', 'bob.cpp': 'source'},
        ))
        self.assertEqual(source.call_count, 2)

    async def test_rejects_path_traversal(self):
        self.pro.problem_type = ProType.COMMUNICATION
        self.pro.config.spec_config = communication_spec.get_default_config()
        for filename in ('../secret.%l', '/etc/passwd.%l', '..\\secret.%l', 'main\x00.%l'):
            with self.subTest(filename=filename):
                self.pro.config.spec_config.submission_format = (filename,)
                self.assertEqual(await self.get_code(), (('Eparam', 'Invalid source filename'), None, None))

    async def test_rejects_symlink_outside_challenge_directory(self):
        original_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tempdir:
            try:
                os.chdir(tempdir)
                os.makedirs('code/123')
                os.symlink(os.path.join(tempdir, 'secret.cpp'), 'code/123/main.cpp')
                result = await self.get_code()
            finally:
                os.chdir(original_cwd)
        self.assertEqual(result, (('Eparam', 'Invalid source filename'), None, None))

    @patch('builtins.open', side_effect=FileNotFoundError)
    async def test_missing_file_is_an_error_for_diff_only(self, _source):
        self.assertEqual(await self.get_code(), (
            None, ProType.BATCH, {'main.cpp': 'ERROR: The code is lost on the server.'},
        ))
        self.assertEqual(await self.get_code(require_files=True), (('Enoext', 'Source file not found'), None, None))

    @patch('builtins.open')
    async def test_unauthorized_viewer_cannot_read_source(self, source):
        self.chal.acct_id = 2
        self.assertEqual(await self.get_code(), (('Eacces', 'Permission denied'), None, None))
        source.assert_not_called()

    @patch('builtins.open', new_callable=mock_open, read_data='source')
    async def test_allowed_kernel_access_is_logged_and_respects_problem_lock(self, source):
        self.chal.acct_id = 2
        self.acct.is_kernel = lambda: True
        with patch('services.code.config', SimpleNamespace(can_see_code_user=[1], lock_user_list=[])):
            self.assertEqual(await self.get_code(), (None, ProType.BATCH, {'main.cpp': 'source'}))
            self.service.rs.get.return_value = b'2'
            self.assertEqual(await self.get_code(), (('Eacces', 'Permission denied'), None, None))
        self.add_log.assert_awaited_once()
        source.assert_called_once()

    @patch('builtins.open', new_callable=mock_open, read_data='source')
    async def test_contest_owner_does_not_need_current_membership(self, source):
        self.chal.contest_id = 42
        self.assertEqual(await self.get_code(), (None, ProType.BATCH, {'main.cpp': 'source'}))
        self.get_pro.assert_awaited_once_with(2, ProConst.PRO_STATUS_CONTEST_USER)
        self.get_contest.assert_not_awaited()
        self.add_log.assert_not_awaited()
        source.assert_called_once()

    @patch('builtins.open')
    async def test_site_admin_without_contest_admin_role_cannot_read_source(self, source):
        self.chal.contest_id = 42
        self.chal.acct_id = 2
        self.acct.is_kernel = lambda: True
        self.get_contest.return_value = (None, SimpleNamespace(is_admin=lambda acct: False))
        with patch('services.code.config', SimpleNamespace(can_see_code_user=[1])):
            self.assertEqual(await self.get_code(), (('Eacces', 'Permission denied'), None, None))
        self.add_log.assert_not_awaited()
        source.assert_not_called()

    @patch('builtins.open')
    async def test_missing_contest_does_not_fall_back_to_site_permissions(self, source):
        self.chal.contest_id = 42
        self.chal.acct_id = 2
        self.acct.is_kernel = lambda: True
        err = ('Enoext', 'Contest not found')
        self.get_contest.return_value = (err, None)
        with patch('services.code.config', SimpleNamespace(can_see_code_user=[1])):
            self.assertEqual(await self.get_code(), (err, None, None))
        self.add_log.assert_not_awaited()
        source.assert_not_called()

    @patch('builtins.open', new_callable=mock_open, read_data='source')
    async def test_contest_admin_access_is_logged(self, source):
        self.chal.contest_id = 42
        self.chal.acct_id = 2
        contest = SimpleNamespace(is_admin=lambda acct: True)
        self.get_contest.return_value = (None, contest)
        self.assertEqual(await self.get_code(), (None, ProType.BATCH, {'main.cpp': 'source'}))
        self.get_contest.assert_awaited_once_with(42)
        self.get_pro.assert_awaited_once_with(2, ProConst.PRO_STATUS_CONTEST_USER)
        self.assertIs(self.add_log.await_args.kwargs['handler'].contest, contest)
        source.assert_called_once()
