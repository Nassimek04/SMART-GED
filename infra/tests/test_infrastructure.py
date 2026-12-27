import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backup
import backup_crypto as crypto
import infrastructure
import runtime_entrypoint
import safety
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import rsa

class EncryptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=3072)

    def archive(self, data):
        result = io.BytesIO()
        crypto.encrypt(io.BytesIO(data), result, self.key.public_key())
        return result.getvalue()

    def test_large_binary_roundtrip_exact(self):
        data = bytes(range(256))*12000 + b"metadata-version-history"
        encoded = self.archive(data)
        self.assertNotIn(data[:4096], encoded)
        restored = io.BytesIO()
        crypto.decrypt(io.BytesIO(encoded), restored, self.key)
        self.assertEqual(restored.getvalue(), data)

    def test_randomized_encryption(self):
        self.assertNotEqual(self.archive(b"same data"), self.archive(b"same data"))

    def test_tampering_rejected_before_any_plaintext_is_released(self):
        encoded = bytearray(self.archive(b"sensitive synthetic fixture"*100000))
        encoded[-20] ^= 1
        target = io.BytesIO()
        with self.assertRaises(InvalidTag):
            crypto.decrypt(io.BytesIO(encoded), target, self.key)
        self.assertEqual(target.getvalue(), b"")

    def test_truncated_tag_rejected(self):
        target = io.BytesIO()
        with self.assertRaises(Exception):
            crypto.decrypt(io.BytesIO(self.archive(b"fixture")[:-7]), target, self.key)
        self.assertEqual(target.getvalue(), b"")

    def test_wrong_recovery_key_rejected_before_output(self):
        wrong = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        target = io.BytesIO()
        with self.assertRaises(ValueError):
            crypto.decrypt(io.BytesIO(self.archive(b"fixture")), target, wrong)
        self.assertEqual(target.getvalue(), b"")

    def test_header_length_is_bounded(self):
        with self.assertRaises(safety.SafetyError):
            crypto.decrypt(io.BytesIO(crypto.MAGIC+b"\xff"*4), io.BytesIO(), self.key)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_dpapi_current_user_roundtrip(self):
        data = os.urandom(48)
        protected = crypto.dpapi(data)
        self.assertNotIn(data, protected)
        self.assertEqual(crypto.dpapi(protected, decrypt=True), data)

