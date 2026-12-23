import asyncio
import json
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal

import config
from tornado.websocket import WebSocketClosedError

from handlers.base import UnifiedWebSocketHandler
from services.chal import ChalService, Challenge, MessageType
from services.contest_access import ContestAccess
from services.contests import ChallengeResultStyle, ContestService
from services.pro import ProConst, ProService
from services.user import UserService


def _encode_result(value):
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Cannot encode {type(value).__name__}")


def _hide_messages(result):
    for key in ("message", "ce_message", "ie_message"):
        if key in result:
            result[key] = ""
    if "message_type" in result:
        result["message_type"] = MessageType.NONE


async def _challenge_view(conn, chal):
    err, viewer = await UserService.inst.info_acct(conn.acct_id)
    if err:
        return None

    if chal.contest_id:
        statuses = ProConst.PRO_STATUS_CONTEST_USER
    elif viewer.is_kernel():
        statuses = ProConst.PRO_STATUS_FULL
    else:
        statuses = ProConst.PRO_STATUS_NORMAL_USER
    err, pro = await ProService.inst.get_pro(chal.pro_id, statuses)
    if err:
        return None

    access = None
    if chal.contest_id:
        err, contest = await ContestService.inst.get_contest(chal.contest_id)
        if err:
            return None
        access = ContestAccess.resolve(contest, viewer)
        if not access.can_view_challenge_update(chal.acct_id):
            return None
    return viewer, pro, access


@dataclass
class _Subscription:
    challenges: dict[int, Challenge] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class _ChallengeChannel:
    """Serialize the initial snapshot with live events on each subscription."""

    def __init__(self):
        self.subscriptions = {}

    async def register(self, conn):
        self.subscriptions[conn] = _Subscription()

    async def unregister(self, conn):
        self.subscriptions.pop(conn, None)

    async def handle_custom_message(self, conn, msg_type, data):
        if msg_type != f"{self.channel}_init":
            return False

        subscription = self.subscriptions.get(conn)
        if subscription is None:
            return True
        try:
            chal_ids = self.parse_ids(data)
        except (TypeError, ValueError, AttributeError):
            return True

        async with subscription.lock:
            subscription.challenges.clear()
            for chal_id in chal_ids:
                if self.subscriptions.get(conn) is not subscription:
                    break
                err, chal = await ChalService.inst.get_chal(chal_id, with_result=self.with_details)
                if err:
                    continue
                subscription.challenges[chal_id] = replace(
                    chal, total_result=None, subtask_results=None, testdata_results=None
                )
                data = await self.snapshot(conn, chal)
                if data is not None and self.subscriptions.get(conn) is subscription:
                    try:
                        await conn.write_message(json.dumps({"type": self.channel, "data": data}))
                    except WebSocketClosedError:
                        break
        return True

    async def message(self, conn, data):
        subscription = self.subscriptions.get(conn)
        if subscription is None:
            return None
        chal_id, payload = self.parse_update(data)
        async with subscription.lock:
            chal = subscription.challenges.get(chal_id)
            if chal is None or self.subscriptions.get(conn) is not subscription:
                return None
            result = await self.format_update(conn, chal, payload)
            if self.subscriptions.get(conn) is subscription:
                return result
        return None


class ChalListStateCallback(_ChallengeChannel):
    channel = "challiststatesub"
    with_details = False

    @staticmethod
    def parse_ids(data):
        return [int(chal_id) for chal_id in json.loads(data).get("chal_ids", [])[:20]]

    @staticmethod
    def parse_update(data):
        return int(data), None

    async def snapshot(self, conn, chal):
        return await self.format_update(conn, chal, None)

    async def format_update(self, conn, chal, _payload):
        view = await _challenge_view(conn, chal)
        if view is None:
            return None
        viewer, _, access = view
        err, total = await ChalService.inst.get_total_result(chal.chal_id)
        if err:
            return None

        result = asdict(total)
        can_see_message = viewer.acct_id == chal.acct_id or access is not None
        if not can_see_message and viewer.is_kernel() and viewer.acct_id in config.can_see_code_user:
            owner = await conn.rs.get(f"{chal.pro_id}_owner")
            can_see_message = owner is None or viewer.acct_id in getattr(config, "lock_user_list", ())
        if not can_see_message:
            _hide_messages(result)
        return json.dumps({"chal_id": chal.chal_id, **result}, default=_encode_result)


