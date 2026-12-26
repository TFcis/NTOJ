import logging
import os
from types import SimpleNamespace

import config
from services.chal import COMPILER_INFOS, Challenge
from services.contests import ContestService
from services.log import LogService
from services.pro import ProConst, ProService
from services.prospec.program import get_submission_filenames
from services.prospec.registry import get_problem_spec
from services.user import Account

logger = logging.getLogger("tornado.application")


def resolve_challenge_code_path(chal_id: int, filename: str) -> str:
    """Resolve one source filename without allowing it to escape code/<chal_id>."""
    if (
        not isinstance(filename, str)
        or not filename
        or "\\" in filename
        or "\x00" in filename
        or filename in (".", "..")
        or filename != os.path.basename(filename)
    ):
        raise ValueError("Invalid source filename")

    challenge_root = os.path.realpath(os.path.join("code", str(chal_id)))
    source_path = os.path.realpath(os.path.join(challenge_root, filename))
    if os.path.commonpath((challenge_root, source_path)) != challenge_root:
        raise ValueError("Invalid source filename")
    return source_path


async def can_view_challenge_code(rs, viewer, owner_id, pro_id, contest=None) -> bool:
    if viewer.acct_id == owner_id:
        return True
    if contest is not None:
        return contest.is_admin(viewer)
    if not viewer.is_kernel() or viewer.acct_id not in config.can_see_code_user:
        return False
    return await rs.get(f"{pro_id}_owner") is None or viewer.acct_id in getattr(config, "lock_user_list", ())


class CodeService:
    def __init__(self, db, rs):
        self.db = db
        self.rs = rs
        CodeService.inst = self

    async def get_code(
        self,
        chal: Challenge,
        query_acct: Account,
        query_acct_ip: str,
        *,
        require_files: bool = False,
    ):
        """Return the problem type and authorized source files by filename."""
        if chal.contest_id:
            allow_statuses = ProConst.PRO_STATUS_CONTEST_USER
        elif query_acct.is_kernel():
            allow_statuses = ProConst.PRO_STATUS_KERNEL_USER
        else:
            allow_statuses = ProConst.PRO_STATUS_NORMAL_USER

        err, pro = await ProService.inst.get_pro(chal.pro_id, allow_statuses)
        if err:
            return err, None, None

        if query_acct.acct_id != chal.acct_id:
            contest = None
            if chal.contest_id:
                err, contest = await ContestService.inst.get_contest(chal.contest_id)
                if err:
                    return err, None, None
            if not await can_view_challenge_code(self.rs, query_acct, chal.acct_id, chal.pro_id, contest):
                return ('Eacces', 'Permission denied'), None, None

            await LogService.inst.add_log(
                f"{query_acct.name} viewed challenge #{chal.chal_id}", "manage.chal.view",
                handler=SimpleNamespace(
                    acct=query_acct, request=SimpleNamespace(remote_ip=query_acct_ip), contest=contest,
                ),
            )

        try:
            spec = get_problem_spec(pro.problem_type)
        except NotImplementedError as exc:
            return ('Enotsupport', str(exc)), None, None
        try:
            filenames = get_submission_filenames(
                spec, pro.config.spec_config, COMPILER_INFOS[chal.compiler_type].source_ext,
            )
            paths = [resolve_challenge_code_path(chal.chal_id, name) for name in filenames]
        except (TypeError, ValueError):
            return ('Eparam', 'Invalid source filename'), None, None

        files = {}
        for filename, path in zip(filenames, paths):
            try:
                with open(path, encoding='utf-8', newline='') as source:
                    files[filename] = source.read()
            except FileNotFoundError:
                if require_files:
                    return ('Enoext', 'Source file not found'), None, None
                files[filename] = 'ERROR: The code is lost on the server.'
            except (OSError, UnicodeError):
                logger.exception("Error reading code for challenge %s", chal.chal_id)
                if require_files:
                    return ('Eunk', 'Failed to read source file'), None, None
                files[filename] = 'ERROR: Failed to read the code from the server.'

        return None, pro.problem_type, files
