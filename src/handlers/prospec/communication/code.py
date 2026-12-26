from handlers.prospec.common.code import ProblemCodeHandler


class CommunicationCodeHandler(ProblemCodeHandler):
    @staticmethod
    def format_source(files):
        return {
            'files': [{'filename': filename, 'code': code} for filename, code in files.items()]
        }
