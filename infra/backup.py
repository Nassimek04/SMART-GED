"""Full replica-set backups and isolated restore verification; no in-place restore."""
from __future__ import annotations
import datetime as dt
import hashlib
import json
import secrets
import subprocess
import time
import threading
from pathlib import Path
import gridfs
from bson.json_util import CANONICAL_JSON_OPTIONS, dumps
from cryptography.hazmat.primitives import serialization
from pymongo import MongoClient
from pymongo.read_concern import ReadConcern
from backup_crypto import decrypt, encrypt, private_key, sha256, _decrypt_pass
from safety import (BASE, IMAGE, OWNER, SafetyError, docker, exclusive_json,
                    free_port, mongo_container, outside_repository, private_directory,
                    secret, source_revision, uri_for, create_network)

def process_deadline(process, seconds=900):
    """Bound streaming tool I/O as well as the final wait; never signal MongoDB."""
    timer = threading.Timer(seconds, process.kill)
    timer.daemon = True
    timer.start()
    return timer


def client(config):
    return MongoClient(uri_for(config, "administrator"),
                       serverSelectionTimeoutMS=5000, appname="smartged-data-protection")

def canonical(value):
    return dumps(value, json_options=CANONICAL_JSON_OPTIONS, sort_keys=True,
                 separators=(",", ":")).encode()

def collection_summary(collection):
    digest = hashlib.sha256()
    count = 0
    for document in collection.find().sort("_id", 1):
        digest.update(canonical(document) + b"\n")
        count += 1
    indexes = sorted((dict(i) for i in collection.list_indexes()), key=lambda i:i["name"])
    return {"count":count, "sha256":digest.hexdigest(),
            "indexes_sha256":hashlib.sha256(canonical(indexes)).hexdigest()}

def snapshot(connection):
    """Persist hashes/counts only; never user documents or password hashes."""
    result = {"databases":{}, "authentication":{}}
    for name in sorted(connection.list_database_names()):
        if name in ("local", "config", "admin"):
            continue
        db = connection.get_database(name, read_concern=ReadConcern("majority"))
        collections, buckets = {}, {}
        entries = list(db.list_collections())
        for entry in sorted(entries, key=lambda x:x["name"]):
            coll = entry["name"]
            if entry["type"] != "collection":
                raise SafetyError("Views or unsupported collection types require a reviewed backup strategy")
            collections[coll] = collection_summary(db[coll])
            collections[coll]["options_sha256"] = hashlib.sha256(canonical(entry.get("options", {}))).hexdigest()
        prefixes = {n.rsplit(".",1)[0] for n in collections if n.endswith((".files", ".chunks"))}
        for prefix in sorted(prefixes):
            files = db[prefix+".files"]
            chunks = db[prefix+".chunks"]
            identifiers = {document["_id"] for document in files.find({}, {"_id":1})}
            if any(document["files_id"] not in identifiers for document in chunks.find({}, {"files_id":1})):
                raise SafetyError("Orphaned GridFS chunks detected")
            binaries = {}
            fs = gridfs.GridFS(db, collection=prefix)
            for document in files.find().sort("_id",1):
                file = fs.get(document["_id"])
                digest = hashlib.sha256()
                length = 0
                while block := file.read(1024*1024):
                    length += len(block)
                    digest.update(block)
                expected = (length + document["chunkSize"]-1)//document["chunkSize"]
                actual = list(chunks.find({"files_id":document["_id"]}, {"n":1}).sort("n",1))
                if length != document["length"] or [c["n"] for c in actual] != list(range(expected)):
                    raise SafetyError("GridFS length or chunk sequence mismatch")
                identifier = hashlib.sha256(canonical(document["_id"])).hexdigest()
                binaries[identifier] = {"length":length, "sha256":digest.hexdigest(), "chunks":expected}
            buckets[prefix] = binaries
        result["databases"][name] = {"collections":collections, "gridfs":buckets}
    # Full-instance dumps also preserve MongoDB authentication users/roles.
    for name in ("system.users", "system.roles", "system.version"):
        if name in connection.admin.list_collection_names():
            result["authentication"][name] = collection_summary(connection.admin[name])
    return result

