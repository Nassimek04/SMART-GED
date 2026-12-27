"""Shared safety boundaries. No command accepts arbitrary Docker targets or extra flags."""
from __future__ import annotations
import base64
import hashlib
import json
import ipaddress
import os
import re
import secrets
import socket
import subprocess
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
BASE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SmartGED" / "infrastructure-v1"
RECOVERY = Path(os.environ.get("APPDATA", Path.home())) / "SmartGED-recovery-credentials"
BACKUPS = Path.home() / "Documents" / "SmartGED-encrypted-backups"
IMAGE = "mongo:7@sha256:2e7d41a1f44c2298ee549ab9be485f1e09fc80864b39d55b2a738d7bd8651208"
OWNER = "phase-d-v1"

class SafetyError(RuntimeError):
    pass

def run(args, *, env=None, data=None, timeout=180):
    result = subprocess.run([str(x) for x in args], input=data, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env, timeout=timeout, check=False)
    if result.returncode:
        # Tool stderr may contain URIs or database values. Never echo it.
        raise SafetyError(f"{Path(str(args[0])).name} failed (exit {result.returncode}); output withheld")
    return result.stdout

def docker(*args, **kwargs):
    return run(["docker", *args], **kwargs)

def daemon():
    endpoint = os.environ.get("DOCKER_HOST", "")
    if not endpoint:
        context = json.loads(docker("context", "inspect"))[0]
        endpoint = context["Endpoints"]["docker"]["Host"]
    if not endpoint.startswith("npipe://"):
        raise SafetyError("Only the local Windows Docker engine is permitted")
    try:
        docker("info", "--format", "{{.ServerVersion}}", timeout=15)
    except SafetyError:
        raise SafetyError("Local Docker engine is unavailable; no resources were started") from None

def environment(name):
    if name == "dev":
        return dict(name=name, project="smartgeddev", database="smartged_dev",
                    volume="smartged_dev_mongo_data_v1", mongo_port=27117,
                    backend_port=18130, frontend_port=18330)
    if name == "demo":
        return dict(name=name, project="smartgeddemo", database="smartged_demo",
                    volume="smartged_demo_mongo_data_v1", mongo_port=27118,
                    backend_port=18131, frontend_port=18331)
    if re.fullmatch(r"test_[a-z0-9]{8,24}", name):
        return dict(name=name, project="smartged"+name, database="smartged_"+name,
                    volume="smartged_"+name+"_mongo_data_v1")
    raise SafetyError("Environment must be dev, demo, or test_<8-24 lowercase letters/digits>")