class EnvironmentTests(unittest.TestCase):
    def test_fixed_environments_use_independent_storage(self):
        values = [safety.environment(n) for n in ("dev","demo","test_012345abcdef")]
        for key in ("project","volume","database"):
            self.assertEqual(len({v[key] for v in values}), 3)

    def test_historical_names_and_shell_input_are_rejected(self):
        for name in ("smart_ged", "smartged_local_preview", "test", "../dev", "dev; docker", "test_ABCDEF12"):
            with self.subTest(name=name), self.assertRaises(safety.SafetyError):
                safety.environment(name)

    def test_git_checkout_cannot_hold_private_backups(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path/".git").mkdir()
            with self.assertRaises(safety.SafetyError):
                safety.outside_repository(path/"backup")

    def test_original_checkout_cannot_hold_backups(self):
        with self.assertRaises(safety.SafetyError):
            safety.outside_repository(safety.ROOT/"private")

    def test_operation_lock_prevents_overlap(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(safety,"BASE",Path(tmp)):
            (Path(tmp)/"dev").mkdir()
            with safety.operation_lock({"name":"dev"}):
                with self.assertRaises(safety.SafetyError):
                    with safety.operation_lock({"name":"dev"}):
                        pass
            self.assertFalse((Path(tmp)/"dev"/"operation.lock").exists())

    def test_invalid_retention_generation_counts_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(safety,"BASE",Path(tmp)):
            directory=Path(tmp)/"dev"
            directory.mkdir()
            config=safety.environment("dev")
            config.update(secret_dir=str(directory/"secrets"),backup_root=str(Path(tmp)/"backups"),retention_days=35,retention_daily=7,retention_weekly=4,retention_monthly=6,delete_expired=False,groq_enabled=False)
            for value in (0,-1,True,"7",4000):
                config["retention_daily"]=value
                (directory/"config.json").write_text(json.dumps(config))
                with self.assertRaises(safety.SafetyError):
                    safety.load("dev")

    def test_existing_volume_is_never_reinitialized(self):
        config = safety.environment("dev")
        with patch.object(safety,"docker",return_value=(config["volume"]+"\n").encode()) as docker:
            with self.assertRaises(safety.SafetyError):
                safety.volume_init(config)
            self.assertEqual(docker.call_count, 1)

    def test_foreign_volume_labels_refused(self):
        with patch.object(safety,"inspect",return_value={"Labels":{"org.smartged.managed":"other"}}):
            with self.assertRaises(safety.SafetyError):
                safety.validate_volume(safety.environment("dev"))

    def test_stopped_foreign_mongo_owner_is_refused(self):
        config = safety.environment("dev")
        volume = {"Labels":{"org.smartged.managed":safety.OWNER,"org.smartged.environment":"dev"}}
        foreign = {"Config":{"Labels":{"com.docker.compose.project":"legacy"}},"State":{"Running":False}}
        with patch.object(safety,"inspect",side_effect=[volume,foreign]), patch.object(safety,"docker",return_value=b"stopped-source\n"):
            with self.assertRaises(safety.SafetyError):
                safety.validate_volume(config)

    def test_two_running_owners_refused(self):
        config = safety.environment("dev")
        volume = {"Labels":{"org.smartged.managed":safety.OWNER,"org.smartged.environment":"dev"}}
        owner = {"Config":{"Labels":{"com.docker.compose.project":"smartgeddev","com.docker.compose.service":"mongo"}},
                 "State":{"Running":True}}
        with patch.object(safety,"inspect",side_effect=[volume,owner,owner]), patch.object(safety,"docker",return_value=b"one\ntwo\n"):
            with self.assertRaises(safety.SafetyError):
                safety.validate_volume(config)

    def test_foreign_compose_project_is_refused(self):
        with patch.object(infrastructure,"docker",return_value=b"existing"), patch.object(infrastructure,"inspect",return_value={"Config":{"Labels":{}}}):
            with self.assertRaises(safety.SafetyError):
                infrastructure.validate_project(safety.environment("dev"))

class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.directory = Path(self.tmp.name)
        for key,value in {"app_password":"p@ss:/?#", "jwt_secret":"x"*64,"groq_key":""}.items():
            (self.directory/key).write_text(value)
    def tearDown(self):
        self.tmp.cleanup()
    def test_secret_uri_is_encoded_and_database_explicit(self):
        env = {"DATABASE_NAME":"smartged_dev"}
        runtime_entrypoint.configure(env,self.directory)
        self.assertIn("p%40ss%3A%2F%3F%23",env["MONGODB_URL"])
        self.assertIn("authSource=smartged_dev",env["MONGODB_URL"])
        self.assertEqual(env["JWT_SECRET_KEY"],"x"*64)
    def test_original_database_is_refused(self):
        with self.assertRaises(ValueError):
            runtime_entrypoint.configure({"DATABASE_NAME":"smart_ged"},self.directory)
    def test_groq_cannot_be_enabled_without_key(self):
        with self.assertRaises(ValueError):
            runtime_entrypoint.configure({"DATABASE_NAME":"smartged_dev","GROQ_ENABLED":"true"},self.directory)

class NetworkTests(unittest.TestCase):
    def test_subnet_allocation_excludes_docker_and_host_routes(self):
        self.assertEqual(safety.choose_subnet(["10.247.0.0/28","10.247.0.16/28","192.168.0.0/16"]),"10.247.0.32/28")
        with self.assertRaises(safety.SafetyError):
            safety.choose_subnet(["10.0.0.0/8"])
    def test_network_creation_handles_null_ipam_and_excludes_host_route(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(safety,"BASE",Path(tmp)), patch.object(safety,"private_directory"), patch.object(safety,"operation_lock"):
            with patch.object(safety,"docker",side_effect=[b"host\nnone\n",json.dumps([{"IPAM":{"Config":None}},{"IPAM":{"Config":[]}}]).encode(),b"created"]) as docker, patch.object(safety,"run",return_value=b'["0.0.0.0/0","10.247.0.0/28"]'):
                self.assertEqual(safety.create_network("new-test-network",{"org.smartged.managed":safety.OWNER}),"10.247.0.16/28")
                self.assertIn("10.247.0.16/28",docker.call_args.args)

    def test_existing_foreign_network_is_refused(self):
        c=safety.environment("dev")
        with patch.object(safety,"docker",return_value=b"smartgeddev_database\n"), patch.object(safety,"inspect",return_value={"Labels":{}}):
            with self.assertRaises(safety.SafetyError):
                safety.ensure_networks(c)

class RestoreTests(unittest.TestCase):
    def test_streaming_process_has_a_deadline(self):
        event = threading.Event()
        process = MagicMock()
        process.kill.side_effect = event.set
        timer = backup.process_deadline(process, seconds=0.01)
        try:
            self.assertTrue(event.wait(1))
            process.kill.assert_called_once_with()
        finally:
            timer.cancel()

    def test_existing_application_database_refused(self):
        connection = MagicMock()
        connection.list_database_names.return_value = ["local","smartged_dev"]
        with self.assertRaises(safety.SafetyError):
            backup.verify_fresh_target(connection)
    def test_existing_authentication_users_refused(self):
        connection = MagicMock()
        connection.list_database_names.return_value = ["local"]
        connection.admin.command.return_value = {"users":[{"user":"already-here"}]}
        with self.assertRaises(safety.SafetyError):
            backup.verify_fresh_target(connection)
    def test_existing_admin_collection_refused(self):
        connection = MagicMock()
        connection.list_database_names.return_value = ["local"]
        connection.admin.command.return_value = {"users":[]}
        connection.__getitem__.return_value.list_collection_names.return_value = ["system.users"]
        with self.assertRaises(safety.SafetyError):
            backup.verify_fresh_target(connection)
    def test_only_fresh_mongo_bootstrap_collections_accepted(self):
        connection = MagicMock()
        connection.list_database_names.return_value = ["admin","config","local"]
        connection.admin.command.return_value = {"users":[]}
        connection.__getitem__.side_effect = lambda name: getattr(connection,name)
        connection.admin.list_collection_names.return_value = ["system.version"]
        connection.config.list_collection_names.return_value = ["system.sessions"]
        connection.admin.__getitem__.return_value.find.return_value = [{"_id":"featureCompatibilityVersion","version":"7.0"}]
        connection.config.__getitem__.return_value.count_documents.return_value = 0
        backup.verify_fresh_target(connection)
        connection.config.__getitem__.return_value.count_documents.return_value = 1
        with self.assertRaises(safety.SafetyError):
            backup.verify_fresh_target(connection)

    def test_failed_dump_never_provisions_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp)/"partial.sgbk"
            archive.write_bytes(b"incomplete")
            with patch.object(backup,"docker") as docker:
                with self.assertRaises(safety.SafetyError):
                    backup.restore(archive,{"dump_complete":False})
                docker.assert_not_called()
    def test_checksum_mismatch_never_provisions_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp)/"backup.sgbk"
            archive.write_bytes(b"modified")
            with patch.object(backup,"docker") as docker:
                with self.assertRaises(safety.SafetyError):
                    backup.restore(archive,{"dump_complete":True,"encrypted_sha256":"0"*64})
                docker.assert_not_called()
    def test_bad_authentication_tag_never_provisions_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp)/"backup.sgbk"
            archive.write_bytes(b"bad encrypted format")
            manifest = {"dump_complete":True,"encrypted_sha256":crypto.sha256(archive)}
            with patch.object(backup,"docker") as docker:
                with self.assertRaises(safety.SafetyError):
                    backup.restore(archive,manifest,private=object())
                docker.assert_not_called()
    def test_newest_verified_backup_never_retention_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)/"dev"
            directory.mkdir()
            archive = directory/"old.sgbk"
            archive.write_bytes(b"encrypted")
            (directory/"old.json").write_text(json.dumps({"format":1,"verified":True}))
            result = backup.retention_plan({"backup_root":tmp,"name":"dev","retention_days":7},now=10**12)
            self.assertFalse(result["deletion_enabled"])
            self.assertEqual(result["eligible_for_manual_review"],[])
            self.assertEqual(result["newest_verified_preserved"],str(archive.resolve()))

