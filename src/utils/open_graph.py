import datetime
import re
from dataclasses import replace
from urllib.parse import urlsplit

import config
from services.board import BoardConst, BoardService
from services.bulletin import BulletinService
from services.chal import ChalConst, ChalService
from services.contests import Contest, ContestMode, ContestTimeMode
from services.pro import ProConst, ProService
from services.rate import RateService
from services.user import UserConst, UserService


def _profile_image(photo: str, acct_id: int) -> str:
    try:
        url = urlsplit(photo)
        if url.scheme in ("http", "https") and url.hostname and url.username is None:
            return photo
    except ValueError:
        pass
    return f"https://www.gravatar.com/avatar/{acct_id}?d=identicon&f=y&s=480"


def _contest_description(contest: Contest) -> str:
    scoring = "IOI" if contest.contest_mode == ContestMode.IOI else "ICPC"
    if contest.contest_time_mode == ContestTimeMode.FLEXIBLE:
        duration = datetime.timedelta(seconds=contest.contest_duration)
        timing = f"Flexible time ({duration} per contestant)"
    else:
        timing = "Fixed time"
    scoreboard = "Public scoreboard" if contest.is_public_scoreboard else "Private scoreboard"
    start, end = (
        value.astimezone(config.TIMEZONE).isoformat(sep=" ", timespec="minutes")
        for value in (contest.contest_start, contest.contest_end)
    )
    return f"{scoring} | {timing} | {scoreboard} | {start} to {end}"


async def get_open_graph(page: str, site_url: str, path: str, contest: Contest | None) -> dict[str, str]:
    """Build a public preview, even for a request from a signed-in administrator."""
    og = {
        "title": config.SITE_TITLE,
        "description": getattr(config, "SITE_DESC", config.SITE_TITLE),
        "site_name": config.SITE_TITLE,
        "url": site_url + path,
        "image": site_url + "/src/img/board.png",
        "image_alt": "Blue sky and clouds",
    }
    # Every contest URL shares the contest's public info, not the contents of its subpage.
    if contest is not None and re.match(r"contests/[0-9]+(?:/|$)", page):
        og.update(title=contest.name, description=_contest_description(contest))
        return og

    match = re.fullmatch(r"(bulletin|board|acct|pro|chal)/([0-9]{1,10})/?", page)
    if not match:
        return og
    section, raw_id = match.groups()
    item_id = int(raw_id)
    if not 0 < item_id <= 2**31 - 1:
        return og

    match section:
        case "bulletin":
            err, bulletin = await BulletinService.inst.get_bulletin(item_id)
            if not err:
                content = bulletin["content"]
                og.update(title=bulletin["title"], description=content[:247] + "..." if len(content) > 250 else content)
        case "board":
            err, board = await BoardService.inst.get_board(item_id)
            if not err and board["status"] == BoardConst.STATUS_ONLINE:
                og.update(title=board["name"], description="Leaderboard | Online")
        case "acct":
            err, acct = await UserService.inst.info_acct(item_id)
            if err or acct.is_guest():
                return og
            public_acct = replace(acct, acct_type=UserConst.ACCTTYPE_USER)
            err, rates = await RateService.inst.map_rate_acct(public_acct)
            if err:
                return og
            err, problems = await ProService.inst.list_pro(ProConst.PRO_STATUS_NORMAL_USER)
            if err:
                return og
            err, counts = await RateService.inst.get_acct_rate_and_chal_cnt(public_acct)
            if err:
                return og
            solved = sum(rates.get(pro.pro_id, {}).get("state") == ChalConst.STATE_AC for pro in problems)
            accepted, total = counts["ac_cnt"], counts["all_cnt"]
            ratio = accepted / total if total else 0
            stats = f"Accepted: {solved}/{len(problems)} | AC Ratio: {ratio:.1%} ({accepted}/{total})"
            motto = acct.motto.strip()
            og.update(
                title=acct.name,
                description=f"{motto} | {stats}" if motto else stats,
                image=_profile_image(acct.photo, item_id),
                image_alt=f"Profile photo for {acct.name}",
            )
        case "pro":
            name = await ProService.inst.get_public_problem_name(item_id)
            if name is not None:
                err, rates = await RateService.inst.get_pro_ac_rate(item_id)
                if not err:
                    accepted, total = rates["ac_chal_cnt"], rates["all_chal_cnt"]
                    ratio = accepted / total if total else 0
                    description = f"AC rate: {ratio:.2%} ({accepted}/{total})"
                    err, topcoder_id = await RateService.inst.get_pro_topcoder(item_id)
                    if not err and topcoder_id is not None:
                        err, topcoder = await UserService.inst.info_acct(topcoder_id)
                        if not err:
                            description += f" | TopCoder: {topcoder.name}"
                    og.update(title=f"{item_id} - {name}", description=description)
        case "chal":
            err, chal = await ChalService.inst.get_chal(item_id)
            # The public challenge route cannot open contest challenges.
            if not err and chal.contest_id == 0:
                name = await ProService.inst.get_public_problem_name(chal.pro_id)
                if name is not None:
                    err, result = await ChalService.inst.get_total_result(item_id)
                    if not err:
                        status = ChalConst.STATE_STR[result.state]
                        score = result.rate
                        err, acct = await UserService.inst.info_acct(chal.acct_id)
                        if not err:
                            og.update(title=f"Challenge #{item_id} - {name}", description=f"Submitter: {acct.name} Status: {status} Score: {score}")
    return og
