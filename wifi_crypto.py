import base64
import hashlib
import hmac
import json
import os
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


def _derive_keys(secret: str):
    """Deriva chaves distintas de 256 bits para AES e HMAC-SHA256 a partir do segredo."""
    aes_key = hashlib.sha256(f"{secret}:aes".encode("utf-8")).digest()
    hmac_key = hashlib.sha256(f"{secret}:hmac".encode("utf-8")).digest()
    return aes_key, hmac_key


def hash_ssid(secret: str, ssid: str) -> str:
    """Gera identificador único determinístico para o SSID sem expô-lo no banco."""
    _, hmac_key = _derive_keys(secret)
    return hmac.new(hmac_key, ssid.encode("utf-8"), hashlib.sha256).hexdigest()


def compute_version(secret: str, plaintext: str) -> str:
    """Gera tag curta de versão que muda somente quando a lista de redes muda."""
    _, hmac_key = _derive_keys(secret)
    return hmac.new(hmac_key, plaintext.encode("utf-8"), hashlib.sha256).hexdigest()[:16]


def encrypt_payload(secret: str, plaintext: str) -> dict:
    """Criptografa texto com AES-256-CBC + PKCS7 e autentica com HMAC-SHA256 sobre IV+ciphertext."""
    aes_key, hmac_key = _derive_keys(secret)
    iv = os.urandom(16)

    padder = padding.PKCS7(128).padder()
    padded = padder.update(plaintext.encode("utf-8")) + padder.finalize()

    cipher = Cipher(algorithms.AES(aes_key), modes.CBC(iv))
    encryptor = cipher.encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()

    mac = hmac.new(hmac_key, iv + ciphertext, hashlib.sha256).hexdigest()
    return {
        "iv": iv.hex(),
        "data": base64.b64encode(ciphertext).decode("ascii"),
        "hmac": mac,
    }


def decrypt_payload(secret: str, iv_hex: str, data_b64: str, mac_hex: str) -> str:
    """Valida HMAC-SHA256 e decifra payload AES-256-CBC."""
    aes_key, hmac_key = _derive_keys(secret)
    iv = bytes.fromhex(iv_hex)
    ciphertext = base64.b64decode(data_b64)

    expected_mac = hmac.new(hmac_key, iv + ciphertext, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_mac, mac_hex):
        raise ValueError("HMAC invalido")

    cipher = Cipher(algorithms.AES(aes_key), modes.CBC(iv))
    decryptor = cipher.decryptor()
    padded = decryptor.update(ciphertext) + decryptor.finalize()

    unpadder = padding.PKCS7(128).unpadder()
    raw = unpadder.update(padded) + unpadder.finalize()
    return raw.decode("utf-8")


def encrypt_json_str(secret: str, obj) -> str:
    """Serializa objeto JSON e retorna envelope cifrado em string."""
    envelope = encrypt_payload(secret, json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
    return json.dumps(envelope, separators=(",", ":"))


def decrypt_json_str(secret: str, envelope_str: str):
    """Decifra envelope JSON cifrado e retorna objeto Python."""
    env = json.loads(envelope_str)
    plaintext = decrypt_payload(secret, env["iv"], env["data"], env["hmac"])
    return json.loads(plaintext)
