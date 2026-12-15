import re
from collections.abc import Callable
from functools import partial
from urllib.parse import urljoin

CONTEXT_REUSE_ERROR = "Request context has already been entered"

_SIMPLE_BASE_URL = re.compile(
    r"https?://[\w.-]+(?::\d+)?/(?:[\w-]+/)*",
    re.ASCII,
)
_SIMPLE_PATH = re.compile(r"[\w-]+(?:/[\w-]+)*/?", re.ASCII)


def ensure_trailing_slash(url: str) -> str:
    if url.endswith("/"):
        return url
    return url + "/"


class _SimpleUrlResolver:
    def __init__(self, base_url: str) -> None:
        self._base_url = base_url

    def resolve(self, url: str) -> str:
        # Only concatenate paths that require no URL normalization.
        if isinstance(url, str) and _SIMPLE_PATH.fullmatch(url):
            return self._base_url + url
        return urljoin(self._base_url, url)


def make_url_resolver(base_url: str) -> Callable[[str], str]:
    base_url = ensure_trailing_slash(base_url)
    if _SIMPLE_BASE_URL.fullmatch(base_url):
        return _SimpleUrlResolver(base_url).resolve
    return partial(urljoin, base_url)