class ComposeTests(unittest.TestCase):
    def test_compose_renders_without_daemon_and_keeps_secrets_out_of_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = dict(safety.environment("dev"), secret_dir=tmp, groq_enabled=False)
            for name in ("root_password","app_password","backup_password","replica_key","jwt_secret","groq_key","backup_tool.yml"):
                (Path(tmp)/name).write_text("synthetic-placeholder")
            with patch.object(safety,"source_revision",return_value=("a"*40,"b"*64,True)):
                result = json.loads(safety.compose(config,"config","--format","json"))
            self.assertEqual(result["name"],"smartgeddev")
            self.assertTrue(result["volumes"]["mongo_data"]["external"])
            self.assertEqual(result["volumes"]["mongo_data"]["name"],"smartged_dev_mongo_data_v1")
            for name,service in result["services"].items():
                for port in service.get("ports",[]):
                    self.assertEqual(port["host_ip"],"127.0.0.1")
                environment = service.get("environment",{})
                self.assertNotIn("JWT_SECRET_KEY",environment)
                self.assertNotIn("GROQ_API_KEY",environment)
                self.assertNotIn("MONGODB_URL",environment)
                self.assertEqual(service["labels"]["org.smartged.managed"],safety.OWNER)
            self.assertIn("@sha256:",result["services"]["mongo"]["image"])
            backend_secrets = {s["source"] for s in result["services"]["backend"]["secrets"]}
            self.assertNotIn("root_password",backend_secrets)
            self.assertNotIn("backup_password",backend_secrets)
            self.assertEqual(result["services"]["backend"]["environment"]["DATABASE_NAME"],"smartged_dev")

if __name__ == "__main__":
    unittest.main()
