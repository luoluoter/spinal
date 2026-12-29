"""Check documented source versions and emit the GitHub Actions firmware matrix."""
import json
import re
import tomllib
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def matrix():
    boards = json.loads((root / "organs/boards.json").read_text())
    ports = {p.parent.name for p in root.glob("port/*/version.txt")}
    if {b["board"] for b in boards} != ports or len(boards) != len(ports):
        raise ValueError("Register each versioned port once in organs/boards.json")
    versions = {"Python SDK": tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"],
                "安卓客户端": re.search(r"^version: (\S+)", (root / "clients/mobile/pubspec.yaml").read_text(), re.M)[1],
                "Spinal 设备协议": ".".join(re.findall(r"#define SPINAL_PROTOCOL_(?:MAJOR|MINOR|PATCH) (\d+)",
                                                   (root / "core/protocol_version.h").read_text()))}
    for item in boards:
        port = root / "port" / item["board"]
        if (item["name"] in versions or not (port / "CMakeLists.txt").is_file()
                or not re.fullmatch(r"[a-z0-9_]+", item["board"])
                or not re.fullmatch(r"esp[0-9a-z]+", item["target"])
                or not re.fullmatch(r"\d+\.\d+\.\d+", item["idf"])):
            raise ValueError(f"Invalid board manifest entry {item}")
        versions[item["name"]] = (port / "version.txt").read_text().strip()
    versions["macOS"] = versions["安卓客户端"]
    for path, labels in (("docs/reference/compatibility.md", {}),
                         ("docs/en/reference/compatibility.md",
                          {"安卓客户端": "Android", "Spinal 设备协议": "Device protocol"})):
        docs = (root / path).read_text()
        for name, version in versions.items():
            label = labels.get(name, name)
            if f"| {label} | {version} |" not in docs:
                raise ValueError(f"Update {path} for {label} {version}")
    return {"include": boards}


if __name__ == "__main__":
    print(json.dumps(matrix(), separators=(",", ":")))
