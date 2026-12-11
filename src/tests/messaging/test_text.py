"""What a message body may contain, and what is noted about its links.

A body is plain text. Links stay in it as text: the reader is warned and sees
each link's real host, never a clickable anchor. Characters that change how
text is displayed without being visible (bidi overrides and isolates,
direction marks, control characters) can make a link read as another one, so
they are removed before anything is stored.
"""

import pytest

from messaging.text import Link, clean_body, links_in

pytestmark = pytest.mark.no_db


@pytest.mark.parametrize(
    "char",
    ["‪", "‫", "‬", "‭", "‮", "⁦", "⁧", "⁨", "⁩", "‎", "‏"],
)
def test_direction_controls_are_removed(char):
    assert clean_body(f"https://exa{char}mple.org") == "https://example.org"


def test_control_characters_are_removed_but_line_breaks_and_tabs_kept():
    assert clean_body("a\x00b\x07c\x9bd\n\te") == "abcd\n\te"


def test_windows_line_breaks_become_plain_ones():
    assert clean_body("one\r\ntwo\rthree") == "one\ntwo\nthree"


def test_the_text_is_trimmed_and_composed():
    # "é" written as e + combining acute is stored as the single character.
    assert clean_body("  café  ") == "café"


def test_http_and_https_links_are_found_with_their_host():
    assert links_in("voir https://Example.org/a?b=1 et http://test.fr.") == [
        Link(url="https://Example.org/a?b=1", host="example.org", host_ascii="example.org"),
        Link(url="http://test.fr", host="test.fr", host_ascii="test.fr"),
    ]


@pytest.mark.parametrize("trailing", [".", ",", ";", ":", "!", "?", ")", "]", "'", '"'])
def test_punctuation_after_a_link_is_not_part_of_it(trailing):
    assert links_in(f"(https://example.org/page{trailing} suite")[0].url == "https://example.org/page"


def test_an_international_host_is_shown_in_its_ascii_form():
    # Cyrillic "а" in place of the Latin "a": the ASCII form gives the look-alike away.
    (link,) = links_in("https://аpple.com/login")

    assert link.host == "аpple.com"
    assert link.host_ascii == "xn--pple-43d.com"


@pytest.mark.parametrize("text", ["javascript:alert(1)", "ftp://example.org", "www.example.org", "mailto:a@b.fr"])
def test_only_http_and_https_count_as_links(text):
    assert links_in(text) == []


def test_credentials_and_port_are_not_part_of_the_host():
    (link,) = links_in("https://user:pw@example.org:8443/x")

    assert link.host == "example.org"
