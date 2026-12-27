"""Streaming authenticated encryption. Plaintext archives are never written to disk."""
import ctypes
import hashlib
import json
import os
import struct
from pathlib import Path
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from safety import RECOVERY, SafetyError, private_directory

MAGIC = b"SMARTGED-BACKUP-1\n"
BLOCK = 1024 * 1024

class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.POINTER(ctypes.c_ubyte))]

def dpapi(data, decrypt=False):
    if os.name != "nt":
        raise SafetyError("Recovery credentials require Windows DPAPI for the current user")
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    crypt = ctypes.windll.crypt32
    if decrypt:
        success = crypt.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
    else:
        success = crypt.CryptProtectData(ctypes.byref(source), "SmartGED recovery", None, None, None, 1, ctypes.byref(target))
    if not success:
        raise SafetyError("DPAPI operation failed for the current Windows identity")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.windll.kernel32.LocalFree(target.data)

def initialize_keys(public_path):
    public_path = Path(public_path)
    if public_path.exists() or RECOVERY.exists():
        raise SafetyError("Recovery key storage exists; refusing key replacement")
    private_directory(RECOVERY)
    private_directory(public_path.parent)
    password = os.urandom(48)
    private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    (RECOVERY / "private.pem").write_bytes(private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password)))
    (RECOVERY / "passphrase.dpapi").write_bytes(dpapi(password))
    public_path.write_bytes(private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))

def private_key():
    password = dpapi((RECOVERY / "passphrase.dpapi").read_bytes(), decrypt=True)
    return serialization.load_pem_private_key((RECOVERY / "private.pem").read_bytes(), password=password)

def oaep():
    return padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()),
                        algorithm=hashes.SHA256(), label=None)

def encrypt(source, target, public):
    key, nonce = os.urandom(32), os.urandom(12)
    header = json.dumps({"algorithm":"RSA3072-OAEP-SHA256+AES256-GCM",
                         "wrapped_key":public.encrypt(key, oaep()).hex(),
                         "nonce":nonce.hex()}, sort_keys=True).encode()
    prefix = MAGIC + struct.pack(">I", len(header)) + header
    cipher = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    cipher.authenticate_additional_data(prefix)
    target.write(prefix)
    while True:
        block = source.read(BLOCK)
        if not block:
            break
        target.write(cipher.update(block))
    target.write(cipher.finalize())
    target.write(cipher.tag)

def _decrypt_pass(source, target, private):
    source.seek(0)
    if source.read(len(MAGIC)) != MAGIC:
        raise SafetyError("Unknown encrypted backup format")
    encoded_size = source.read(4)
    if len(encoded_size) != 4:
        raise SafetyError("Truncated backup")
    size = struct.unpack(">I", encoded_size)[0]
    if not 1 <= size <= 16384:
        raise SafetyError("Invalid encrypted header length")
    header = source.read(size)
    options = json.loads(header)
    if options.get("algorithm") != "RSA3072-OAEP-SHA256+AES256-GCM":
        raise SafetyError("Unsupported encryption algorithm")
    key = private.decrypt(bytes.fromhex(options["wrapped_key"]), oaep())
    start = source.tell()
    source.seek(0, 2)
    end = source.tell()
    if end < start + 16:
        raise SafetyError("Truncated authentication tag")
    source.seek(end-16)
    tag = source.read(16)
    source.seek(start)
    cipher = Cipher(algorithms.AES(key), modes.GCM(bytes.fromhex(options["nonce"]), tag)).decryptor()
    cipher.authenticate_additional_data(MAGIC + encoded_size + header)
    remaining = end - 16 - start
    while remaining:
        block = source.read(min(BLOCK, remaining))
        if not block:
            raise SafetyError("Truncated ciphertext")
        plaintext = cipher.update(block)
        if target is not None:
            target.write(plaintext)
        remaining -= len(block)
    final = cipher.finalize()
    if target is not None:
        target.write(final)

def decrypt(source, target, private):
    # Authenticate the entire file BEFORE sending a single byte to mongorestore.
    _decrypt_pass(source, None, private)
    _decrypt_pass(source, target, private)

def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while block := stream.read(BLOCK):
            digest.update(block)
    return digest.hexdigest()
