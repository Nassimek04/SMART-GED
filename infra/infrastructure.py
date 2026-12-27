"""SmartGED infrastructure operator. Commands never target the legacy Compose project."""
from __future__ import annotations
import argparse
import datetime as dt
import hashlib
import json
import re
import secrets
import sys
import time
from pathlib import Path
from backup import backup, client, restore, retention_plan, snapshot, wait_mongo
from backup_crypto import initialize_keys
from safety import (BASE, OWNER, ROOT, SafetyError, compose, daemon, docker, environment,
                    exclusive_json, inspect, load, mongo_container, operation_lock,
                    prepare, private_directory, run, secret, validate_volume, volume_init, ensure_networks)

def validate_project(config):
    containers = docker("ps", "-aq", "--filter", "label=com.docker.compose.project="+config["project"]).decode().split()
    for identifier in containers:
        info = inspect("container", identifier)
        labels = info["Config"].get("Labels") or {}
        if labels.get("org.smartged.managed") != OWNER or labels.get("org.smartged.environment") != config["name"]:
            raise SafetyError("Compose project contains a foreign or unlabelled container")
        service = labels.get("com.docker.compose.service")
        if service not in ("mongo", "backend", "frontend"):
            raise SafetyError("Unexpected service in managed project")
        for mount in info["Mounts"]:
            if mount["Type"] == "volume" and (service != "mongo" or mount["Name"] != config["volume"]):
                raise SafetyError("Unexpected volume mount")

def start(config):
    validate_project(config)
    validate_volume(config)
    ensure_networks(config)
    # Compose is permitted to create only our explicitly initialized volume owner.
    compose(config, "up", "-d", "--wait", "mongo")
    container = mongo_container(config)
    docker("exec", container, "mongosh", "--quiet", "--file", "/opt/smartged/bootstrap.js", timeout=150)
    compose(config, "build", "backend", "frontend", timeout=1800)
    compose(config, "up", "-d", "--wait", "--wait-timeout", "180", "backend", "frontend")
    validate_project(config)
    with client(config) as connection:
        if config["database"] not in connection.list_database_names():
            raise SafetyError("Application database was not initialized")
    return {"started":True, "project":config["project"], "database":config["database"],
            "frontend":"http://127.0.0.1:"+str(config["frontend_port"])}

def status(config):
    summaries = []
    for identifier in docker("ps", "-aq", "--filter", "label=com.docker.compose.project="+config["project"]).decode().split():
        info = inspect("container", identifier)
        summaries.append({"service":info["Config"]["Labels"].get("com.docker.compose.service"),
                          "running":info["State"]["Running"],
                          "image":info["Image"],
                          "ports":info["NetworkSettings"]["Ports"]})
    directory = Path(config["backup_root"]) / config["name"]
    manifests = []
    for path in directory.glob("*.json"):
        try:
            manifest = json.loads(path.read_text())
            if manifest.get("verified") is True:
                manifests.append(path.stat().st_mtime)
        except (OSError, ValueError):
            continue
    age = (time.time()-max(manifests))/3600 if manifests else None
    return {"environment":config["name"], "containers":summaries,
            "last_verified_backup_age_hours":age,
            "backup_overdue":age is None or age > 26}

def configure_groq(config, source):
    if config["name"] != "dev":
        raise SafetyError("Groq configuration is restricted to development")
    # Read exactly the key; never copy or log the source environment.
    matches = re.findall(r"(?m)^\s*GROQ_API_KEY\s*=\s*(.*?)\s*$",
                         Path(source).read_text(encoding="utf-8-sig"))
    if len(matches) != 1:
        raise SafetyError("Expected exactly one Groq key")
    key = matches[0].strip().strip("\"'")
    if not re.fullmatch(r"gsk_[A-Za-z0-9_-]{20,200}", key):
        raise SafetyError("Source has no recognized Groq key")
    (Path(config["secret_dir"]) / "groq_key").write_text(key, encoding="utf-8")
    # Importing a key does not enable external document transmission.
    return {"key_configured":True, "enabled":config["groq_enabled"]}

