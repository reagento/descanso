import pytest

from descanso.http.utils import make_url_resolver


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("items/42", "https://example.test/api/v1/items/42"),
        ("items/", "https://example.test/api/v1/items/"),
        ("", "https://example.test/api/v1/"),
        ("/items", "https://example.test/items"),
        ("../items", "https://example.test/api/items"),
        ("items//42", "https://example.test/api/v1/items/42"),
        ("?page=2#top", "https://example.test/api/v1/?page=2#top"),
        ("//other.test/items", "https://other.test/items"),
        ("http://other.test/path", "http://other.test/path"),
    ],
)
def test_resolve_url(path: str, expected: str) -> None:
    resolve = make_url_resolver("https://example.test/api/v1")
    assert resolve(path) == expected


def test_normalize_base_path() -> None:
    resolve = make_url_resolver("https://example.test/api/../v2/")
    assert resolve("items") == "https://example.test/v2/items"
