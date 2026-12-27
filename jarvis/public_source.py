"""Read limited metadata from an explicitly requested public HTTPS page."""

from html.parser import HTMLParser
from ipaddress import ip_address
import socket
from time import monotonic
from urllib.parse import urlsplit, urlunsplit

import httpx


class PageMetadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.properties = {}
        self.title = ""
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        if tag != "meta":
            return
        attributes = dict(attrs)
        name = attributes.get("property") or attributes.get("name")
        content = attributes.get("content")
        if name and content:
            self.properties.setdefault(name.lower(), content)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title and len(self.title) < 400:
            self.title += data[:400]


def bounded_body(response, limit):
    response.raise_for_status()
    body = bytearray()
    deadline = monotonic() + 4
    for chunk in response.iter_bytes(chunk_size=8192):
        if monotonic() > deadline:
            raise TimeoutError("Public response exceeded its time limit")
        body.extend(chunk)
        if len(body) > limit:
            raise ValueError("Public response exceeds size limit")
    return body.decode("utf-8-sig")


def read_public_source(address):
    parsed = urlsplit(address)
    host = parsed.hostname
    if (parsed.scheme != "https" or not host or "." not in host
            or parsed.port not in (None, 443) or parsed.username or parsed.password or parsed.query):
        raise ValueError("An explicit public HTTPS article without query parameters is required")
    addresses = {item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    if not addresses or any(not ip_address(address).is_global for address in addresses):
        raise ValueError("Source is not on the public internet")
    # Pin the checked address while retaining the source's TLS hostname and Host header.
    # Never follow redirects to a different endpoint.
    ip = min(addresses, key=lambda value: (":" in value, value))
    network_host = f"[{ip}]" if ":" in ip else ip
    endpoint = urlunsplit(("https", network_host, parsed.path or "/", "", ""))
    with httpx.Client(timeout=4, trust_env=False, follow_redirects=False) as client:
        request = client.build_request(
            "GET", endpoint, headers={"Host": host}, extensions={"sni_hostname": host},
        )
        response = client.send(request, stream=True)
        try:
            if "html" not in response.headers.get("content-type", "").lower():
                raise ValueError("Expected an HTML source")
            text = bounded_body(response, 900_000)
        finally:
            response.close()
    page = PageMetadata()
    page.feed(text)
    meta = page.properties
    return {
        "title": meta.get("og:title") or page.title,
        "href": urlunsplit(("https", host, parsed.path or "/", "", "")),
        "body": meta.get("og:description") or meta.get("description"),
        "publisher": host,
        "published": meta.get("article:published_time") or meta.get("datepublished"),
        "type": "direkt_källa",
    }
