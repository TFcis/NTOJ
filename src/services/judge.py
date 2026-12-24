import json
import decimal
import asyncio
import logging
from collections import deque

from tornado.websocket import websocket_connect

from services.rate import RateService
from services.log import LogService
from services.contest_scoreboard import ContestScoreboardRevealService

logger = logging.getLogger("tornado.application")

MAX_UPDATE_CHAL_TASK_CNT = 32

class ChallengeUpdateDispatcher:
    def __init__(self):
        self.pending = {}
        self.ready = asyncio.Queue()
        self.workers = []

    def start(self):
        if not self.workers:
            self.workers = [
                asyncio.create_task(self.worker())
                for _ in range(MAX_UPDATE_CHAL_TASK_CNT)
            ]

    def submit(self, server, ret):
        chal_id = int(json.loads(ret)["chal_id"])
        queue = self.pending.get(chal_id)

        if queue is None:
            queue = deque()
            self.pending[chal_id] = queue
            self.ready.put_nowait(chal_id)

        queue.append((server, ret))

    async def worker(self):
        while True:
            chal_id = await self.ready.get()
            queue = self.pending[chal_id]
            server, ret = queue.popleft()

            try:
                await server.response_handle(ret)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "Failed to update challenge %s", chal_id
                )
            finally:
                if queue:
                    self.ready.put_nowait(chal_id)
                else:
                    del self.pending[chal_id]

                self.ready.task_done()


_update_dispatcher = None

