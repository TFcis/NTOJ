import config
from tornado.escape import json_encode


def gen_page_title(title: str, site_title: str = None):
    if site_title is None:
        site_title = config.SITE_TITLE

    text = f"{title} | {site_title}" if title else site_title
    return f"<script>document.title = {json_encode(text)};</script>"


def markdown_escape(code: str) -> str:
    return code.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")


def pro_idx_to_pro_alphabet(num: int) -> str:
    s = "p"

    if num >= 26:
        i = num // 26 - 1
        num %= 26
        s += chr(65 + i)

    s += chr(65 + num)

    return s


def contest_problem_prefixes(contest) -> dict[int, str]:
    if contest is None:
        return {}
    return {
        pro_id: f"{pro_idx_to_pro_alphabet(idx)}. "
        for idx, pro_id in enumerate(contest.pro_list)
    }


def problem_display_name(pro, prefixes: dict[int, str]) -> str:
    prefix = prefixes.get(pro.pro_id, "")
    label = prefix.removesuffix(". ")
    if not label or pro.name == label or pro.name.startswith((f"{label}.", f"{label} ")):
        return pro.name
    return prefix + pro.name
