"""Join a camera-only hotspot from the LCD's pairing QR."""
import ipaddress
import json
import re
import subprocess
from time import monotonic, sleep


PREFIX = "BODYLENS1:"
LCD_IP = "192.168.4.1"

JOIN_WIFI = r"""
import CoreWLAN
import Foundation

let data = FileHandle.standardInput.readDataToEndOfFile()
guard let values = try JSONSerialization.jsonObject(with: data) as? [String],
      values.count == 2,
      let wifi = CWWiFiClient.shared().interface(),
      let name = wifi.interfaceName else { exit(2) }
let networks = try wifi.scanForNetworks(withSSID: Data(values[0].utf8))
guard let target = networks.max(by: { $0.rssiValue < $1.rssiValue }) else { exit(3) }
try wifi.associate(to: target, password: values[1])
guard wifi.ssid() == values[0] else { exit(4) }
print(name)
"""


def parse_lens_qr(code):
    match = re.fullmatch(r"BODYLENS1:(BODYLENS-[0-9A-F]{4}):([0-9A-F]{32})", code)
    if not match:
        raise ValueError("请扫描 LCD147 相机菜单中「配对 Mac」的二维码")
    return match.groups()


def join_camera_hotspot(ssid, token):
    try:
        result = subprocess.run(["/usr/bin/xcrun", "swift", "-e", JOIN_WIFI],
                                input=json.dumps([ssid, token[:24]]), text=True,
                                timeout=30, capture_output=True, check=True)
    except subprocess.SubprocessError as error:
        raise ValueError("Mac 没能加入相机热点。请确认 LCD147 仍显示配对码，并允许脊髓访问 Wi-Fi。") from error
    interface = result.stdout.strip()
    if not re.fullmatch(r"en[0-9]{1,3}", interface):
        raise ValueError("无法确认 Mac 的 Wi-Fi 接口")
    until = monotonic() + 10
    while monotonic() < until:
        result = subprocess.run(["/usr/sbin/ipconfig", "getifaddr", interface],
                                text=True, timeout=2, capture_output=True)
        try:
            address = ipaddress.IPv4Address(result.stdout.strip())
        except ipaddress.AddressValueError:
            sleep(.3)
            continue
        if address in ipaddress.IPv4Network("192.168.4.0/24") and str(address) != LCD_IP:
            return str(address)
        sleep(.3)
    raise ValueError("Mac 已尝试加入热点，但 LCD147 没有分配地址")
