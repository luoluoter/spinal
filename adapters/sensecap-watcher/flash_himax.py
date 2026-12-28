"""Install a Watcher-targeted WiseEye2 TFLite into Seeed's custom model slot."""
import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
import ssl
import struct
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from serial import Serial

CUSTOM_ID = 4
CUSTOM_OFFSET = 0xA00000
MAX_MODEL_BYTES = 2 * 1024 * 1024
BURN_PROMPT = b"Send data using the xmodem protocol from your terminal"
DONE_PROMPT = b"Do you want to end file transmission and reboot system"


class Gateway:
    def __init__(self, config):
        self.url = f"https://{config['host']}:{config['port']}/v1/invoke"
        self.headers = {"Authorization": "Bearer " + config["token"], "Content-Type": "application/json"}
        self.tls = ssl.create_default_context(cafile=config["cert"])

    def call(self, capability, **arguments):
        payload = json.dumps({"capability": capability, "arguments": arguments,
                              "request_id": uuid4().hex}).encode()
        req = Request(self.url, payload, self.headers)
        for attempt in range(4):
            try:
                with urlopen(req, context=self.tls, timeout=43) as response:
                    return json.load(response)["output"]
            except HTTPError as error:
                if error.code != 409 or attempt == 3:
                    raise
                time.sleep(1)


def model_bytes(path, digest):
    with path.open("rb") as handle:
        model = handle.read(MAX_MODEL_BYTES + 1)
    if path.suffix.lower() != ".tflite" or not 128 <= len(model) <= MAX_MODEL_BYTES or model[4:8] != b"TFL3" or b"ethos-u" not in model:
        raise ValueError("expected a Watcher-targeted .tflite model up to 2 MiB")
    if hashlib.sha256(model).hexdigest() != digest.lower():
        raise ValueError("model SHA-256 mismatch")
    return model


def himax_port(device):
    path = Path(device)
    if path.parent != Path("/dev/serial/by-id") or "USB_Dual_Serial" not in path.name or not path.name.endswith("-if02"):
        raise ValueError("expected the stable USB identity of the Watcher ESP32 interface")
    target = path.with_name(path.name[:-2] + "00")
    if not path.is_char_device() or not target.is_char_device() or path.resolve() == target.resolve():
        raise ValueError("Watcher Himax USB interface is unavailable")
    return str(target)


def wait_text(serial, text, duration, prompt=False):
    deadline = time.monotonic() + duration
    seen = b""
    while time.monotonic() < deadline:
        if prompt:
            serial.write(b"1")
        seen = (seen + serial.read(256))[-2048:]
        if text in seen:
            return
    raise TimeoutError(f"Himax did not send {text.decode()}")


def write_model(serial, model):
    from xmodem import XMODEM

    deadline = time.monotonic() + 170

    def get(size, timeout=1):
        if time.monotonic() >= deadline:
            raise TimeoutError("Himax model transfer timed out")
        serial.timeout = min(timeout, 1)
        return serial.read(size) or None

    def put(data, timeout=1):
        if time.monotonic() >= deadline:
            raise TimeoutError("Himax model transfer timed out")
        return serial.write(data)

    transfer = XMODEM(get, put)
    config = struct.pack("<2sII2s", b"\xc0\x5a", CUSTOM_OFFSET, 0, b"\x5a\xc0").ljust(128, b"\xff")
    if not transfer.send(BytesIO(config), retry=12, timeout=2):
        raise OSError("Himax rejected the custom-slot offset")
    wait_text(serial, DONE_PROMPT, 12)
    serial.write(b"n")
    if not transfer.send(BytesIO(model), retry=12, timeout=2):
        raise OSError("Himax rejected the model transfer")
    wait_text(serial, DONE_PROMPT, 18)
    serial.write(b"y")


def maintenance(gateway, port, model=None):
    serial = Serial(port=None, baudrate=921600, timeout=.10, write_timeout=2, exclusive=True)
    serial.port = port
    serial.dtr = serial.rts = False
    serial.open()
    try:
        try:
            gateway.call("vision.model.maintenance@1", enabled=True)
            wait_text(serial, BURN_PROMPT, 12, prompt=True)
            if model is not None:
                write_model(serial, model)
        finally:
            gateway.call("vision.model.maintenance@1", enabled=False)
    finally:
        serial.close()


def entries(status):
    value = status["models"]
    return value if isinstance(value, list) else value["models"]


def install(gateway, port, model, rollback):
    prior = gateway.call("vision.models@1")
    models = entries(prior)
    custom = next((item for item in models if item["id"] == CUSTOM_ID), None)
    if custom and custom["address"] != CUSTOM_OFFSET:
        raise ValueError("installed slot 4 does not match the Watcher flash layout")
    if any(CUSTOM_OFFSET <= item["address"] < CUSTOM_OFFSET + len(model) and
           item["id"] != CUSTOM_ID for item in models):
        raise ValueError("model range overlaps a different slot")
    if custom and (rollback is None or (custom["size"] > 0 and len(rollback) != custom["size"])):
        raise ValueError("replacing slot 4 requires its known previous artifact and SHA-256; size 0 is unknown")
    if custom and prior["active_model"] == CUSTOM_ID:
        checksum = prior.get("info", {}).get("checksum", "").lower()
        checksum = checksum.removeprefix("md5:").removeprefix("sha256:")
        if len(checksum) == 32 and hashlib.md5(rollback).hexdigest() != checksum:
            raise ValueError("rollback file does not match the device model MD5")
        if len(checksum) == 64 and hashlib.sha256(rollback).hexdigest() != checksum:
            raise ValueError("rollback file does not match the device model SHA-256")
    try:
        maintenance(gateway, port, model)
        verified = gateway.call("vision.models@1")
        current = next((item for item in entries(verified) if item["id"] == CUSTOM_ID), None)
        if not current or current["address"] != CUSTOM_OFFSET or current["size"] not in (0, len(model)):
            raise ValueError("Himax did not enumerate the expected slot and model length")
        gateway.call("vision.model.select@1", model_id=CUSTOM_ID)
        inference = gateway.call("vision.infer@1")
        if inference.get("model_id") != CUSTOM_ID:
            raise ValueError("Himax did not infer using the installed slot")
        return {"model": current, "inference": inference,
                "size_reported": current["size"] or None}
    except (OSError, ValueError, KeyError):
        if rollback is not None:
            maintenance(gateway, port, rollback)
        if not prior["preferred_model"] and prior["active_model"] > 0:
            gateway.call("vision.model.select@1", model_id=prior["active_model"])
        gateway.call("vision.model.select@1", model_id=prior["preferred_model"])
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--probe", action="store_true", help="verify the bootloader prompt without writing")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--rollback", type=Path)
    parser.add_argument("--rollback-sha256")
    args = parser.parse_args()
    if args.probe == bool(args.model) or bool(args.model) != bool(args.sha256):
        parser.error("choose --probe or supply --model and --sha256")
    if bool(args.rollback) != bool(args.rollback_sha256):
        parser.error("supply --rollback and --rollback-sha256 together")
    config = json.loads(args.config.read_text())
    port = himax_port(config["device"])
    gateway = Gateway(config)
    if args.probe:
        maintenance(gateway, port)
        print(json.dumps({"uart_bootloader": True, "flash_written": False}))
        return
    import xmodem  # Check the loader dependency before entering maintenance.

    model = model_bytes(args.model, args.sha256)
    rollback = model_bytes(args.rollback, args.rollback_sha256) if args.rollback else None
    print(json.dumps(install(gateway, port, model, rollback), ensure_ascii=False))


if __name__ == "__main__":
    main()
