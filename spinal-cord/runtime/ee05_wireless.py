"""Switch a single EE05 between registered transport endpoints."""
import json
import secrets
import subprocess
import time

from body.client import BodyError


def tune_pi_ble(address):
    # Set the connection parameters on this peer, leaving other BLE sessions alone.
    prefix = ["sudo", "-n", "hcitool", "-i", "hci0"]
    active = subprocess.run([*prefix, "con"], capture_output=True, text=True, check=True, timeout=4)
    for line in active.stdout.splitlines():
        fields = line.split()
        if len(fields) > 4 and fields[1:4] == ["LE", address.upper(), "handle"] and fields[4].isdigit():
            subprocess.run([*prefix, "lecup", f"--handle={fields[4]}", "--min=12", "--max=16",
                            "--latency=0", "--timeout=500"], check=True, timeout=4)
            return
    raise OSError("EE05 BLE connection handle was not found on hci0")


class EE05Wireless:
    def __init__(self, connection, config, state_path):
        self.connection = connection
        self.targets = {"wifi": config["wifi"], "ble": config["ble"]}
        if config.get("serial"):
            self.targets["serial"] = config["serial"]
        self.serial_route = config.get("serial_route", {})
        self.wifi_profile = config.get("pi_wifi_profile")
        self.state_path = state_path

    def save(self, current, target=None, token=None, restore_wifi=False):
        temporary = self.state_path.with_suffix(".tmp")
        state = {"current": current, "target": target, "token": token}
        if restore_wifi:
            state["restore_wifi"] = True
        temporary.write_text(json.dumps(state))
        temporary.replace(self.state_path)

    def prepare(self, mode):
        self.connection.retarget(self.targets[mode])
        if not self.wifi_profile or mode == "serial":
            return
        # This Pi is managed over Ethernet. Its onboard radios have to take turns.
        if mode == "ble":
            subprocess.run(["sudo", "-n", "nmcli", "radio", "wifi", "off"], check=True, timeout=5)
            return
        self.activate_wifi()

    def activate_wifi(self):
        subprocess.run(["sudo", "-n", "nmcli", "radio", "wifi", "on"], check=True, timeout=5)
        for _ in range(4):
            active = subprocess.run(["nmcli", "-g", "GENERAL.CONNECTION", "device", "show", "wlan0"],
                                    capture_output=True, text=True, timeout=4)
            if active.stdout.strip() == self.wifi_profile:
                return
            activated = subprocess.run(["sudo", "-n", "nmcli", "--wait", "6", "connection", "up",
                                        self.wifi_profile, "ifname", "wlan0"],
                                       capture_output=True, timeout=8)
            if activated.returncode == 0:
                return
            time.sleep(1)
        raise OSError("EE05 gateway could not bring up its Wi-Fi hotspot")

    def wait_for(self, mode, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            status = self.connection.status()
            if status.get("nerve") == mode and status.get("online"):
                return status
            time.sleep(0.5)
        raise OSError(f"EE05 did not reconnect via {mode}")

    def action(self, action, mode, token):
        return self.connection.call(lambda body: body.ee05_link(action, mode, token))

    def restore(self, current, target, token, check_target=True, restore_wifi=False):
        # The board may have committed just before the gateway lost its reply.
        if check_target:
            try:
                self.prepare(target)
                status = self.wait_for(target, 5)
                if self.action("committed", target, token):
                    self.save(target)
                    return {**status, "switch": "complete"}
            except (OSError, subprocess.SubprocessError, BodyError):
                pass
        self.prepare(current)
        if restore_wifi and current == "serial" and self.wifi_profile:
            self.activate_wifi()
        status = self.wait_for(current, 65)
        self.save(current)
        return {**status, "switch": "rolled_back"}

    def start(self):
        with self.connection.lock:
            if not self.state_path.exists():
                return
            state = json.loads(self.state_path.read_text())
            if state["target"]:
                self.restore(state["current"], state["target"], state["token"],
                             restore_wifi=state.get("restore_wifi", False))
            else:
                self.prepare(state["current"])

    def active_wifi_profile(self):
        active = subprocess.run(["nmcli", "-g", "GENERAL.CONNECTION", "device", "show", "wlan0"],
                                capture_output=True, text=True, check=True, timeout=4)
        return active.stdout.strip()

    def ble_switch_readiness(self, status):
        current = status.get("nerve")
        if status.get("online") is not True or current not in self.targets or status.get("firmware", 0) < 3:
            return "board_unavailable"
        if current == "ble":
            return "already_bluetooth"
        if not self.wifi_profile:
            return "ready_to_try"
        try:
            active = self.active_wifi_profile()
        except (OSError, subprocess.SubprocessError):
            return "wifi_check_unavailable"
        if active == self.wifi_profile:
            return "would_pause_hotspot"
        return "ready_to_try" if active in ("", "--") else "would_disconnect_other_wifi"

    def switch(self, target):
        if target not in self.targets:
            raise ValueError("EE05 target link is not configured on this gateway")
        with self.connection.lock:
            status = self.connection.status()
            current = status.get("nerve")
            if status.get("online") is not True or current not in self.targets or status.get("firmware", 0) < 3:
                raise OSError("EE05 switching requires an online firmware v3 device")
            if target == "serial" and status["firmware"] < 4:
                raise OSError("EE05 USB serial switching requires firmware v4")
            if current == target:
                return {**status, "switch": "unchanged"}
            restore_wifi = False
            if target == "ble" and self.wifi_profile:
                active = self.active_wifi_profile()
                if active not in ("", "--", self.wifi_profile):
                    raise OSError("EE05 Bluetooth switch would disconnect an unrelated Wi-Fi profile")
                restore_wifi = current == "serial" and active == self.wifi_profile
            token = secrets.randbelow(0xfffffffe) + 1
            self.save(current, target, token, restore_wifi)
            try:
                accepted = self.action("trial", target, token)
            except (OSError, BodyError):
                # The acknowledgement can be lost because the device is already rebooting.
                accepted = True
            if not accepted:
                self.save(current)
                return {**status, "switch": "rejected"}
            confirmation_sent = False
            try:
                time.sleep(0.5)
                self.prepare(target)
                status = self.wait_for(target, 24)
                confirmation_sent = True
                if self.action("confirm", target, token):
                    self.save(target)
                    return {**status, "switch": "complete"}
            except (OSError, subprocess.SubprocessError, BodyError):
                pass
            return self.restore(current, target, token, check_target=confirmation_sent, restore_wifi=restore_wifi)
