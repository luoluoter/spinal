"""Back up device registrations and local apps for migration."""
import argparse
import base64
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent / "runtime"))
from app_library import AppLibrary, DRAFT_FORMAT, SHARE_FORMAT
from capability_adapters import DISABLED_CLOUD_FILE, validate_disabled_cloud
from gateway_client import cloud_endpoint
from organs import OrganStore, write_private_json
from workflow_apps import WorkflowApps


def organ_path(settings):
    return settings.with_name(f"{settings.stem}-organs.json")


def read_object(path):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("JSON contains duplicate keys")
            result[key] = value
        return result

    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def publish_new(staged_file, destination):
    # Linking is atomic and will fail if another process creates the file first.
    os.chmod(staged_file, 0o600)
    os.link(staged_file, destination)


def export_organs(settings, destination, keep_bindings=False):
    try:
        records = read_object(organ_path(settings))
    except FileNotFoundError:
        records = {}
    portable = {}
    gateway_count = 0
    for organ_id, record in records.items():
        if not isinstance(record, dict):
            raise ValueError("Invalid organ registration")
        if record.get("kind") == "gateway":
            gateway_count += 1
            continue
        portable[organ_id] = {key: record[key] for key in ("kind", "role")}
        if keep_bindings:
            portable[organ_id].update(
                endpoint=record.get("endpoint", ""), usb_identity=record.get("usb_identity", "")
            )

    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        staged = Path(directory)
        validate_records(portable, staged / "validation-organs.json", keep_bindings)
        backup = staged / "backup.json"
        backup.write_text(json.dumps({
            "version": 1, "includes_bindings": keep_bindings, "organs": portable,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        publish_new(backup, destination)
    return {"organs": len(portable), "gateways_to_reconnect": gateway_count}


def validate_records(records, staged_path, includes_bindings):
    if not isinstance(records, dict):
        raise ValueError("Expected an organ map")
    fields = {"kind", "role"}
    if includes_bindings:
        fields |= {"endpoint", "usb_identity"}
    store = OrganStore(staged_path)
    for organ_id, record in records.items():
        if not isinstance(record, dict) or set(record) != fields:
            raise ValueError("Invalid fields in organ backup")
        if any(not isinstance(value, str) for value in record.values()):
            raise ValueError("Expected text fields in organ backup")
        store.register(organ_id, record["kind"], record["role"],
                       record.get("endpoint", ""), record.get("usb_identity", ""))
    if not records:
        store.save({})


def restore_organs(source, settings, dry_run=False):
    backup = read_object(source)
    if (set(backup) != {"version", "includes_bindings", "organs"}
            or type(backup["version"]) is not int or backup["version"] != 1
            or type(backup["includes_bindings"]) is not bool):
        raise ValueError("Unsupported organ backup format")

    destination = organ_path(settings)
    if settings.parent.exists() and any(settings.parent.iterdir()):
        raise FileExistsError("Choose a new or empty settings directory")
    if not dry_run:
        settings.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=None if dry_run else settings.parent) as directory:
        staged = Path(directory) / destination.name
        validate_records(backup["organs"], staged, backup["includes_bindings"])
        if not dry_run:
            publish_new(staged, destination)
    return {"organs": len(backup["organs"]), "includes_bindings": backup["includes_bindings"],
            "dry_run": dry_run}



def export_apps(settings, destination, local_app_references=None):
    library = AppLibrary(settings.with_name("app-library"))
    bundles = []
    requires_local_trust = 0
    for item_id, item in library.catalog().items():
        if item["kind"] == "draft":
            elf = library._file(item["elf"], 8192)
            bundles.append({"format": DRAFT_FORMAT, "name": item["name"],
                            "elf": base64.b64encode(elf).decode("ascii")})
        elif item.get("share_signature") and item.get("publisher"):
            bundles.append(library.export_bundle(item_id))
        else:
            requires_local_trust += 1
            if local_app_references is not None:
                local_app_references[item_id] = item["name"]

    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        staged = Path(directory)
        # Re-import the portable records to check the same contract as restore.
        import_apps(bundles, AppLibrary(staged / "validation"))
        backup = staged / "app-backup.json"
        backup.write_text(json.dumps({
            "format": "spinal-app-library-backup-v1", "apps": bundles,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        publish_new(backup, destination)
    return {"apps": len(bundles), "apps_requiring_local_release_configuration": requires_local_trust}


def import_apps(bundles, library):
    if not isinstance(bundles, list):
        raise ValueError("Expected a list of apps")
    ids = set()
    for bundle in bundles:
        if not isinstance(bundle, dict) or bundle.get("format") not in (DRAFT_FORMAT, SHARE_FORMAT):
            raise ValueError("Invalid app in library backup")
        if bundle["format"] == SHARE_FORMAT and "publisher" not in bundle:
            raise ValueError("A portable release must include its publisher key")
        app_id = library.import_bundle(bundle)["id"]
        if app_id in ids:
            raise ValueError("Duplicate app in library backup")
        ids.add(app_id)


def restore_apps(source, settings, dry_run=False):
    backup = read_object(source)
    if set(backup) != {"format", "apps"} or backup["format"] != "spinal-app-library-backup-v1":
        raise ValueError("Unsupported app library backup format")
    destination = settings.with_name("app-library")
    if os.path.lexists(destination):
        raise FileExistsError("Choose a settings directory without an app library")
    if not dry_run:
        destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=None if dry_run else destination.parent) as directory:
        staged = Path(directory) / destination.name
        staged.mkdir(mode=0o700)
        import_apps(backup["apps"], AppLibrary(staged))
        if not dry_run:
            if os.path.lexists(destination):
                raise FileExistsError("An app library already exists")
            staged.rename(destination)
    return {"apps": len(backup["apps"]), "dry_run": dry_run}


# Runtime configuration filenames are deliberately not used for restored plans.
TOPOLOGY_FORMAT = "spinal-topology-reconnect-v1"
SOURCE_FILES = ("adapter-sources", "camera-sources", "display-sources", "imu-sources")
SOURCE_FIELDS = ("host", "port", "device_transport", "gateway", "forwarded_port",
                 "hide_topology_node", "direct_preview_url")
RELAY_FIELDS = ("name", "address", "ssh_target", "spinal_port", "wireless")


def source_fields(name):
    return SOURCE_FIELDS + ("base_url",) if name == "adapter-sources" else SOURCE_FIELDS


def topology_rows(records, fields):
    if not isinstance(records, dict):
        raise ValueError("Expected topology records")
    result = {}
    for item_id, record in records.items():
        if not item_id or not isinstance(record, dict):
            raise ValueError("Invalid topology record")
        row = {}
        for key in fields:
            if key not in record:
                continue
            value = record[key]
            if key in ("wireless", "hide_topology_node"):
                valid = type(value) is bool
            elif key in ("port", "spinal_port", "forwarded_port"):
                valid = type(value) is int and 1 <= value <= 65535
            else:
                valid = isinstance(value, str) and 0 < len(value) <= 512 and value.isprintable()
            if not valid:
                raise ValueError(f"Invalid topology field: {key}")
            if key == "base_url":
                try:
                    cloud_endpoint(value)
                except ValueError:
                    continue
            elif key == "direct_preview_url":
                url = urlsplit(value)
                if (url.scheme not in ("ws", "wss") or not url.hostname or url.username is not None
                        or url.path not in ("", "/") or url.query or url.fragment):
                    continue
            elif key in ("host", "address") and not re.fullmatch(r"[a-zA-Z0-9_.:-]+", value):
                continue
            elif key == "ssh_target" and not re.fullmatch(r"(?:[a-zA-Z0-9_.-]+@)?[a-zA-Z0-9_.-]+", value):
                continue
            row[key] = value
        result[item_id] = row
    return result


def export_topology(settings, destination):
    def optional_records(path):
        return read_object(path) if path.exists() else {}

    sources = {name: topology_rows(optional_records(settings.with_name(name + ".json")), source_fields(name))
               for name in SOURCE_FILES}
    relays = topology_rows(optional_records(settings.with_name("relays.json")), RELAY_FIELDS)
    ganglions = topology_rows(optional_records(settings.with_name("ganglions.json")), RELAY_FIELDS)
    gateways = {key: record for key, record in optional_records(organ_path(settings)).items()
                if isinstance(record, dict) and record.get("kind") == "gateway"}
    plan = {
        "format": TOPOLOGY_FORMAT,
        "relays": relays,
        "sources": sources,
        "gateway_bindings": topology_rows(gateways, ("host_id",)),
    }
    if ganglions:
        plan["ganglions"] = ganglions
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        staged = Path(directory) / "reconnect.json"
        staged.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        publish_new(staged, destination)
    return topology_counts(plan)


def topology_counts(plan):
    return {"gateways": len(plan["gateway_bindings"]), "relays": len(plan["relays"]),
            "sources": sum(len(source) for source in plan["sources"].values()),
            **({"ganglions": len(plan["ganglions"])} if "ganglions" in plan else {})}


def restore_topology(source, settings, dry_run=False):
    plan = read_object(source)
    if (set(plan) - {"ganglions"} != {"format", "relays", "sources", "gateway_bindings"}
            or plan["format"] != TOPOLOGY_FORMAT or not isinstance(plan["sources"], dict)
            or set(plan["sources"]) != set(SOURCE_FILES)):
        raise ValueError("Unsupported topology backup format")
    cleaned = {
        "format": TOPOLOGY_FORMAT,
        "relays": topology_rows(plan["relays"], RELAY_FIELDS),
        "sources": {name: topology_rows(records, source_fields(name))
                    for name, records in plan["sources"].items()},
        "gateway_bindings": topology_rows(plan["gateway_bindings"], ("host_id",)),
    }
    if "ganglions" in plan:
        cleaned["ganglions"] = topology_rows(plan["ganglions"], RELAY_FIELDS)
    if cleaned != plan:
        raise ValueError("Unexpected or unsafe fields in topology backup")

    destination = settings.with_name("topology-reconnect.json")
    if os.path.lexists(destination):
        raise FileExistsError("A topology reconnect plan already exists")
    if not dry_run:
        settings.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=settings.parent) as directory:
            staged = Path(directory) / destination.name
            staged.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            publish_new(staged, destination)
    return {**topology_counts(cleaned), "dry_run": dry_run, "state": "pending_reconnect"}


PROFILE_FORMAT = "spinal-profile-backup-v1"


def validate_local_app_references(references):
    if not isinstance(references, dict) or len(references) > 4096:
        raise ValueError("Invalid local App references")
    for app_id, name in references.items():
        if (not 0 < len(app_id) <= 128 or not app_id.isprintable()
                or not isinstance(name, str) or not 0 < len(name) <= 256 or not name.isprintable()):
            raise ValueError("Invalid local App reference")
    return references


def export_profile(settings, destination, keep_bindings=False):
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        staged = Path(directory)
        organs = staged / "organs.json"
        apps = staged / "apps.json"
        topology = staged / "topology.json"
        local_app_references = {}
        counts = {**export_organs(settings, organs, keep_bindings),
                  **export_apps(settings, apps, local_app_references), **export_topology(settings, topology)}
        workflow_store = WorkflowApps(settings.with_name("workflow-apps.json"))
        workflows = workflow_store.catalog()
        workflow_store.validate_catalog(workflows)
        preferences = settings.with_name(DISABLED_CLOUD_FILE)
        try:
            disabled = validate_disabled_cloud(json.loads(preferences.read_text(encoding="utf-8")))
        except FileNotFoundError:
            disabled = set()
        backup = {
            "format": PROFILE_FORMAT, "organs": read_object(organs),
            "apps": read_object(apps), "topology": read_object(topology), "workflows": workflows,
        }
        if local_app_references:
            backup["local_app_references"] = validate_local_app_references(local_app_references)
        if disabled:
            backup["disabled_cloud"] = sorted(disabled)
        counts["workflows"] = len(workflows)
        counts["disabled_cloud"] = len(disabled)
        bundle = staged / "profile.json"
        bundle.write_text(json.dumps(backup, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        publish_new(bundle, destination)
    return counts


def restore_profile(source, settings, dry_run=False):
    backup = read_object(source)
    if (set(backup) - {"workflows", "disabled_cloud", "local_app_references"} != {"format", "organs", "apps", "topology"}
            or backup["format"] != PROFILE_FORMAT):
        raise ValueError("Unsupported profile backup format")
    local_app_references = validate_local_app_references(backup.get("local_app_references", {}))
    destination = settings.parent
    if os.path.lexists(destination):
        raise FileExistsError("Choose a new profile directory")
    if not dry_run:
        destination.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=None if dry_run else destination.parent) as directory:
        staged = Path(directory)
        staged_settings = staged / "profile" / settings.name
        counts = {}
        for name, restore in (("organs", restore_organs), ("apps", restore_apps),
                              ("topology", restore_topology)):
            part = staged / (name + ".json")
            part.write_text(json.dumps(backup[name], ensure_ascii=False), encoding="utf-8")
            counts.update(restore(part, staged_settings))
        if local_app_references:
            restored_apps = AppLibrary(staged_settings.with_name("app-library")).catalog()
            if restored_apps.keys() & local_app_references.keys():
                raise ValueError("An App cannot be both portable and local-only")
            counts["local_app_references"] = local_app_references
            counts["apps_requiring_local_release_configuration"] = len(local_app_references)
        workflows = backup.get("workflows", {})
        WorkflowApps(staged_settings.with_name("workflow-apps.json")).restore(workflows)
        counts["workflows"] = len(workflows)
        disabled = validate_disabled_cloud(backup.get("disabled_cloud", []))
        if disabled:
            write_private_json(staged_settings.with_name(DISABLED_CLOUD_FILE), sorted(disabled))
        counts["disabled_cloud"] = len(disabled)
        if not dry_run:
            counts["inventory"] = {
                "saved_device_ids": sorted(f"organ:{organ_id}" for organ_id in backup["organs"]["organs"]),
                "saved_app_ids": sorted(AppLibrary(staged_settings.with_name("app-library")).catalog()),
                "saved_workflow_revisions": {key: record["revision"] for key, record in workflows.items()},
            }
            if os.path.lexists(destination):
                raise FileExistsError("A profile directory already exists")
            staged_settings.parent.chmod(0o700)
            staged_settings.parent.rename(destination)
    return {**counts, "dry_run": dry_run}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    export = commands.add_parser("export")
    export.add_argument("settings", type=Path)
    export.add_argument("backup", type=Path)
    export.add_argument("--include-bindings", action="store_true")
    restore = commands.add_parser("restore")
    restore.add_argument("backup", type=Path)
    restore.add_argument("settings", type=Path)
    restore.add_argument("--dry-run", action="store_true")
    app_export = commands.add_parser("export-apps")
    app_export.add_argument("settings", type=Path)
    app_export.add_argument("backup", type=Path)
    app_restore = commands.add_parser("restore-apps")
    app_restore.add_argument("backup", type=Path)
    app_restore.add_argument("settings", type=Path)
    app_restore.add_argument("--dry-run", action="store_true")
    topology_export = commands.add_parser("export-topology")
    topology_export.add_argument("settings", type=Path)
    topology_export.add_argument("backup", type=Path)
    topology_restore = commands.add_parser("restore-topology")
    topology_restore.add_argument("backup", type=Path)
    topology_restore.add_argument("settings", type=Path)
    topology_restore.add_argument("--dry-run", action="store_true")
    profile_export = commands.add_parser("export-profile")
    profile_export.add_argument("settings", type=Path)
    profile_export.add_argument("backup", type=Path)
    profile_export.add_argument("--include-bindings", action="store_true")
    profile_restore = commands.add_parser("restore-profile")
    profile_restore.add_argument("backup", type=Path)
    profile_restore.add_argument("settings", type=Path)
    profile_restore.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        if args.action == "export":
            result = export_organs(args.settings, args.backup, args.include_bindings)
        elif args.action == "restore":
            result = restore_organs(args.backup, args.settings, args.dry_run)
        elif args.action == "export-apps":
            result = export_apps(args.settings, args.backup)
        elif args.action == "restore-apps":
            result = restore_apps(args.backup, args.settings, args.dry_run)
        elif args.action == "export-topology":
            result = export_topology(args.settings, args.backup)
        elif args.action == "restore-topology":
            result = restore_topology(args.backup, args.settings, args.dry_run)
        elif args.action == "export-profile":
            result = export_profile(args.settings, args.backup, args.include_bindings)
        else:
            result = restore_profile(args.backup, args.settings, args.dry_run)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
