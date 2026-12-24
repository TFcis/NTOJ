from handlers.base import reqenv, RequestHandler
from services.contest_access import ContestPermission
from services.contest_scoreboard import scoreboard_window
from services.contests import ContestMode, ContestService
from services.pro import ProConst, ProService
from services.rate import RateService


class ContestProsetHandler(RequestHandler):
    @reqenv
    async def get(self):
        try:
            pageoff = int(self.get_argument("pageoff", default="0"))
            if pageoff < 0:
                pageoff = 0
        except ValueError:
            return self.error(("Eparam", "Invalid page offset"))

        show_ac_ratio = False
        if not self.contest_access.has(ContestPermission.VIEW_PROBLEM_SET):
            return self.error(('Eacces', 'Permission denied'))

        _, acct_rates = await RateService.inst.map_rate_acct(self.acct, contest_id=self.contest.contest_id)
        _, prolist = await ProService.inst.list_pro(ProConst.PRO_STATUS_CONTEST_USER)

        prolist_order = {pro_id: idx for idx, pro_id in enumerate(self.contest.pro_list.keys())}
        prolist = sorted(filter(lambda pro: self.contest.is_pro(pro.pro_id), prolist),
                              key=lambda pro: prolist_order[pro.pro_id])

        pro_total_cnt = len(prolist)
        prolist = prolist[pageoff: pageoff + 40]

        is_ioi = self.contest.contest_mode == ContestMode.IOI
        own_scores = {}
        if is_ioi:
            end_time, score_context, _ = scoreboard_window(self.contest_access)
            own_scores = await ContestService.inst.get_own_ioi_scores(
                self.contest, [pro.pro_id for pro in prolist], self.acct.acct_id,
                end_time, score_context,
            )
        score_map: dict[int, dict] = {}
        for pro in prolist:
            pro_id = pro.pro_id
            score_map[pro_id] = {'score': own_scores.get(pro_id, 0), 'state': acct_rates.get(pro_id, {}).get('state')}

        if self.contest.is_public_scoreboard or self.contest_access.is_admin:
            show_ac_ratio = True
            for pro in prolist:
                _, rate = await RateService.inst.get_pro_ac_rate(pro.pro_id, contest_id=self.contest.contest_id)
                score_map[pro.pro_id]['rate_data'] = rate

        await self.render('contests/proset', f"{self.contest.name} - Problems", contest=self.contest, show_ac_ratio=show_ac_ratio,
                          prolist=prolist, pro_total_cnt=pro_total_cnt, score_map=score_map, pageoff=pageoff)