def _pretest_results(results, configs):
    return {
        result_id: result
        for result_id, result in results.items()
        if (entry := configs.get(int(result_id))) is not None and not entry.is_system_test()
    }


class ChalStateCallback(_ChallengeChannel):
    channel = "chalstatesub"
    with_details = True

    @staticmethod
    def parse_ids(data):
        return [int(data)]

    @staticmethod
    def parse_update(data):
        payload = json.loads(data)
        return payload.get("chal_id"), payload

    async def snapshot(self, conn, chal):
        total = chal.total_result
        if total is None:
            return None
        return await self.format_update(conn, chal, {
            "chal_id": chal.chal_id,
            "total_result": {
                "status": total.state, "time": total.time, "memory": total.memory,
                "score": total.rate, "message": total.message, "message_type": total.message_type,
            },
            "subtask_results": {
                key: {
                    "status": result.state, "time": result.time,
                    "memory": result.memory, "score": result.rate,
                }
                for key, result in (chal.subtask_results or {}).items()
            },
            "testdata_results": {
                key: {
                    "status": result.state, "time": result.time, "memory": result.memory,
                    "message": result.message, "message_type": result.message_type,
                }
                for key, result in (chal.testdata_results or {}).items()
            },
        })

    async def format_update(self, conn, chal, payload):
        view = await _challenge_view(conn, chal)
        if view is None:
            return None
        viewer, pro, access = view
        is_owner = viewer.acct_id == chal.acct_id
        if access is not None:
            if access.is_admin:
                return json.dumps(payload, default=_encode_result)
            payload = await self._apply_contest_style(chal, pro.config, access, payload)
            if payload is None:
                return None
        if not is_owner and (access is not None or not viewer.is_kernel()):
            _hide_messages(payload)
            if "total_result" in payload:
                _hide_messages(payload["total_result"])
            for result in payload.get("testdata_results", {}).values():
                _hide_messages(result)
        return json.dumps(payload, default=_encode_result)

    async def _apply_contest_style(self, chal, config, access, payload):
        contest = access.contest
        style = contest.pro_list.get(chal.pro_id, {}).get("challenge_style", ChallengeResultStyle.FULL)
        personal_pretest = contest.enable_system_test and access.session.is_running(access.resolved_at)
        contest_pretest = contest.enable_system_test and contest.configured_session().is_running(access.resolved_at)

        if "total_result" not in payload and "id" in payload:
            if style in (ChallengeResultStyle.TOTAL_ONLY, ChallengeResultStyle.SUBTASK_ONLY):
                return None
            testdata = config.testdatas.get(int(payload["id"]))
            if personal_pretest and testdata is not None and testdata.is_system_test():
                return None
            if style == ChallengeResultStyle.STATE_COUNT:
                err, results = await ChalService.inst.get_testdata_results(chal.chal_id)
                if err:
                    return None
                if contest_pretest:
                    results = _pretest_results(results, config.testdatas)
                return {"chal_id": chal.chal_id, "state_count": Counter(result.state for result in results.values())}
            return payload

        if style == ChallengeResultStyle.TOTAL_ONLY:
            return {"chal_id": chal.chal_id, "total_result": payload["total_result"]}

        if "subtask_results" in payload and (
            personal_pretest or (contest_pretest and style in (ChallengeResultStyle.FULL, ChallengeResultStyle.SUBTASK_ONLY))
        ):
            payload["subtask_results"] = _pretest_results(payload["subtask_results"], config.subtask_configs)

        if style == ChallengeResultStyle.SUBTASK_ONLY:
            payload.pop("testdata_results", None)
        elif "testdata_results" in payload:
            results = payload["testdata_results"]
            if personal_pretest or (contest_pretest and style == ChallengeResultStyle.FULL):
                results = _pretest_results(results, config.testdatas)
            if style == ChallengeResultStyle.STATE_COUNT:
                results = {"state_count": Counter(result["status"] for result in results.values())}
            payload["testdata_results"] = results

        return payload


class ChalListCallback:
    async def register(self, conn):
        pass

    async def unregister(self, conn):
        pass

    async def message(self, conn, data):
        return data


def register_challenge_channels():
    UnifiedWebSocketHandler.register_channel_callback("challist_sub", ChalListCallback())
    UnifiedWebSocketHandler.register_channel_callback(ChalListStateCallback.channel, ChalListStateCallback())
    UnifiedWebSocketHandler.register_channel_callback(ChalStateCallback.channel, ChalStateCallback())
