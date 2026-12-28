"""Authenticated HTTPS transport shared by organ gateway clients."""
from http.client import HTTPException
from ipaddress import IPv4Address
import os
import re
import ssl
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener


from body.release_source import NoRedirect


def cloud_endpoint(base_url):
    if (not isinstance(base_url, str) or not base_url.isascii()
            or not base_url.isprintable() or any(char in base_url for char in (" ", chr(92)))):
        raise ValueError("云端适配器地址无效")
    parsed = urlsplit(base_url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.query or parsed.fragment or parsed.port == 0):
        raise ValueError("云端适配器需要不含凭据的 HTTPS 地址")
    return parsed.hostname, parsed.port or 443


def cloud_credentials(source):
    """Validate the configured credential source independently of secret availability."""
    if "token_env" in source:
        name = source["token_env"]
        return ("token" not in source and isinstance(name, str)
                and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) is not None)
    return valid_cloud_token(source.get("token"))


def valid_cloud_token(token):
    return isinstance(token, str) and bool(token.strip()) and token.isascii() and token.isprintable()


def request(source, path, *, data=None, timeout=None, content_type=None):
    cloud = "base_url" in source
    if "token_env" in source:
        if not cloud_credentials(source):
            raise OSError("网关凭据配置无效")
        token = os.environ.get(source["token_env"])
        if not valid_cloud_token(token):
            raise OSError("网关凭据未配置或无效")
    elif cloud:
        token = source.get("token")
        if not valid_cloud_token(token):
            raise OSError("云端适配器凭据未配置或无效")
    else:
        token = source["token"]

    if cloud:
        base_url = source["base_url"]
        cloud_endpoint(base_url)
        url = base_url.rstrip("/") + "/" + path
        context = ssl.create_default_context(cafile=source.get("cert"))
    else:
        forward = source.get("forwarded_port")
        host = IPv4Address("127.0.0.1" if forward else source["host"])
        port = int(forward or source["port"])
        url = f"https://{host}:{port}/{path}"
        context = ssl.create_default_context(cafile=source["cert"])
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context), NoRedirect())
    headers = {"Authorization": f"Bearer {token}"}
    if content_type:
        headers["Content-Type"] = content_type
    req = Request(url, headers=headers, data=data)
    try:
        return opener.open(req, timeout=timeout or (10 if path == "snapshot" else 3))
    except HTTPException as error:
        raise OSError("适配器返回不完整的 HTTP 响应") from error
