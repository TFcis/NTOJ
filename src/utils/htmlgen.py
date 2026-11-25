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
