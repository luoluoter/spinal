"""Read GLM Coding Plan quotas and hourly usage from the monitoring API."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import math
import os
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


BASE = "https://open.bigmodel.cn/api/monitor/usage/"
KEYCHAIN_SERVICE = "org.body.glm-usage.bigmodel"
CHINA_TIME = timezone(timedelta(hours=8))


class UsageError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def api_key():
    key = os.environ.get("GLM_USAGE_API_KEY", "").strip()
    if not key and sys.platform == "darwin":
        try:
            item = subprocess.run(["/usr/bin/security", "find-generic-password", "-a", "coding-plan",
                                   "-s", KEYCHAIN_SERVICE, "-w"],
                                  capture_output=True, text=True, timeout=5, check=True)
            key = item.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    if not key or "\r" in key or "\n" in key:
        raise UsageError("请在本机设置智谱 Coding Plan API Key。")
    return key


def query(path, key):
    request = Request(BASE + path, headers={"Authorization": key, "Accept-Language": "zh-CN",
                                           "Accept": "application/json"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            data = json.loads(response.read(1_048_576))
    except HTTPError as error:
        if error.code in (401, 403):
            raise UsageError("智谱拒绝了这把 Key，请检查 Coding Plan 权限。") from None
        raise UsageError(f"智谱接口暂不可用（HTTP {error.code}）。") from None
    except (OSError, URLError, ValueError):
        raise UsageError("智谱接口连接或响应异常。") from None
    if not isinstance(data, dict) or data.get("code") != 200 or not isinstance(data.get("data"), dict):
        raise UsageError("智谱接口未返回 Coding Plan 用量。")
    return data["data"]


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None


def quota(data):
    if not isinstance(data.get("limits"), list):
        raise UsageError("智谱未返回额度明细。")
    windows = []
    for row in data["limits"]:
        if not isinstance(row, dict):
            continue
        kind = row.get("type")
        unit, count = row.get("unit"), number(row.get("number"))
        if kind in ("CREDIT_LIMIT", "TOKENS_LIMIT") and (unit, count) == (3, 5):
            label = "5 小时额度"
        elif kind in ("CREDIT_LIMIT", "TOKENS_LIMIT") and unit == 6:
            label = "周额度"
        elif kind == "TIME_LIMIT" and (unit, count) == (5, 1):
            label = "月度工具额度"
        else:
            continue
        percent = number(row.get("percentage"))
        used, total = number(row.get("currentValue")), number(row.get("usage"))
        if percent is None and used is not None and total:
            percent = used * 100 / total
        windows.append({"label": label, "unit": {"CREDIT_LIMIT": "积分", "TOKENS_LIMIT": "Token",
                                                 "TIME_LIMIT": "次"}[kind],
                        "used": used, "total": total, "remaining": number(row.get("remaining")),
                        "used_percent": percent, "reset_at": number(row.get("nextResetTime")) or None})
    return windows


def model_usage(data, start):
    totals = data.get("totalUsage")
    if not isinstance(totals, dict):
        raise UsageError("智谱未返回模型用量明细。")
    hours = [(start + timedelta(hours=offset)).strftime("%Y-%m-%d %H:00") for offset in range(24)]
    timestamps = data.get("x_time")
    series = {}
    for name, field in (("calls", "modelCallCount"), ("tokens", "tokensUsage")):
        values = data.get(field)
        samples = dict(zip(timestamps, values)) if (
            isinstance(timestamps, list) and isinstance(values, list)
            and all(isinstance(at, str) for at in timestamps)
        ) else {}
        series[f"{name}_by_hour"] = [number(samples.get(hour)) for hour in hours]
    return {"calls": number(totals.get("totalModelCallCount")),
            "tokens": number(totals.get("totalTokensUsage")),
            "hours": hours, **series}


def snapshot():
    key = api_key()
    now = datetime.now(CHINA_TIME)
    end = now.replace(minute=59, second=59, microsecond=0)
    start = (now - timedelta(hours=23)).replace(minute=0, second=0, microsecond=0)
    params = urlencode({"startTime": start.strftime("%Y-%m-%d %H:%M:%S"),
                        "endTime": end.strftime("%Y-%m-%d %H:%M:%S")})
    result = {"updated_at": now.isoformat(), "errors": {}}
    lookups = (("windows", "quota/limit", quota),
               ("model", "model-usage?" + params, lambda data: model_usage(data, start)))
    with ThreadPoolExecutor(max_workers=len(lookups)) as pool:
        jobs = [(name, parse, pool.submit(query, path, key)) for name, path, parse in lookups]
        for name, parse, job in jobs:
            try:
                result[name] = parse(job.result())
            except UsageError as error:
                result[name] = None
                result["errors"][name] = str(error)
    if len(result["errors"]) == len(lookups):
        raise UsageError(result["errors"]["windows"])
    return result