class JudgeServerService:
    def __init__(self, rs, server_name: str, server_url: str, codes_path: str, problems_path: str, judge_id) -> None:
        self.rs = rs
        self.server_name = server_name
        self.server_url = server_url
        self.judge_id = judge_id
        self.codes_path = codes_path
        self.problems_path = problems_path
        self.status = True
        self.ws = None

        self.chal_map = {}
        self.running_chal_cnt = 0

        self.main_task = None

    async def start(self):
        global _update_dispatcher

        if _update_dispatcher is None:
            _update_dispatcher = ChallengeUpdateDispatcher()

        _update_dispatcher.start()
        self.main_task = asyncio.create_task(self.connect_server())

    async def connect_server(self):
        try:
            self.ws = await websocket_connect(self.server_url)
        except:
            self.status = False
            logger.error(f"Failed to connect to judge server {self.server_name} at {self.server_url}", exc_info=True)
            return

        self.status = True
        self.running_chal_cnt = 0
        while self.status:
            ret = await self.ws.read_message()
            if ret is None:
                await self.offline_notice()
                self.status = False
                self.running_chal_cnt = 0
                break

            try:
                _update_dispatcher.submit(self, ret)
            except Exception as e:
                logger.error(f"Error handling response from judge server {self.server_name}: {e}", exc_info=True)

    async def response_handle(self, ret: str):
        from services.chal import ChalService, ChalConst, TotalResult, SubtaskResult, TestdataResult, MessageType
        res: dict = json.loads(ret)

        chal_id = res['chal_id']
        task_type = res['task']

        if task_type == "execute":
            result = res["testdata_result"]
            result["time"] = result["time"] // 10 ** 6
            result["memory"] = result["memory"] // 1024
            if result["status"] == ChalConst.STATE_AC:
                result["status"] = ChalConst.STATE_JUDGE
            await ChalService.inst.update_testdata_result(
                chal_id,
                TestdataResult(
                    result["id"],
                    result["status"],
                    result["time"],
                    result["memory"],
                    result["message"],
                    result["message_type"],
                ),
            )
            await self.rs.publish('chalstatesub', json.dumps({'chal_id': chal_id, **result}))

        elif task_type == "scoring":
            result = res["testdata_result"]
            result["time"] = result["time"] // 10 ** 6
            result["memory"] = result["memory"] // 1024
            await ChalService.inst.update_testdata_result(
                chal_id,
                TestdataResult(
                    result["id"],
                    result["status"],
                    result["time"],
                    result["memory"],
                    result["message"],
                    result["message_type"],
                ),
            )
            await self.rs.publish('chalstatesub', json.dumps({'chal_id': chal_id, **result}))

        elif task_type == "summary":
            result = res["result"]
            total_result = result["total_result"]
            message = ""
            if total_result["status"] in (ChalConst.STATE_CE, ChalConst.STATE_CLE):
                message = total_result["ce_message"]
            elif total_result["status"] in (ChalConst.STATE_ERR, ChalConst.STATE_JE):
                message = total_result["ie_message"]
            total_result["time"] = total_result["time"] // 10 ** 6
            total_result["memory"] = total_result["memory"] // 1024

            challenge = self.chal_map.get(chal_id)
            if challenge is None:
                return
            try:
                await ChalService.inst.update_total_result(
                    chal_id,
                    TotalResult(
                        total_result["status"],
                        total_result["time"],
                        total_result["memory"],
                        decimal.Decimal(total_result["score"]),
                        message,
                        total_result["message_type"],
                    ),
                )

                for subtask_id, subtask_result in result["subtask_results"].items():
                    subtask_result["time"] = subtask_result["time"] // 10 ** 6
                    subtask_result["memory"] = subtask_result["memory"] // 1024
                    await ChalService.inst.update_subtask_result(
                        chal_id,
                        SubtaskResult(
                            int(subtask_id),
                            subtask_result["status"],
                            subtask_result["time"],
                            subtask_result["memory"],
                            decimal.Decimal(subtask_result["score"]),
                        ),
                    )

                for testdata_result in result["testdata_results"].values():
                    testdata_result["time"] = testdata_result["time"] // 10 ** 6
                    testdata_result["memory"] = testdata_result["memory"] // 1024
                    await ChalService.inst.update_testdata_result(
                        chal_id,
                        TestdataResult(
                            testdata_result["id"],
                            testdata_result["status"],
                            testdata_result["time"],
                            testdata_result["memory"],
                            testdata_result["message"],
                            MessageType(testdata_result["message_type"]),
                        ),
                    )

            finally:
                self.chal_map.pop(chal_id)
                self.running_chal_cnt = max(0, self.running_chal_cnt - 1)

            await self.rs.publish(
                'judgechalcnt_sub',
                json.dumps(
                    {
                        "judge_id": self.judge_id,
                        "chal_cnt": self.running_chal_cnt,
                    }
                ),
            )
            await RateService.inst.refresh_acct_rate(challenge['acct_id'])
            await self.rs.publish('challiststatesub', chal_id)
            await self.rs.publish('chalstatesub', json.dumps({'chal_id': chal_id, **result}))

            pro_id = challenge['pro_id']
            contest_id = challenge['contest_id']
            if contest_id != 0:
                await self.rs.hdel(f'contest_{contest_id}_scores', str(pro_id))
                scoreboard_update = await ContestScoreboardRevealService(
                    ChalService.inst.db
                ).build_update(contest_id, chal_id)
                await self.rs.publish(
                    'contestnewchalsub', scoreboard_update.dumps()
                )

            # NOTE: Recalculate problem rate
            await RateService.inst.refresh_pro_ac_rate(pro_id, contest_id)
            await RateService.inst.refresh_pro_topcoder(pro_id)

    async def disconnect_server(self):
        if not self.status:
            return ('Ejudge', 'Judge already disconnected')

        try:
            self.status = False
            self.running_chal_cnt = 0
            self.ws.close()
            self.main_task.cancel()
            self.main_task = None
        except:
            logger.error(f"Failed to disconnect judge server {self.server_name}", exc_info=True)
            return ('Ejudge', 'Disconnect judge failed')

        return None

    def get_server_status(self):
        return (
            None,
            {
                'name': self.server_name,
                'judge_id': self.judge_id,
                'status': self.status,
                'running_chal_cnt': self.running_chal_cnt,
            },
        )

    async def send(self, data):
        if self.status:
            self.running_chal_cnt += 1
            await self.rs.publish(
                'judgechalcnt_sub',
                json.dumps(
                    {
                        "judge_id": self.judge_id,
                        "chal_cnt": self.running_chal_cnt,
                    }
                ),
            )

            data['code_path'] = f"{self.codes_path}/{data['code_path']}"
            if 'code_paths' in data:
                data['code_paths'] = [
                    {
                        **source,
                        'path': f"{self.codes_path}/{source['path']}",
                    }
                    for source in data['code_paths']
                ]
            data['res_path'] = f"{self.problems_path}/{data['res_path']}"

            await self.ws.write_message(json.dumps(data))

    async def offline_notice(self):
        await LogService.inst.add_log(f"Judge {self.server_name} offline", "judge.offline")


