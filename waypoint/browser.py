"""Fetch bounded HTML and observe it in an isolated Chromium page."""

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urldefrag, urljoin, urlsplit

import httpx
from playwright.async_api import Page

MAX_BYTES = 2_000_000
MAX_LINKS = 100
MAX_TEXT = 12_000


class NavigationError(Exception):
    pass


@dataclass(frozen=True)
class Link:
    label: str
    url: str


@dataclass(frozen=True)
class Snapshot:
    url: str
    title: str
    text: str
    links: list[Link]


def checked_url(value: str) -> httpx.URL:
    try:
        if any(char.isspace() or ord(char) < 32 for char in value) or "\\" in value:
            raise ValueError
        parsed = urlsplit(value)
        url = httpx.URL(urldefrag(value).url)
        if (
            url.scheme != "https"
            or not url.host
            or "@" in parsed.netloc
            or url.port not in (None, 443)
            or len(value) > 2048
        ):
            raise ValueError
    except (httpx.InvalidURL, ValueError):
        raise NavigationError("Use a valid HTTPS URL on the selected site.") from None
    return url


async def check_public(host: str) -> None:
    try:
        records = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM),
            timeout=4,
        )
    except (OSError, TimeoutError):
        raise NavigationError("The site hostname could not be resolved.") from None
    if not records or any(
        not ipaddress.ip_address(record[4][0]).is_global for record in records
    ):
        raise NavigationError("The site resolves to a non-public address.")


class Browser:
    def __init__(self, page: Page, client: httpx.AsyncClient, host: str, demo: bool):
        self.page = page
        self.client = client
        self.host = host
        self.demo = demo

    def allowed_url(self, value: str) -> httpx.URL:
        url = checked_url(value)
        if url.host != self.host:
            raise NavigationError("The link leaves the selected hostname.")
        return url

    async def read(self, value: str) -> Snapshot:
        try:
            async with asyncio.timeout(15):
                url, html = await self._fetch(value)
                await self.page.set_content(html, wait_until="domcontentloaded", timeout=6000)
                observed = await self.page.evaluate(
                    """([maxText, maxLinks]) => ({
                       title: document.title.slice(0, 200),
                       text: (document.body?.innerText || '').trim().slice(0, maxText),
                       links: Array.from(document.querySelectorAll('a[href]'))
                         .filter(a => a.getClientRects().length && a.innerText.trim())
                         .slice(0, maxLinks)
                         .map(a => [a.innerText.trim().slice(0, 180), a.getAttribute('href')])
                    })""",
                    [MAX_TEXT, MAX_LINKS],
                )
        except (httpx.RequestError, TimeoutError):
            raise NavigationError("The page request failed or timed out.") from None

        links = {}
        for label, href in observed["links"]:
            try:
                target = str(self.allowed_url(urljoin(url, href)))
            except (NavigationError, ValueError):
                continue
            if target != url:
                links.setdefault(target, Link(label, target))
        return Snapshot(url, observed["title"], observed["text"], list(links.values()))

    async def _fetch(self, value: str) -> tuple[str, str]:
        for _ in range(5):
            url = self.allowed_url(value)
            if not self.demo:
                await check_public(url.host)
            # Treat each request as an unauthenticated read, including redirects.
            self.client.cookies.clear()
            async with self.client.stream("GET", url) as response:
                if response.has_redirect_location:
                    value = urljoin(str(url), response.headers["location"])
                    continue
                if response.status_code != 200:
                    raise NavigationError(f"The site returned HTTP {response.status_code}.")
                content_type = response.headers.get("content-type", "").split(";")[0].strip()
                if content_type.lower() not in {"text/html", "application/xhtml+xml"}:
                    raise NavigationError("The URL did not return an HTML page.")
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=32_768):
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        raise NavigationError("The HTML response exceeded 2 MB.")
                try:
                    html = body.decode(response.encoding or "utf-8", errors="replace")
                except LookupError:
                    html = body.decode("utf-8", errors="replace")
                return str(url), html
        raise NavigationError("The page exceeded the redirect limit.")