def private_directory(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        sid = run(["whoami", "/user", "/fo", "csv", "/nh"]).decode().strip().split(",")[-1].strip('"')
        run(["icacls", str(path), "/inheritance:r", "/grant:r",
             f"*{sid}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"])
    else:
        path.chmod(0o700)
    return path

def exclusive_json(path, value):
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")

def free_port():
    with socket.socket() as connection:
        connection.bind(("127.0.0.1", 0))
        port = connection.getsockname()[1]
    return port if port >= 30000 else free_port()

def outside_repository(path):
    path = Path(path).resolve()
    if path == ROOT or ROOT in path.parents:
        raise SafetyError("Private storage must be outside the repository")
    # Protect every Git worktree/repository, not just the current one.
    if any((parent / ".git").exists() for parent in [path, *path.parents]):
        raise SafetyError("Private storage cannot be inside a Git checkout")
    return path

def prepare(name):
    config = environment(name)
    directory = BASE / name
    if directory.exists():
        raise SafetyError("Environment configuration already exists; refusing overwrite")
    private_directory(directory)
    secret_dir = private_directory(directory / "secrets")
    if name.startswith("test_"):
        ports = set()
        while len(ports) < 3:
            ports.add(free_port())
        config.update(zip(["mongo_port", "backend_port", "frontend_port"], sorted(ports)))
    for key, value in {
        "root_password": secrets.token_urlsafe(48),
        "app_password": secrets.token_urlsafe(48),
        "backup_password": secrets.token_urlsafe(48),
        "replica_key": base64.b64encode(os.urandom(756)).decode("ascii"),
        "jwt_secret": secrets.token_urlsafe(64),
        "groq_key": "",
    }.items():
        (secret_dir / key).write_text(value, encoding="utf-8")
    config.update(secret_dir=str(secret_dir), backup_root=str(outside_repository(BACKUPS)),
                  groq_enabled=False, retention_days=35, retention_daily=7, retention_weekly=4, retention_monthly=6, delete_expired=False)
    # mongodump reads the URI from a mounted configuration, never a process argument.
    uri = uri_for(config, role="backup", internal=True)
    (secret_dir / "backup_tool.yml").write_text("uri: " + json.dumps(uri) + "\n", encoding="utf-8")
    exclusive_json(directory / "config.json", config)
    return config

def load(name):
    expected = environment(name)
    config = json.loads((BASE / name / "config.json").read_text(encoding="utf-8"))
    for key, value in expected.items():
        if config.get(key) != value:
            raise SafetyError("Environment identity does not match the fixed allowlist")
    for key in ("mongo_port", "backend_port", "frontend_port"):
        if type(config.get(key)) is not int or not 1024 <= config[key] <= 65535:
            raise SafetyError("Invalid port")
    if name.startswith("test_") and any(config[k] < 30000 for k in ("mongo_port", "backend_port", "frontend_port")):
        raise SafetyError("Test environments require isolated high loopback ports")
    if len({config[k] for k in ("mongo_port", "backend_port", "frontend_port")}) != 3:
        raise SafetyError("Environment ports overlap")
    if config.get("secret_dir") != str(BASE / name / "secrets"):
        raise SafetyError("Secret directory does not match environment")
    outside_repository(config["backup_root"])
    if type(config.get("retention_days")) is not int or not 7 <= config["retention_days"] <= 3650:
        raise SafetyError("Retention must be 7-3650 days")
    for key in ("retention_daily", "retention_weekly", "retention_monthly"):
        if type(config.get(key)) is not int or not 1 <= config[key] <= 3650:
            raise SafetyError("Retention generation counts must be integers from 1 to 3650")
    if config.get("delete_expired") is not False:
        raise SafetyError("Automatic deletion is disabled; only retention plans are supported")
    if name.startswith("test_") and config.get("groq_enabled"):
        raise SafetyError("Groq is forbidden in automated test environments")
    return config

def secret(config, name):
    return (Path(config["secret_dir"]) / name).read_text(encoding="utf-8").strip()

def uri_for(config, role="application", internal=False, port=None):
    if role not in ("application", "backup", "administrator"):
        raise SafetyError("Unknown identity")
    key = {"application":"app_password", "backup":"backup_password", "administrator":"root_password"}[role]
    database = config["database"] if role == "application" else "admin"
    host = "127.0.0.1"
    selected_port = port or config["mongo_port"]
    if internal:
        host, selected_port = "127.0.0.1", 27017
    return f"mongodb://{role}:{quote(secret(config, key), safe='')}@{host}:{selected_port}/?authSource={database}&directConnection=true"

def source_revision():
    revision = run(["git", "-C", ROOT, "rev-parse", "HEAD"]).decode().strip()
    names = run(["git", "-C", ROOT, "ls-files", "--cached", "--others", "--exclude-standard", "-z"]).decode().split("\0")
    digest = hashlib.sha256()
    for name in sorted(set(filter(None, names))):
        path = ROOT / name
        if path.is_file():
            digest.update(name.encode() + b"\0" + path.read_bytes() + b"\0")
    tree = digest.hexdigest()
    dirty = bool(run(["git", "-C", ROOT, "status", "--porcelain"]).strip())
    return revision, tree, dirty

def compose(config, *args, timeout=900):
    revision, tree, dirty = source_revision()
    env = {k:v for k,v in os.environ.items() if not k.startswith(("SMARTGED_", "COMPOSE_"))}
    env.update({
        "SMARTGED_PROJECT":config["project"], "SMARTGED_ENVIRONMENT":config["name"],
        "SMARTGED_DATABASE":config["database"], "SMARTGED_VOLUME":config["volume"],
        "SMARTGED_SECRET_DIR":Path(config["secret_dir"]).as_posix(),
        "SMARTGED_MONGO_PORT":str(config["mongo_port"]),
        "SMARTGED_BACKEND_PORT":str(config["backend_port"]),
        "SMARTGED_FRONTEND_PORT":str(config["frontend_port"]),
        "SMARTGED_GROQ_ENABLED":str(config["groq_enabled"]).lower(),
        "SMARTGED_NLP_PROVIDER":"groq" if config["groq_enabled"] else "deterministic",
        "SMARTGED_REVISION":revision, "SMARTGED_TREE_SHA":tree,
        "SMARTGED_DIRTY":str(dirty).lower(),
        "SMARTGED_IMAGE_TAG":revision[:12]+"-"+tree[:12],
    })
    return run(["docker", "compose", "--env-file", os.devnull, "-p", config["project"],
                "-f", ROOT / "infra" / "compose.yml", *args], env=env, timeout=timeout)

def inspect(kind, name):
    return json.loads(docker(kind, "inspect", name))[0]

def volume_init(config):
    # Inspect all names first. Never silently adopt an existing volume.
    names = docker("volume", "ls", "--format", "{{.Name}}").decode().splitlines()
    if config["volume"] in names:
        raise SafetyError("Volume already exists; use ownership checks, never reinitialize")
    docker("volume", "create", "--label", f"org.smartged.managed={OWNER}",
           "--label", f"org.smartged.environment={config['name']}",
           "--label", "org.smartged.retention=preserve", config["volume"])

def validate_volume(config):
    volume = inspect("volume", config["volume"])
    labels = volume.get("Labels") or {}
    if labels.get("org.smartged.managed") != OWNER or labels.get("org.smartged.environment") != config["name"]:
        raise SafetyError("Volume ownership mismatch")
    containers = docker("ps", "-aq", "--filter", "volume="+config["volume"]).decode().split()
    owners = []
    for identifier in containers:
        value = inspect("container", identifier)
        labels = value["Config"].get("Labels") or {}
        if labels.get("com.docker.compose.project") != config["project"] or labels.get("com.docker.compose.service") != "mongo":
            raise SafetyError("Volume mounted by an unexpected container, including a stopped one")
        if value["State"]["Running"]:
            owners.append(identifier)
    if len(owners) > 1:
        raise SafetyError("Multiple running MongoDB owners")
    return owners

def mongo_container(config):
    validate_volume(config)
    identifiers = compose(config, "ps", "-q", "mongo").decode().split()
    if len(identifiers) != 1:
        raise SafetyError("Expected one MongoDB container")
    return identifiers[0]

@contextmanager
def operation_lock(config):
    path = BASE / config["name"] / "operation.lock"
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise SafetyError("Another operation is active; investigate stale locks manually") from None
    os.write(descriptor, str(os.getpid()).encode())
    os.close(descriptor)
    try:
        yield
    finally:
        path.unlink()  # Only this invocation's own lock, never project data.


def choose_subnet(occupied):
    excluded = [ipaddress.ip_network(value, strict=False) for value in occupied]
    for candidate in ipaddress.ip_network("10.247.0.0/16").subnets(new_prefix=28):
        if not any(network.version == 4 and candidate.overlaps(network) for network in excluded):
            return str(candidate)
    raise SafetyError("No isolated subnet available in the reserved pool; review network capacity")


def create_network(name, labels):
    # Serialize allocation across manual backups, scheduled backups and setup.
    private_directory(BASE / "network-allocation")
    with operation_lock({"name":"network-allocation"}):
        names = docker("network", "ls", "--format", "{{.Name}}").decode().splitlines()
        if name in names:
            raise SafetyError("Network already exists; refusing replacement")
        occupied = []
        if names:
            networks = json.loads(docker("network", "inspect", *names))
            occupied.extend(entry["Subnet"] for network in networks
                            for entry in (network.get("IPAM", {}).get("Config") or []) if "Subnet" in entry)
        # Avoid current Windows LAN/VPN/WSL routes, ignoring the default route.
        routes = json.loads(run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            "ConvertTo-Json -InputObject @(Get-NetRoute -AddressFamily IPv4 | Select-Object -ExpandProperty DestinationPrefix)"]).decode("utf-8-sig"))
        occupied.extend(route for route in routes if route != "0.0.0.0/0")
        subnet = choose_subnet(occupied)
        arguments = ["network", "create", "--subnet", subnet]
        for key, value in labels.items():
            arguments.extend(["--label", key+"="+value])
        docker(*arguments, name)
        return subnet


def ensure_networks(config):
    names = docker("network", "ls", "--format", "{{.Name}}").decode().splitlines()
    for role in ("database", "web"):
        name = config["project"] + "_" + role
        if name in names:
            labels = inspect("network", name).get("Labels") or {}
            managed = labels.get("org.smartged.managed") == OWNER and labels.get("org.smartged.environment") == config["name"]
            previously_created = labels.get("com.docker.compose.project") == config["project"] and labels.get("com.docker.compose.network") == role
            if not (managed or previously_created):
                raise SafetyError("Network ownership mismatch")
        else:
            create_network(name, {"org.smartged.managed":OWNER,
                "org.smartged.environment":config["name"], "org.smartged.retention":"preserve"})
