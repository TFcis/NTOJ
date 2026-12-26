from handlers.prospec.common.code import ProblemCodeHandler


class BatchCodeHandler(ProblemCodeHandler):
    @staticmethod
    def format_source(files):
        return {'code': next(iter(files.values()))}
