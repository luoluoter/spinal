"""Loopback command interface for Skill-driven clients."""
import json
from functools import wraps
from inspect import signature
from threading import Lock

from capability_adapters import CapabilityError
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response


class OrganBusy(RuntimeError):
    pass


class OrganCoordinator:
    def __init__(self):
        self.lock = Lock()
        self.active = set()

    def exclusive(self, operation, resolve):
        parameters = signature(operation)

        @wraps(operation)
        def execute(*args, **kwargs):
            bound = parameters.bind(*args, **kwargs)
            bound.apply_defaults()
            organ_id = resolve(bound.arguments["organ_id"])
            bound.arguments["organ_id"] = organ_id
            with self.lock:
                if organ_id in self.active:
                    raise OrganBusy(f"{organ_id} 正在执行另一个请求")
                self.active.add(organ_id)
            try:
                return operation(*bound.args, **bound.kwargs)
            finally:
                with self.lock:
                    self.active.remove(organ_id)

        return execute


def command_handler(commands):
    async def invoke(request):
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or "origin" in request.headers
                or request.headers.get("x-spinal-command") != "1"
                or request.headers.get("content-type") != "application/json"):
            return JSONResponse({"error": "本机命令接口拒绝此请求"}, status_code=403)
        expected = request.headers.get("x-spinal-profile")
        if expected is not None:
            status = commands.get("hippocampus_status")
            if status is None or status()["profile_id"] != expected:
                return JSONResponse({"error": "服务使用了其他海马体"}, status_code=409)
        operation = commands.get(request.path_params["operation"])
        if operation is None:
            return JSONResponse({"error": "未知操作"}, status_code=404)
        try:
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 2_700_000:
                    return JSONResponse({"error": "请求过大"}, status_code=413)
            arguments = json.loads(body)
            if not isinstance(arguments, dict):
                raise ValueError("参数必须是 JSON 对象")
            result = await run_in_threadpool(operation, **arguments)
            if isinstance(result, dict):
                failed = result.get("error") or (
                    request.path_params["operation"] == "ee05_display"
                    and result.get("refresh") != "complete")
                return JSONResponse(result, status_code=502 if failed else 200)
            return Response(result, media_type="image/jpeg")
        except CapabilityError as error:
            statuses = {"invalid_input": 400, "busy": 409, "offline": 503,
                        "authorization_required": 503, "timeout": 504}
            return JSONResponse({"code": error.code, "error": error.message},
                                status_code=statuses.get(error.code, 502))
        except OrganBusy as error:
            return JSONResponse({"error": str(error)}, status_code=409)
        except (OSError, ValueError, TypeError, KeyError) as error:
            return JSONResponse({"error": str(error)}, status_code=400)

    return invoke
