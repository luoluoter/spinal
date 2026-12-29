"""Compare per-consumer polling with shared sampling on a simulated IMU.

Run with the Spinal runtime dependencies. Counts host requests, not battery use.
"""
from concurrent.futures import ThreadPoolExecutor
import io
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "spinal-cord/runtime"), str(root / "sdk/py"), str(root)]
from starlette.testclient import TestClient
from mcp_bus import create_app
from server import Registry
from user_profile import initialize


def main():
    requests = []

    def simulated_imu(source, path, **options):
        assert path == "imu" and source["host"] == "imu.invalid"
        requests.append(monotonic())
        return io.BytesIO(b'{"hello":{"board":"xiao147"},"samples":[1,2,3]}')

    with TemporaryDirectory() as folder, patch("mcp_bus.request", simulated_imu):
        settings = Path(folder) / "roles.json"
        initialize(settings)
        registry = Registry(settings)
        registry.organs.register("motion", "lcd147", "", "")
        registry.organs.imus["motion"] = {"host": "imu.invalid", "port": 1}
        app = create_app(registry, 8767, enable_mcp=False)
        with TestClient(app, base_url="http://127.0.0.1:8767") as client:
            def call(tool, **args):
                response = client.post("/v1/commands/" + tool, headers={"X-Spinal-Command": "1"}, json=args)
                response.raise_for_status()
                return response.json()

            sensor = {"organ_id": "motion", "signal": "imu"}
            readers, rounds = 4, 3
            for step in range(rounds):
                if step:
                    sleep(1)
                for _ in range(readers):
                    call("read_signal", **sensor)
            baseline = len(requests)
            requests.clear()
            passive = call("signal_subscribe", **sensor)["subscription_id"]
            sleep(1.1)
            if requests or call("signal_subscription_status")["reader_count"]:
                raise RuntimeError("A passive listener started sampling")
            active = [call("signal_subscribe", **sensor, interval_ms=1000, max_samples=rounds,
                           duration_ms=10000)["subscription_id"] for _ in range(readers)]
            for sequence in range(rounds):
                samples = [call("signal_subscription_status", subscription_id=sid, after_sequence=sequence,
                                wait_ms=3000) for sid in active]
                if (any(sample["sequence"] != sequence + 1 for sample in samples)
                        or len({sample["latest"]["sample_id"] for sample in samples}) != 1):
                    raise RuntimeError("Subscribers did not share a fresh sample")
            end = len(requests)
            sleep(1.1)
            idle = call("signal_subscription_status")
            if idle["reader_count"] or len(requests) != end or end != rounds:
                raise RuntimeError("Unexpected acquisition count or idle reader")
            heard = call("signal_unsubscribe", subscription_id=passive)["sequence"]
            print(f"Simulated IMU, {readers} consumers × {rounds} samples")
            print(f"Separate requests: {baseline}   Shared requests: {end}   Passive deliveries: {heard}")
            print(f"Minimum interval: {min(b-a for a,b in zip(requests, requests[1:])):.3f} s")
            print("After last active subscription: 0 readers, 0 further requests in 1.1 s")

            # A client that only needs an occasional update should not keep the
            # camera or IMU running during processing or while the UI is hidden.
            requests.clear()
            pulls = [call("signal_subscribe", **sensor, interval_ms=1000, on_demand=True,
                          max_age_ms=500, deadline_ms=1500)["subscription_id"] for _ in range(readers)]

            def pull(sid):
                return call("signal_request_next", subscription_id=sid, after_sequence=0, wait_ms=3000)

            with ThreadPoolExecutor(readers) as pool:
                results = list(pool.map(pull, pulls))
            if (len(requests) != 1 or any(row["freshness"] != "fresh" for row in results)
                    or len({row["latest"]["sample_id"] for row in results}) != 1):
                raise RuntimeError("Concurrent demand did not share a single fresh sample")
            initial_misses = {row["subscription_id"]: row["deadline_misses"] for row in results}
            sleep(2.1)
            idle = call("signal_subscription_status")
            if (len(requests) != 1 or idle["reader_count"] or len(idle["subscriptions"]) != readers
                    or any(row["latest"] or row["freshness"] != "stale"
                           or row["deadline_misses"] != initial_misses.get(row["subscription_id"])
                           for row in idle["subscriptions"])):
                raise RuntimeError("Idle demand acquired data, lost a deadline, or served stale content")
            print(f"On demand: {readers} consumers shared 1 request. Still subscribed after 2.1 s:")
            print("0 readers, 0 extra requests, 0 false deadline misses. Stale samples withheld.")
            for sid in pulls:
                call("signal_unsubscribe", subscription_id=sid)

            observer = call("signal_subscribe", **sensor, deadline_ms=100)["subscription_id"]
            gap = call("signal_subscription_status", subscription_id=observer, after_sequence=0, wait_ms=1200)
            if not gap["overdue"] or gap["deadline_misses"] < 1 or len(requests) != 1:
                raise RuntimeError("Missing passive signal was not detected without acquisition")
            print("Passive listener: delivery deadline missed, no device read.")
            call("signal_unsubscribe", subscription_id=observer)


if __name__ == "__main__":
    main()
