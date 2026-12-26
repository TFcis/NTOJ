"""Shared response formatting for compiled-program code handlers."""

from tornado.escape import xhtml_escape

from services.chal import Compiler


class ProblemCodeHandler:
    @staticmethod
    def format_source(files):
        raise NotImplementedError

    @classmethod
    def response(cls, compiler_type: Compiler, files: dict[str, str]) -> dict:
        language = {
            Compiler.RUST: 'rust',
            Compiler.PYTHON3: 'python',
            Compiler.JAVA: 'java',
        }.get(compiler_type, 'cpp')
        escaped_files = {name: xhtml_escape(code) for name, code in files.items()}
        return {'compiler_type': language, **cls.format_source(escaped_files)}
