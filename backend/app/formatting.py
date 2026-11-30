"""Turn the Markdown people and agents write into each network's own formatting.

Posts are stored as written, e.g. "**Yangi** loyiha". Telegram doesn't read
Markdown, but it does accept a small set of HTML tags, so we convert:

    **bold**  __underline__  *italic* or _italic_  ~~strike~~  ||spoiler||
    `code`  ```code block```  [text](https://link)  # Heading (made bold)

Everything else is escaped, so stray <, > or & in a post are shown as typed.
If the result isn't well-formed (e.g. crossed markers like **a _b** c_), the
post is sent as plain text rather than failing.
"""

import html
import re
from html.parser import HTMLParser

_ALLOWED_TAGS = {"b", "i", "u", "s", "code", "pre", "a", "tg-spoiler"}

# Applied in order, after the text is HTML-escaped and code is set aside.
_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$", re.M), r"<b>\1</b>"),
    (re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", re.S), r"<b>\1</b>"),
    (re.compile(r"__(?=\S)(.+?)(?<=\S)__", re.S), r"<u>\1</u>"),
    (re.compile(r"~~(?=\S)(.+?)(?<=\S)~~", re.S), r"<s>\1</s>"),
    (re.compile(r"\|\|(?=\S)(.+?)(?<=\S)\|\|", re.S), r"<tg-spoiler>\1</tg-spoiler>"),
    # Single * or _ only around whole words, so snake_case and 2*3*4 stay as typed.
    (re.compile(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])"), r"<i>\1</i>"),
    (re.compile(r"(?<![\w_])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![\w_])"), r"<i>\1</i>"),
]
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)")
_CODE_BLOCK = re.compile(r"```[^\n`]*\n?(.*?)```", re.S)
_CODE_SPAN = re.compile(r"`([^`\n]+)`")
_PLACEHOLDER = "\x00{}\x00"


def markdown_to_telegram_html(text: str) -> str:
    """Telegram HTML for `text`; plain escaped text if the markers don't pair up cleanly."""
    kept: list[str] = []

    def keep(fragment: str) -> str:
        kept.append(fragment)
        return _PLACEHOLDER.format(len(kept) - 1)

    out = html.escape(text, quote=False)
    # Code first, so nothing inside it is treated as formatting.
    out = _CODE_BLOCK.sub(lambda m: keep(f"<pre>{m.group(1).rstrip()}</pre>"), out)
    out = _CODE_SPAN.sub(lambda m: keep(f"<code>{m.group(1)}</code>"), out)
    # Links next, so underscores or stars in URLs are left alone.
    out = _LINK.sub(lambda m: keep(f'<a href="{m.group(2).replace(chr(34), "%22")}">') + m.group(1) + "</a>", out)
    for pattern, replacement in _RULES:
        out = pattern.sub(replacement, out)
    out = re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], out)

    if not _well_formed(out):
        return html.escape(text, quote=False)
    return out


def visible_length(telegram_html: str) -> int:
    """How long the text is once Telegram shows it (tags don't count toward limits)."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", telegram_html)))


class _Checker(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.ok = True

    def handle_starttag(self, tag, attrs):
        if tag not in _ALLOWED_TAGS:
            self.ok = False
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop() != tag:
            self.ok = False


def _well_formed(fragment: str) -> bool:
    checker = _Checker()
    checker.feed(fragment)
    checker.close()
    return checker.ok and not checker.stack
