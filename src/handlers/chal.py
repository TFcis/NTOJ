import json
from collections import defaultdict

from handlers.base import ActionDispatcher, RequestHandler, reqenv, require_permission
from handlers.chal_ws import register_challenge_channels
from handlers.contests.base import contest_require_permission
from services.contest_access import ContestPermission
from services.code import can_view_challenge_code
from services.chal import (
    ChalService,
    ChalSearchingParamBuilder,
    ChalConst,
    Compiler,
    COMPILER_INFOS,
    MessageType,
)
from services.pro import ProService, ProConst, ProType
from services.user import UserConst
from services.rate import RateService
from utils.numeric import parse_str_to_list

chal_dispatcher = ActionDispatcher()
register_challenge_channels()


class ChalListHandler(RequestHandler):
    @reqenv
    async def get(self):
        try:
            pageoff = int(self.get_argument("pageoff", default="0"))
            if pageoff < 0:
                pageoff = 0
        except ValueError:
            return self.error(("Eparam", "Invalid page offset"))
        try:
            state = int(self.get_argument("state", default="0"))
            if state != 0 and state not in ChalConst.STATE_STR: # NOTE: 0 stands for all states
                raise ValueError()
        except ValueError:
            return self.error(("Eparam", "Invalid state"))

        try:
            compiler_type = int(self.get_argument("compiler_type", default="-1"))
            if compiler_type != -1:
                Compiler(compiler_type)
        except ValueError:
            return self.error(("Eparam", "Invalid compiler type"))

        ppro_id = self.get_argument("pro_id", default="")
        pacct_id = self.get_argument("acct_id", default="")


        query_pros = self._parse_problem_filter(ppro_id)
        query_accts = self._parse_account_filter(pacct_id)

        flt_builder = ChalSearchingParamBuilder()
        flt_builder.state(state).compiler(compiler_type)

        isadmin = self._setup_permissions(flt_builder)
        query_accts = self._apply_contest_filters(flt_builder, query_accts)

        flt = flt_builder.pro(query_pros).acct(query_accts).build()
        _, chal_cnt = await ChalService.inst.get_chals_count(flt)
        _, challist = await ChalService.inst.list_chal(pageoff, 20, flt)

        for chal in challist:
            chal.compiler_type = COMPILER_INFOS[chal.compiler_type].version_name

        title = "Challenges"
        if self.contest:
            title = f"{self.contest.name} - Challenges"

        await self.render(
            "challist",
            title,
            chal_cnt=chal_cnt,
            challist=challist,
            flt=flt,
            pageoff=pageoff,
            ppro_id=ppro_id,
            pacct_id=pacct_id,
            isadmin=isadmin,
            contest=self.contest,
        )

    def _parse_problem_filter(self, ppro_id: str) -> list[int] | None:
        query_pros = parse_str_to_list(ppro_id)
        return None if len(query_pros) == 0 else query_pros

    def _parse_account_filter(self, pacct_id: str) -> list[int] | None:
        query_accts = parse_str_to_list(pacct_id)
        return None if len(query_accts) == 0 else query_accts

    def _setup_permissions(self, flt_builder: ChalSearchingParamBuilder) -> bool:
        if self.contest:
            assert self.contest_access
            return self.contest_access.is_admin
        else:
            isadmin = self.acct.is_kernel()
            if isadmin:
                flt_builder.pro_statuses(ProConst.PRO_STATUS_KERNEL_USER)
            return isadmin

    def _apply_contest_filters(
        self,
        flt_builder: ChalSearchingParamBuilder,
        query_accts: list[int] | None,
    ) -> list[int] | None:
        if not self.contest:
            return query_accts

        flt_builder.contest(self.contest.contest_id)
        flt_builder.pro_statuses(ProConst.PRO_STATUS_CONTEST_USER)

        return self.contest_access.visible_challenge_accounts(query_accts)


