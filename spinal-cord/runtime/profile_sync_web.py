"""Local browser controls for an explicit, short-lived phone exchange."""
from contextlib import asynccontextmanager
import json
from pathlib import Path
import re
from threading import Lock

from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse


def mount_profile_sync(app, settings):
    # Keep the service-only and offline map paths independent of TLS/QR imports.
    instance = None
    guard = Lock()
    owner = None

    def operate(action, data, tab):
        nonlocal instance, owner
        from profile_sync import ProfileSync
        with guard:
            if instance is None:
                instance = ProfileSync(settings)
            current = instance.status()
            if current["status"] == "idle":
                owner = None
            if owner and owner != tab:
                raise ValueError("请在原配对窗口操作，或等上次会话结束")
            if action == "options":
                offset = data.get("offset", 0)
                if type(offset) is not int or not 0 <= offset <= 1_000_000:
                    raise ValueError("请选择有效的记忆页")
                return instance.options(offset=offset)
            if action == "start" and not owner:
                items, allow = data.get("selected"), data.get("allow_new")
                if (not isinstance(items, dict) or len(items) > 50 or type(allow) is not bool
                        or (not items and not allow) or not isinstance(data.get("address"), str)
                        or any(not re.fullmatch("[a-f0-9]{32}", key) or type(rev) is not int or rev < 1
                               for key, rev in items.items())):
                    raise ValueError("请选择最多 50 条记忆，或开启接收新记忆")
                result = instance.start(data["address"], list(items), allow, expected=items)
                owner = tab
                return result
            if action == "status":
                return current
            if action == "stop":
                result = instance.stop()
                owner = None
                return result
            if (action == "resolve" and owner and type(data.get("accept")) is bool
                    and isinstance(data.get("id"), str)):
                return instance.resolve(data["id"], data["accept"])
            raise ValueError("请刷新配对状态后重试")

    async def control(request):
        def reply(data, code=200):
            return JSONResponse(data, status_code=code, headers={"Cache-Control": "no-store"})

        headers = request.headers
        tab = headers.get("x-spinal-pairing", "")
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}"
                or headers.get("sec-fetch-site", "same-origin") != "same-origin"
                or headers.get("content-type", "").split(";")[0] != "application/json"
                or not re.fullmatch("[0-9a-f]{32}", tab)):
            return reply({"error": "只能从本机神经地图操作"}, 403)
        try:
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > 8192:
                    return reply({"error": "请求过大"}, 413)
                raw.extend(chunk)
            body = json.loads(raw)
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict):
            return reply({"error": "请求格式无效"}, 400)
        try:
            return reply(await run_in_threadpool(operate, request.path_params["action"], body, tab))
        except ValueError as exc:
            return reply({"error": str(exc)}, 409)
        except (OSError, ImportError, RuntimeError):
            return reply({"error": "无法开启同步，请检查局域网和脊髓服务依赖"}, 503)

    async def module(request):
        return FileResponse(Path(__file__).with_name("memory_sync.mjs"), media_type="text/javascript",
                            headers={"Cache-Control": "no-store"})

    lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def with_sync(application):
        async with lifespan(application) as state:
            try:
                yield state
            finally:
                if instance:
                    await run_in_threadpool(instance.stop)

    app.router.lifespan_context = with_sync
    app.add_route("/v1/hippocampus/sync/{action}", control, methods=["POST"])
    app.add_route("/nervous-system/memory_sync.mjs", module, methods=["GET"])
