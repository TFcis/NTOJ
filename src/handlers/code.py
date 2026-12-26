from handlers.base import RequestHandler, reqenv
from handlers.prospec.batch.code import BatchCodeHandler
from handlers.prospec.communication.code import CommunicationCodeHandler
from services.chal import ChalService
from services.code import CodeService
from services.pro import ProType
from utils.code_diff import diff_source_files


class CodeHandler(RequestHandler):
    @reqenv
    async def post(self):
        self.set_header('Cache-Control', 'private, no-store')
        try:
            chal_id = int(self.get_argument('chal_id'))
        except ValueError:
            return self.error(('Eparam', 'Invalid challenge ID'))
        err, chal = await ChalService.inst.get_chal(chal_id)
        if err:
            return self.error(err)

        err, problem_type, files = await CodeService.inst.get_code(chal, self.acct, self.request.remote_ip)
        if err:
            return self.error(err)

        if problem_type == ProType.BATCH:
            response = BatchCodeHandler.response(chal.compiler_type, files)
        elif problem_type == ProType.COMMUNICATION:
            response = CommunicationCodeHandler.response(chal.compiler_type, files)
        else:
            return self.error(('Enotsupport', 'Problem type not yet supported'))
        self.error(('S', response))


class CodeDiffHandler(RequestHandler):
    @reqenv
    async def get(self):
        self.set_header('Cache-Control', 'private, no-store')
        before = self.get_query_argument('before', '')
        after = self.get_query_argument('after', '')
        error = None
        diff = []
        challenges = []
        if before and after:
            sources = []
            for value in (before, after):
                try:
                    chal_id = int(value)
                except ValueError:
                    error = 'Enter two valid challenge IDs.'
                    break
                err, chal = await ChalService.inst.get_chal(chal_id)
                if not err:
                    err, _, files = await CodeService.inst.get_code(
                        chal, self.acct, self.request.remote_ip, require_files=True,
                    )
                if err:
                    error = f'Challenge #{chal_id}: {err[1]}'
                    break
                challenges.append(chal)
                sources.append(files)
            else:
                diff = list(diff_source_files(*sources))
        await self.render(
            'chal-diff', 'Compare Challenge Code', before=before, after=after,
            diff=diff, challenges=challenges, error=error,
        )
