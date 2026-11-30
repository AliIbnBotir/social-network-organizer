import pytest

from app.formatting import markdown_to_telegram_html as tg
from app.formatting import visible_length


@pytest.mark.parametrize(
    "text,expected",
    [
        ("🚀 **Yangi loyiha yo'lda!**", "🚀 <b>Yangi loyiha yo'lda!</b>"),
        ("*italic* and _also italic_", "<i>italic</i> and <i>also italic</i>"),
        ("__under__ ~~gone~~ ||secret||", "<u>under</u> <s>gone</s> <tg-spoiler>secret</tg-spoiler>"),
        ("# Sarlavha\nmatn", "<b>Sarlavha</b>\nmatn"),
        ("[sayt](https://example.com/a_b_c)", '<a href="https://example.com/a_b_c">sayt</a>'),
        ("`**not bold**`", "<code>**not bold**</code>"),
        ("```\nx = 1 < 2\n```", "<pre>x = 1 &lt; 2</pre>"),
        ("**bold _and italic_**", "<b>bold <i>and italic</i></b>"),
    ],
)
def test_markdown_becomes_telegram_formatting(text, expected):
    assert tg(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "snake_case_name and file_v2_final",
        "2*3*4 = 24",
        "- list item\n* another item",
        "a < b && c > d",
        "price: 5 * 3",
        "just text",
    ],
)
def test_ordinary_text_is_left_alone(text):
    assert tg(text) == text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def test_crossed_markers_fall_back_to_plain_text():
    assert tg("**a _b** c_") == "**a _b** c_"


def test_no_html_injection():
    assert tg('<script>x</script> [a](javascript:alert(1))') == "&lt;script&gt;x&lt;/script&gt; [a](javascript:alert(1))"
    assert '"' not in tg('[a](https://x.com/"onmouseover=1)').split('href="')[1].split('">')[0]


def test_limits_count_what_readers_see():
    assert visible_length(tg("**" + "a" * 10 + "**")) == 10
    assert visible_length(tg("a < b")) == 5