def enable_groq(config):
    if config["name"] != "dev" or not secret(config, "groq_key"):
        raise SafetyError("An imported development Groq key is required")
    config["groq_enabled"] = True
    path = BASE / config["name"] / "config.json"
    path.write_text(json.dumps(config, indent=2)+"\n", encoding="utf-8")
    return {"enabled":True, "restart_required":True, "synthetic_documents_only":True}

def integration_test():
    """Only fresh run-specific storage can be seeded, recreated or rebuilt."""
    from verification import existing_resources, compare_existing, scan_image
    protected_before = existing_resources()
    name = "test_" + secrets.token_hex(6)
    config = prepare(name)
    volume_init(config)
    result = {"environment":name, "project":config["project"], "volume":config["volume"], "passed":False, "checks":{}}
    path = BASE / name / "integration-result.json"
    exclusive_json(BASE / name / "protected-resources-before.json", protected_before)
    try:
        with operation_lock(config):
            start(config)
            with client(config) as connection:
                db = connection[config["database"]]
                import gridfs
                from bson import ObjectId
                document_id = ObjectId()
                first, second = bytes(range(256))*4096, b"%PDF synthetic SmartGED preservation fixture\n"*10000
                fs = gridfs.GridFS(db)
                first_id = fs.put(first, filename="synthetic-v1.bin")
                second_id = fs.put(second, filename="synthetic-v2.pdf")
                db.users.insert_one({"_id":"synthetic-user", "email":"backup-test@example.invalid", "synthetic":True})
                db.comptes.insert_one({"_id":"synthetic-account", "user_id":"synthetic-user", "is_active":True, "synthetic":True})
                db.categories.insert_one({"_id":"synthetic-category", "nom":"Synthetic archive", "schema_revision":2})
                db.documents.insert_one({"_id":document_id, "titre":"Synthetic preservation fixture",
                    "statut":"actif", "statut_verification":"complet", "validation_status":"validated", "current_version":2, "metadata":{"reference":"SYNTHETIC-ONLY"}})
                db.document_versions.insert_many([
                    {"document_id":document_id, "version":1, "file_id":first_id},
                    {"document_id":document_id, "version":2, "file_id":second_id}])
                db.document_analyses.insert_one({"document_id":document_id, "synthetic":True, "provider":"deterministic"})
                db.document_history_events.insert_one({"document_id":document_id, "action":"VALIDATION_DEFINITIVE",
                                                "previous_state":"A_VERIFIER", "state":"VALIDE"})
                expected = snapshot(connection)
            result["checks"]["synthetic_seed_and_gridfs"] = True
            container = mongo_container(config)
            docker("restart", container, timeout=90)
            wait_mongo(__import__("safety").uri_for(config, "administrator"))
            with client(config) as connection:
                assert snapshot(connection) == expected, "Restart changed data"
            result["checks"]["container_restart"] = True
            # Recreate only containers in this invocation's new test project.
            compose(config, "up", "-d", "--force-recreate", "--wait", "mongo")
            wait_mongo(__import__("safety").uri_for(config, "administrator"))
            with client(config) as connection:
                assert snapshot(connection) == expected, "Recreation changed data"
            result["checks"]["container_recreation"] = True
            compose(config, "build", "--no-cache", "backend", "frontend", timeout=1800)
            compose(config, "up", "-d", "--force-recreate", "--wait", "--wait-timeout", "180", "backend", "frontend")
            with client(config) as connection:
                assert snapshot(connection) == expected, "Application rebuild changed data"
            result["checks"]["application_image_rebuild"] = True
            manifest_path, manifest = backup(config)
            result["checks"]["encrypted_backup_and_exact_restoration"] = manifest["verified"]
            result["backup_manifest"] = str(manifest_path)
            # Compare actual mounts, not merely different database names.
            test_volume = inspect("volume", config["volume"])["Name"]
            for environment_name in ("dev", "demo"):
                other = load(environment_name)
                if other["volume"] == test_volume:
                    raise SafetyError("Environment storage collision")
                validate_volume(other)
                mongo_container(other)
                with client(other) as other_connection:
                    if config["database"] in other_connection.list_database_names():
                        raise SafetyError("Test data appeared in another environment")
            result["checks"]["separate_environment_volumes"] = True
            # Docker Config.Env and image history must not contain any generated secret.
            needles = [secret(config, key) for key in ("root_password", "app_password", "backup_password", "jwt_secret")]
            for identifier in compose(config, "ps", "-q").decode().split():
                info = inspect("container", identifier)
                image = inspect("image", info["Image"])
                history = docker("image", "history", "--no-trunc", info["Image"])
                logs = docker("logs", identifier, timeout=30)
                rendered = json.dumps(info["Config"]) + json.dumps(image) + history.decode(errors="replace") + logs.decode(errors="replace")
                if any(value in rendered for value in needles):
                    raise SafetyError("A generated secret appeared in configuration, image metadata or logs")
                scan_image(info["Image"],needles)
            result["checks"]["secret_metadata_logs_and_image_content"] = True
            protected_after = existing_resources()
            exclusive_json(BASE / name / "protected-resources-after.json", protected_after)
            compare_existing(protected_before,protected_after)
            result["checks"]["pre_existing_resources_unchanged"] = True
            result["passed"] = all(result["checks"].values())
            return result
    finally:
        # Stop only this invocation's synthetic stack; preserve all test storage.
        try:
            validate_project(config)
            compose(config, "stop")
        finally:
            exclusive_json(path, result)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "volume-init", "up", "status", "stop",
        "keys-init", "backup", "restore", "retention-plan", "configure-groq", "enable-groq", "verify"])
    parser.add_argument("--environment", default="dev")
    parser.add_argument("--source-env", type=Path)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    if args.command == "keys-init":
        initialize_keys(BASE / "backup-public.pem")
        return {"recovery_keys_initialized":True, "off_device_escrow_required":True}
    if args.command == "prepare":
        config = prepare(args.environment)
        return {"prepared":config["name"], "private_configuration":str(BASE / config["name"])}
    if args.command == "verify":
        daemon()
        return integration_test()
    config = load(args.environment)
    with operation_lock(config):
        if args.command == "configure-groq":
            if not args.source_env:
                raise SafetyError("--source-env is required")
            return configure_groq(config, args.source_env)
        if args.command == "enable-groq":
            return enable_groq(config)
        if args.command == "retention-plan":
            return retention_plan(config)
        daemon()
        if args.command == "volume-init":
            volume_init(config)
            return {"volume_initialized":config["volume"]}
        if args.command == "up":
            return start(config)
        if args.command == "status":
            return status(config)
        if args.command == "stop":
            validate_project(config)
            validate_volume(config)
            compose(config, "stop")
            return {"stopped_project":config["project"], "data_preserved":True}
        if args.command == "backup":
            path, manifest = backup(config)
            return {"manifest":str(path), "verified":manifest["verified"]}
        if args.command == "restore":
            if not args.manifest:
                raise SafetyError("--manifest is required")
            path = args.manifest.resolve()
            root = Path(config["backup_root"]).resolve() / config["name"]
            if path.parent != root or path.suffix != ".json":
                raise SafetyError("Restore accepts only this environment's backup manifests")
            manifest = json.loads(path.read_text(encoding="utf-8"))
            return restore(path.with_suffix(".sgbk"), manifest)

if __name__ == "__main__":
    try:
        result = main()
        print(json.dumps(result, indent=2))
        if result and result.get("backup_overdue"):
            sys.exit(2)
    except Exception as error:
        message = str(error) if isinstance(error, SafetyError) else "Operation failed; sensitive tool output withheld"
        print(json.dumps({"ok":False, "error_type":type(error).__name__, "message":message}), file=sys.stderr)
        sys.exit(1)