class ChalHandler(RequestHandler):
    @reqenv
    @contest_require_permission(ContestPermission.MEMBER)
    async def get(self, chal_id: int = None):
        try:
            chal_id = int(chal_id)
        except (ValueError, TypeError):
            return self.error(("Eparam", "Invalid challenge id"))

        err, chal = await ChalService.inst.get_chal(chal_id, with_result=True)
        if err:
            return self.error(err)

        allow_statuses = ProConst.PRO_STATUS_NORMAL_USER
        if chal.contest_id and not self.contest:
            return self.error(("Enoext", "Contest not found"))

        elif self.contest:
            if chal.contest_id != self.contest.contest_id:
                return self.error(("Eacces", "Permission denied"))
            if not self.contest_access.can_view_challenge(chal.acct_id):
                return self.error(("Eacces", "Permission denied"))
            allow_statuses = ProConst.PRO_STATUS_CONTEST_USER

        elif self.acct.is_kernel():
            allow_statuses = ProConst.PRO_STATUS_KERNEL_USER

        err, pro = await ProService.inst.get_pro(chal.pro_id, allow_statuses)
        if err:
            return self.error(err)

        source_filenames = []
        if pro.problem_type == ProType.COMMUNICATION:
            from services.prospec.communication import (
                CommunicationConfig,
                communication_spec,
            )
            from services.prospec.program import get_submission_filenames

            spec_config = pro.config.spec_config
            assert isinstance(spec_config, CommunicationConfig)
            source_ext = COMPILER_INFOS[chal.compiler_type].source_ext
            source_filenames = get_submission_filenames(
                communication_spec, spec_config, source_ext
            )

        chal.compiler_type = COMPILER_INFOS[chal.compiler_type].version_name

        rechal = self.acct.is_kernel()
        if self.contest:
            rechal = rechal and self.contest_access.is_admin

        testdata_to_subtasks = defaultdict(list)
        for subtask_config in pro.config.subtask_configs.values():
            for testdata in subtask_config.testdatas:
                testdata_to_subtasks[testdata.testdata_id].append(subtask_config.subtask_id)

        await self.render(
            "chal",
            f"Challenge - {chal.chal_id}",
            pro=pro,
            chal=chal,
            can_view_message=await can_view_challenge_code(
                self.rs, self.acct, chal.acct_id, chal.pro_id, self.contest,
            ),
            contest=self.contest,
            rechal=rechal,
            testdata_to_subtasks=testdata_to_subtasks,
            source_filenames=source_filenames,
        )
        return

    @reqenv
    @require_permission([UserConst.ACCTTYPE_USER, UserConst.ACCTTYPE_KERNEL])
    @contest_require_permission(ContestPermission.ADMIN)
    async def post(self, chal_id: int = None):
        try:
            chal_id = int(chal_id)
        except (ValueError, TypeError):
            return self.error(("Eparam", "Invalid challenge id"))

        self.path_args = [chal_id]  # Store for action methods
        reqtype = self.get_argument("reqtype")
        return await chal_dispatcher.dispatch(self, reqtype)

    @chal_dispatcher.action("reject")
    async def reject_challenge(self):
        chal_id = (
            self.path_args[0]
            if hasattr(self, "path_args")
            else int(self.get_argument("chal_id"))
        )
        reason = self.get_argument("reason")
        if err := self.len_check(reason, 0, 1024, "reason"):
            return self.error(err)

        if not self.contest and not self.acct.is_kernel():
            return self.error((("Eacces", "Permission denied")))

        err, chal = await ChalService.inst.get_chal(chal_id, with_result=True)
        if err:
            return self.error(err)
        if self.contest and chal.contest_id != self.contest.contest_id:
            return self.error(("Eacces", "Permission denied"))

        chal.total_result.reset()
        chal.total_result.message = reason
        chal.total_result.message_type = MessageType.TEXT
        chal.total_result.state = ChalConst.STATE_REJECTED
        await ChalService.inst.update_total_result(chal_id, chal.total_result)

        for r in chal.subtask_results.values():
            r.reset()
            r.state = ChalConst.STATE_REJECTED
            await ChalService.inst.update_subtask_result(chal_id, r)

        for r in chal.testdata_results.values():
            r.reset()
            r.state = ChalConst.STATE_REJECTED
            await ChalService.inst.update_testdata_result(chal_id, r)

        await RateService.inst.refresh_pro_topcoder(chal.pro_id)

        await self.add_log(
            f"{self.acct.name}(#{self.acct.acct_id}) reject chal#{chal_id}.",
            "manage.chal.reject",
            {"reason": reason},
        )

        self.error(("S", ""))