class JudgeServerClusterService:
    def __init__(self, rs, server_urls: list[dict]) -> None:
        JudgeServerClusterService.inst = self
        self.queue = asyncio.PriorityQueue()
        self.rs = rs
        self.servers: list[JudgeServerService] = []
        self.idx = 0

        for judge_id, server in enumerate(server_urls):
            url = server.get('url')
            name = server.get('name')
            codes_path = server.get('codes_path')
            problems_path = server.get('problems_path')

            # TODO: add log
            if url is None:
                continue

            if codes_path is None:
                continue

            if problems_path is None:
                continue

            if name is None:
                name = f'JudgeServer-{judge_id}'

            self.servers.append(JudgeServerService(self.rs, name, url, codes_path, problems_path, judge_id))

    async def start(self) -> None:
        for idx, judge_server in enumerate(self.servers):
            await self.queue.put([0, idx])
            await judge_server.start()

    async def connect_server(self, idx):
        if idx < 0 or idx >= len(self.servers):
            return ('Eparam', 'Invalid judge index')

        if not self.servers[idx].status:
            await self.servers[idx].start()

            if not self.servers[idx].status:
                return ('Ejudge', 'Connect judge failed')

        await self.queue.put([0, idx])
        return None

    async def disconnect_server(self, idx):
        if idx < 0 or idx >= len(self.servers):
            return ('Eparam', 'Invalid judge index')

        if err := await self.servers[idx].disconnect_server():
            return err

        return None

    async def disconnect_all_server(self) -> None:
        for server in self.servers:
            await self.queue.get()
            await server.disconnect_server()

    def get_server_status(self, idx):
        if idx < 0 or idx >= len(self.servers):
            return ('Eparam', 'Invalid judge index'), None

        _, status = self.servers[idx].get_server_status()
        return None, status

    def get_servers_status(self) -> list[dict]:
        status_list: list[dict] = []
        for server in self.servers:
            _, status = server.get_server_status()
            status_list.append(status)

        return status_list

    def is_server_online(self) -> bool:
        for server in self.servers:
            _, status = server.get_server_status()
            if status['status']:
                return True

        return False

    async def send(self, data, pro_id, contest_id) -> None:
        # priority impl

        if not self.is_server_online():
            return

        while True:
            running_cnt, idx = await self.queue.get()
            _, status = self.get_server_status(idx)
            if not status['status']:
                continue

            judge_id = status['judge_id']

            if data['chal_id'] in self.servers[judge_id].chal_map:
                await self.queue.put([running_cnt, idx])
                break

            server = self.servers[judge_id]
            chal_id = data['chal_id']
            server.chal_map[chal_id] = {"pro_id": pro_id, "contest_id": contest_id, "acct_id": data['acct_id']}
            try:
                await server.send(data)
            except Exception:
                if server.chal_map.pop(chal_id, None) is not None:
                    server.running_chal_cnt = max(0, server.running_chal_cnt - 1)
                raise
            finally:
                self.queue.put_nowait([server.running_chal_cnt, idx])

            break
