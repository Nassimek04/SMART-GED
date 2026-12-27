"""Checks for the synthetic integration harness; never mutates protected resources."""
import gzip
import hashlib
import json
import subprocess
import tarfile
from pymongo import MongoClient
from backup import snapshot
from safety import SafetyError, docker, inspect

def existing_resources():
    containers, protected_runtime, unrelated_runtime = {}, {}, {}
    for identifier in docker("ps","-aq").decode().split():
        value = inspect("container",identifier)
        selected = {"config":value["Config"], "mounts":value["Mounts"],
                    "ports":value["HostConfig"]["PortBindings"]}
        runtime = {key:value["State"].get(key) for key in ("Status","Running","Paused","Restarting","Dead","StartedAt","FinishedAt","OOMKilled","ExitCode")}
        runtime["restart_count"] = value["RestartCount"]
        target = protected_runtime if value["Name"].lower().startswith("/smart") else unrelated_runtime
        target[identifier] = runtime
        containers[identifier] = hashlib.sha256(json.dumps(selected,sort_keys=True).encode()).hexdigest()
    volumes = {}
    for name in docker("volume","ls","--format","{{.Name}}").decode().splitlines():
        value = inspect("volume",name)
        volumes[name] = hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
    databases = {}
    # Known historical, preview and inspection endpoints. Unavailable endpoints are
    # recorded, never started. Read via PyMongo only, never through application startup.
    for port in (27017,27079,27091):
        connection = MongoClient(f"mongodb://127.0.0.1:{port}/?directConnection=true",
                                 serverSelectionTimeoutMS=1000,appname="smartged-readonly-protection-check")
        try:
            connection.admin.command("ping")
        except Exception:
            databases[str(port)] = {"available":False}
        else:
            databases[str(port)] = {"available":True,
                "sha256":hashlib.sha256(json.dumps(snapshot(connection),sort_keys=True).encode()).hexdigest()}
        finally:
            connection.close()
    return {"containers":containers,"volumes":volumes,"databases":databases,"protected_runtime":protected_runtime,"unrelated_runtime":unrelated_runtime}

def compare_existing(before, after):
    for kind in ("containers","volumes"):
        for key, value in before[kind].items():
            if after[kind].get(key) != value:
                raise SafetyError("A pre-existing resource changed during verification; investigate before proceeding")
    for identifier, value in before["protected_runtime"].items():
        if after["protected_runtime"].get(identifier) != value:
            raise SafetyError("A pre-existing SmartGED runtime changed during verification")
    if before["databases"] != after["databases"]:
        raise SafetyError("Protected database availability or content changed during verification")

def scan_image(image, values):
    """Inspect exported file content, including gzip-compressed OCI layer blobs."""
    needles = [value.encode() for value in values if value]
    longest = max(map(len,needles))
    process = subprocess.Popen(["docker","image","save",image],
                               stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    try:
        with tarfile.open(fileobj=process.stdout,mode="r|*") as archive:
            for entry in archive:
                if not entry.isfile():
                    continue
                source = archive.extractfile(entry)
                prefix = source.read(2)
                # A tiny adapter retains the prefix without extracting any archive paths.
                class PrefixReader:
                    def __init__(self, prefix, source):
                        self.prefix,self.source=prefix,source
                    def read(self,size=-1):
                        if size < 0:
                            value,self.prefix=self.prefix,b""
                            return value+self.source.read()
                        value,self.prefix=self.prefix[:size],self.prefix[size:]
                        return value+self.source.read(size-len(value))
                stream = PrefixReader(prefix,source)
                if prefix == b"\x1f\x8b":
                    stream = gzip.GzipFile(fileobj=stream)
                tail = b""
                while block := stream.read(1024*1024):
                    data = tail+block
                    if any(needle in data for needle in needles):
                        raise SafetyError("A secret was found in exported image content")
                    tail = data[-longest:]
        if process.wait(timeout=120):
            raise SafetyError("Image content inspection failed")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
