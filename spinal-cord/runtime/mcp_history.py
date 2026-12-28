"""Registration of history tools for the Spinal MCP server."""
from typing import Literal
import time


def register_history(expose, history, sample_content):
    @expose()
    def history_list(organ_id: str, signal: Literal["jpeg", "imu"], since: float = 0,
                     until: float | None = None, limit: int = 20, offset: int = 0) -> dict:
        """List retained samples with UTC epoch-second bounds, newest first."""
        until = time.time() if until is None else until
        if signal not in ("jpeg", "imu") or not 1 <= limit <= 100 or offset < 0 or not 0 <= since <= until:
            raise ValueError("历史查询参数无效")
        return {"samples": history.history(organ_id, signal, since, until, limit, offset)}

    @expose()
    def history_get(sample_id: str, max_age_ms: int = 0) -> dict:
        """Read a retained sample without contacting its organ. 0 accepts any retained age.
        Pass 1–300000 ms to reject samples older than that since receipt by Spinal."""
        if type(max_age_ms) is not int or not 0 <= max_age_ms <= 300000:
            raise ValueError("max_age_ms 必须是 0–300000 毫秒的整数")
        sample = history.get(sample_id)
        if sample is None:
            raise ValueError("样本不存在或已淘汰")
        return {**sample.metadata(max_age_ms=max_age_ms), "source": "history", "content": sample_content(sample)}

    @expose()
    def history_usage() -> dict:
        """Read retention mode and storage usage."""
        return history.usage()
