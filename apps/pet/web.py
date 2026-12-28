"""Browser surface and task inbox for the Water Otter Post Office."""
import os
from pathlib import Path
from threading import Lock
import time
from uuid import uuid4

from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from control_api import OrganBusy

from . import voice
from .actions import Handoff, intent
from .agent import AgentInbox


def mount_pet(app, commands, registry):
    task_lock = Lock()
    handoff = Handoff()
    agent_thread = os.environ.get("BODY_PET_AGENT_THREAD", "")
    agent = AgentInbox(agent_thread) if agent_thread else None
    voice_tasks = {}
    task = None
    acknowledgement = None
    board_receipts = {}
    owner = None
    owner_until = 0.0

    def pet_task(state: str, summary: str):
        nonlocal task, acknowledgement
        if state not in ("running", "completed", "blocked"):
            raise ValueError("任务状态须为 running、completed 或 blocked")
        if not isinstance(summary, str) or not 1 <= len(summary.strip()) <= 200:
            raise ValueError("任务摘要应为 1–200 字")
        with task_lock:
            task = {"id": uuid4().hex, "state": state, "summary": summary.strip()}
            acknowledgement = None
            board_receipts.clear()
            return task

    def targets():
        with registry.lock:
            lcds, boards = [], []
            for organ_id, record in sorted(registry.organs.records.items()):
                kind, identity = record["kind"], record.get("usb_identity")
                if kind == "lcd147" and registry.lcd_path(organ_id, record):
                    lcds.append(organ_id)
                if kind == "ee05" and ((identity and registry.local_display_path(identity, kind))
                                       or (organ_id in registry.organs.displays
                                           and registry.organs.health.get(organ_id))):
                    boards.append(organ_id)
            return {"lcds": lcds, "boards": boards}

    def is_local(request):
        return request.url.hostname in ("localhost", "127.0.0.1")

    def claim(request, renew=False):
        nonlocal owner, owner_until
        session = request.headers.get("x-body-pet-session", "")
        if not 1 <= len(session) <= 64:
            return False
        now = time.monotonic()
        with task_lock:
            if renew and (owner == session or now >= owner_until):
                owner = session
                owner_until = now + 6
            return owner == session and now < owner_until

    async def status(request):
        if not is_local(request):
            return JSONResponse({}, status_code=403)
        devices = await run_in_threadpool(targets)
        active = claim(request, renew=True)
        with task_lock:
            return JSONResponse({**devices, "task": task, "active": active,
                                 "acknowledgement": acknowledgement}, headers={"Cache-Control": "no-store"})

    def valid_write(request):
        expected_origin = f"{request.url.scheme}://{request.url.netloc}"
        return (is_local(request) and request.headers.get("origin") == expected_origin
                and request.headers.get("x-body-pet") == "1")

    def pet_status():
        devices = targets()
        with task_lock:
            return {**devices, "task": task, "acknowledgement": acknowledgement}

    async def acknowledge(request):
        nonlocal acknowledgement
        if not valid_write(request):
            return JSONResponse({}, status_code=403)
        if not claim(request):
            return JSONResponse({"error": "另一窗口正在使用显示器"}, status_code=409)
        task_id = request.path_params["task_id"]
        with task_lock:
            if not task or task["id"] != task_id or task["state"] != "blocked":
                return JSONResponse({"error": "这条求助已更新"}, status_code=409)
            acknowledgement = {"task_id": task_id, "received_at": int(time.time())}
        return JSONResponse(await run_in_threadpool(pet_status))

    async def display(request):
        if not valid_write(request):
            return JSONResponse({}, status_code=403)
        if not claim(request):
            return JSONResponse({"error": "另一窗口正在使用显示器"}, status_code=409)
        kind = request.path_params["kind"]
        name = {"lcd": "lcd147_display", "board": "ee05_display"}.get(kind)
        if not name:
            return JSONResponse({}, status_code=404)
        try:
            data = bytearray()
            async for chunk in request.stream():
                if len(data) + len(chunk) > 320_000:
                    return JSONResponse({"error": "图片过大"}, status_code=413)
                data.extend(chunk)
            organ_id = request.path_params["organ_id"]
            devices = await run_in_threadpool(targets)
            if organ_id not in devices["lcds" if kind == "lcd" else "boards"]:
                return JSONResponse({"error": "显示器尚未就绪"}, status_code=409)
            task_id = request.headers.get("x-body-pet-task") if kind == "board" else None
            receipt = (task_id, organ_id)
            if task_id:
                with task_lock:
                    if not task or task["id"] != task_id or task["state"] == "running":
                        return JSONResponse({"error": "看板对应的任务已更新"}, status_code=409)
                    if receipt in board_receipts:
                        return JSONResponse(board_receipts[receipt])
            result = await run_in_threadpool(commands[name], organ_id=organ_id,
                                             image_base64=data.decode("ascii"))
            ok = result.get("display") == "acknowledged" if kind == "lcd" else result.get("refresh") == "complete"
            if ok and task_id:
                with task_lock:
                    if task and task["id"] == task_id:
                        board_receipts[receipt] = result
            if ok and kind == "lcd" and voice.enabled():
                player = registry.lcd_input(organ_id)
                result = {**result, "touches": player.take_touches(),
                          "buttons": player.take_buttons()}
            return JSONResponse(result, status_code=200 if ok else 502)
        except OrganBusy as error:
            return JSONResponse({"error": str(error)}, status_code=409)
        except (OSError, ValueError) as error:
            return JSONResponse({"error": str(error)}, status_code=400)

    def pet_task_messages(task_id: str) -> dict:
        """Read voice messages addressed to a specific pet task."""
        return handoff.list_messages(task_id)

    def respond(pcm, captured_task):
        text = voice.transcribe(pcm)
        if agent:
            return agent.submit(text)
        kind, argument = intent(text)
        if kind == "desktop":
            return {"reply": handoff.desktop(argument)}
        if kind in ("progress", "message"):
            with task_lock:
                if task is None:
                    return {"reply": "还没任务"}
                if task["id"] != captured_task:
                    return {"reply": "任务已更新"}
                if kind == "progress":
                    return {"reply": task["summary"][:10], "detail": task["summary"]}
                handoff.message(captured_task, argument)
                return {"reply": "已留言"}
        return {"reply": voice.chat(argument)}

    async def talk(request):
        if not valid_write(request) or not claim(request) or not voice.enabled():
            return JSONResponse({"error": "语音交互不可用"}, status_code=403)
        try:
            organ = request.path_params["organ_id"]
            action = request.path_params["action"]
            if agent and action.startswith("agent-"):
                return JSONResponse(agent.status(action.removeprefix("agent-")))
            player = registry.lcd_input(organ)
            if request.path_params["action"] == "start":
                player.start()
                with task_lock:
                    voice_tasks[organ] = task["id"] if task else None
                print("pet voice: listening", flush=True)
                return JSONResponse({})
            if request.path_params["action"] == "status":
                return JSONResponse({"listening": player.listening()})
            if request.path_params["action"] != "finish":
                return JSONResponse({}, status_code=404)
            pcm = player.result()
            if pcm is None:
                return JSONResponse({"listening": True})
            print(f"pet voice: thinking, audio_ms={len(pcm) // 32}", flush=True)
            with task_lock:
                captured_task = voice_tasks.pop(organ, None)
            result = await run_in_threadpool(respond, pcm, captured_task)
            print(f"pet voice: replied, chars={len(result['reply'])}", flush=True)
            return JSONResponse(result)
        except (OSError, ValueError, KeyError) as error:
            print(f"pet voice: failed, {type(error).__name__}", flush=True)
            return JSONResponse({"error": "没听清或暂时无法回复"}, status_code=409)

    app.add_route("/apps/pet/api/voice/{organ_id}/{action}", talk, methods=["POST"])
    if agent:
        commands["pet_agent_pending"] = agent.pending
        commands["pet_agent_update"] = agent.update
    commands["pet_task"] = pet_task
    commands["pet_status"] = pet_status
    commands["pet_task_messages"] = pet_task_messages
    commands["pet_desktop_next"] = handoff.next_desktop
    commands["pet_desktop_complete"] = handoff.complete_desktop
    app.add_route("/apps/pet/api/ack/{task_id}", acknowledge, methods=["POST"])
    app.add_route("/apps/pet/api/status", status)
    app.add_route("/apps/pet/api/display/{kind}/{organ_id}", display, methods=["POST"])
    app.mount("/apps/pet", StaticFiles(directory=Path(__file__).parent, html=True), name="pet")