def wait_mongo(uri, timeout=120):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        try:
            with MongoClient(uri, serverSelectionTimeoutMS=1000) as connection:
                connection.admin.command("ping")
                return
        except Exception:
            time.sleep(1)
    raise SafetyError("MongoDB readiness timed out")

def verify_fresh_target(connection):
    unexpected = set(connection.list_database_names()) - {"admin", "config", "local"}
    if unexpected or connection.admin.command("usersInfo").get("users"):
        raise SafetyError("Restore target is not empty")
    # MongoDB 7 creates these two collections in an otherwise fresh instance.
    allowed = {"admin":{"system.version"}, "config":{"system.sessions"}}
    for name, expected in allowed.items():
        if set(connection[name].list_collection_names()) - expected:
            raise SafetyError("Restore target contains existing system collections")
    versions = list(connection.admin["system.version"].find())
    if versions != [{"_id":"featureCompatibilityVersion", "version":"7.0"}]:
        raise SafetyError("Restore target has unexpected compatibility metadata")
    if connection.config["system.sessions"].count_documents({}):
        raise SafetyError("Restore target contains existing sessions")

def restore(archive, manifest, *, private=None):
    archive = Path(archive).resolve()
    if not manifest.get("dump_complete") or sha256(archive) != manifest.get("encrypted_sha256"):
        raise SafetyError("Backup completion or SHA-256 verification failed")
    private = private or private_key()
    # Authenticate before provisioning any restore resource.
    with archive.open("rb") as source:
        _decrypt_pass(source, None, private)
    identifier = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S") + secrets.token_hex(4)
    name = "smartged_restore_" + identifier
    volume, network = name + "_data", name + "_net"
    existing_volumes = docker("volume", "ls", "--format", "{{.Name}}").decode().splitlines()
    existing_containers = docker("ps", "-a", "--format", "{{.Names}}").decode().splitlines()
    existing_networks = docker("network", "ls", "--format", "{{.Name}}").decode().splitlines()
    if volume in existing_volumes or name in existing_containers or network in existing_networks:
        raise SafetyError("Fresh restore resource collision; refusing reuse")
    docker("volume", "create", "--label", "org.smartged.managed="+OWNER,
           "--label", "org.smartged.purpose=restore-verification",
           "--label", "org.smartged.retention=preserve", volume)
    create_network(network, {"org.smartged.managed":OWNER,
        "org.smartged.purpose":"restore-verification", "org.smartged.retention":"preserve"})
    port = free_port()
    docker("run", "-d", "--name", name, "--network", network, "--restart=no",
           "--label", "org.smartged.managed="+OWNER,
           "--label", "org.smartged.purpose=restore-verification",
           "--mount", "type=volume,source="+volume+",target=/data/db",
           "--tmpfs", "/data/configdb", "--publish", f"127.0.0.1:{port}:27017", IMAGE,
           "mongod", "--bind_ip_all", "--setParameter", "ttlMonitorEnabled=false",
           timeout=600)
    result = {"container":name, "volume":volume, "network":network,
              "loopback_port":port, "verified":False}
    try:
        uri = f"mongodb://127.0.0.1:{port}/?directConnection=true"
        wait_mongo(uri)
        with MongoClient(uri, serverSelectionTimeoutMS=3000) as connection:
            verify_fresh_target(connection)
            process = subprocess.Popen(["docker", "exec", "-i", name, "mongorestore",
                "--archive", "--gzip", "--oplogReplay", "--stopOnError", "--quiet"],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            timer = process_deadline(process)
            try:
                with archive.open("rb") as source:
                    decrypt(source, process.stdin, private)
                process.stdin.close()
                if process.wait(timeout=900):
                    raise SafetyError("mongorestore failed; isolated resources preserved")
            finally:
                timer.cancel()
                if process.poll() is None:
                    process.kill()
                    process.wait()
            restored = snapshot(connection)
            if restored != manifest["snapshot"]:
                raise SafetyError("Restored collection, index, authentication or GridFS hashes differ")
            result["verified"] = True
            result["snapshot_sha256"] = hashlib.sha256(canonical(restored)).hexdigest()
        return result
    finally:
        # Only the newly generated restore container is stopped; volumes are preserved.
        docker("stop", name, timeout=60)
        exclusive_json(archive.parent / (name + ".json"), result)

def backup(config):
    directory = private_directory(outside_repository(config["backup_root"]) / config["name"])
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + secrets.token_hex(4)
    archive = directory / (timestamp + ".sgbk")
    manifest_path = directory / (timestamp + ".json")
    public_path = BASE / "backup-public.pem"
    public = serialization.load_pem_public_key(public_path.read_bytes())
    container = mongo_container(config)
    with client(config) as connection:
        status = connection.admin.command("replSetGetStatus")
        if status.get("set") != "rs0" or len(status.get("members", [])) != 1 or status.get("myState") != 1:
            raise SafetyError("Backup requires this environment's single-node primary replica set")
        initial = snapshot(connection)
        revision, tree, dirty = source_revision()
        manifest = {"format":1, "source_environment":config["name"],
                    "source_database":config["database"], "created_utc":timestamp,
                    "git_revision":revision, "source_tree_sha256":tree, "dirty":dirty,
                    "dump_complete":False, "verified":False, "snapshot":initial,
                    "mongo_version":connection.server_info()["version"]}
        process = subprocess.Popen(["docker", "exec", container, "mongodump",
            "--config=/run/secrets/backup_tool", "--archive", "--gzip", "--oplog", "--quiet"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        timer = process_deadline(process)
        try:
            with archive.open("xb") as target:
                encrypt(process.stdout, target, public)
            process.stdout.close()
            if process.wait(timeout=900):
                raise SafetyError("mongodump failed; encrypted partial backup preserved")
            final = snapshot(connection)
            if final != initial:
                raise SafetyError("Source changed during verification window; retry in a quiet window")
            manifest.update(dump_complete=True, encrypted_sha256=sha256(archive))
            # No successful backup claim until an independent restore matches every hash.
            manifest["restore"] = restore(archive, manifest)
            manifest["verified"] = manifest["restore"]["verified"]
            exclusive_json(directory / (timestamp + ".sha256.json"),
                           {"archive":archive.name, "sha256":manifest["encrypted_sha256"]})
            return manifest_path, manifest
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
                process.wait()
            exclusive_json(manifest_path, manifest)

def retention_plan(config, now=None):
    """Keep daily/weekly/monthly generations; deletion remains a manual review."""
    directory = outside_repository(config["backup_root"]) / config["name"]
    current = now or time.time()
    cutoff = current - config["retention_days"]*86400
    verified = []
    for path in directory.glob("*.json"):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            archive = path.with_suffix(".sgbk")
            if value.get("format") == 1 and value.get("verified") is True and archive.exists():
                verified.append((path.stat().st_mtime, archive))
        except (ValueError, OSError):
            continue
    verified.sort(reverse=True)
    keep = set()
    policies = (("%Y-%m-%d",config.get("retention_daily",7)),
                ("%G-%V",config.get("retention_weekly",4)),
                ("%Y-%m",config.get("retention_monthly",6)))
    for pattern, count in policies:
        generations = set()
        for modified, archive in verified:
            group = dt.datetime.fromtimestamp(modified,dt.timezone.utc).strftime(pattern)
            if group not in generations and len(generations) < count:
                generations.add(group)
                keep.add(archive)
    if verified:
        keep.add(verified[0][1])
    candidates = [str(archive) for modified,archive in reversed(verified) if modified < cutoff and archive not in keep]
    return {"deletion_enabled":False, "minimum_retention_days":config["retention_days"],
            "daily":config.get("retention_daily",7), "weekly":config.get("retention_weekly",4),
            "monthly":config.get("retention_monthly",6),
            "newest_verified_preserved":str(verified[0][1]) if verified else None,
            "eligible_for_manual_review":candidates}
