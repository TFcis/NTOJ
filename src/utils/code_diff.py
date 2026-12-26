from difflib import unified_diff
from itertools import islice


def diff_source_files(before: dict[str, str], after: dict[str, str]):
    """Match source names without their compiler-specific extension."""
    before = {name.rsplit('.', 1)[0]: (name, code) for name, code in before.items()}
    after = {name.rsplit('.', 1)[0]: (name, code) for name, code in after.items()}
    for key in sorted(before.keys() | after.keys()):
        old_name, old_code = before.get(key, (None, ''))
        new_name, new_code = after.get(key, (None, ''))
        raw_diff = unified_diff(
            old_code.splitlines(keepends=True), new_code.splitlines(keepends=True),
        )
        lines = []
        for line in islice(raw_diff, 2, None):
            lines.append(line.rstrip('\r\n'))
            if line.startswith(('+', '-')) and not line.endswith(('\n', '\r')):
                lines.append('\\ No newline at end of file')
        yield old_name, new_name, lines
