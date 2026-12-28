"""Bounded HTTPS file reads for explicitly configured release sources."""
from http.client import HTTPException
import re
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HTTPSReleaseSource:
    def __init__(self, base_url):
        if not isinstance(base_url, str) or not base_url.isascii() or not base_url.isprintable():
            raise ValueError("发布地址无效")
        url = urlsplit(base_url)
        if (url.scheme != "https" or not url.hostname or url.username is not None
                or url.query or url.fragment or chr(92) in base_url or " " in base_url):
            raise ValueError("发布源须是无凭据的 HTTPS 目录地址")
        self.base_url = base_url.rstrip("/") + "/"
        self.opener = build_opener(NoRedirect())

    def read(self, name, limit):
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
            raise ValueError("远程发布文件名无效")
        try:
            with self.opener.open(self.base_url + name, timeout=15) as response:
                if response.status != 200:
                    raise ValueError("发布源未返回完整文件")
                data = response.read(limit + 1)
        except HTTPException as error:
            raise OSError("未能读取完整的发布响应") from error
        if len(data) > limit:
            raise ValueError("发布文件超出大小限制")
        return data
