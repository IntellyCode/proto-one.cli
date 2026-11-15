import pytest

from jarvis.panel.local_url import allowed


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/show/K-1/page.html",
        "file:///tmp/show/K-1/a%20b.html",
        "file://localhost/tmp/show/K-1/page.html",
        "about:blank",
        "data:text/html,x",
        "blob:https://example.com/8f4c",
    ],
)
def test_a_page_url_and_an_inline_url_pass(url):
    assert allowed(url, "/tmp/show/K-1")


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/show/K-1/../K-2/page.html",
        "file:///tmp/show/K-10/x.html",
        "https://example.com",
        "http://x",
        "ftp://x",
        "javascript:alert(1)",
        "http://[::1",
        "file://host/tmp/show/K-1/page.html",
    ],
)
def test_a_url_beside_the_folder_or_from_the_network_is_refused(url):
    assert not allowed(url, "/tmp/show/K-1")


def test_a_file_url_with_a_relative_path_is_denied():
    assert allowed("file://", "/x") is False
    assert allowed("file:x/a", "/x") is False
