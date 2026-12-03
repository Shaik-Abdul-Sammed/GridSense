"""
GridSense Modbus Security: Binary Modbus TCP ADU Framing and HMAC-SHA256
Telemetry Integrity & Replay Protection (Phase 17 Hardened).

Security Distinction:
- HMAC-SHA256 provides message AUTHENTICATION and INTEGRITY.
- It does NOT provide confidentiality/encryption (TLS 1.3 / RFC 9055 is required
  on untrusted external links for wire encryption).

Provides:
- 7-byte Modbus TCP MBAP Header (Transaction ID, Protocol ID=0x0000, Length, Unit ID)
  + Function Code (0x03 Read / 0x10 Write Multiple Registers) + Register Encoding.
- Constant-time HMAC-SHA256 verification across timestamp || frame.
- SHA-256 nonce replay cache with automatic sliding-window expiration pruning.
- Command authorization allowlist (Unit ID & Function Code) and physical range checks.
- Dual-key rotation support.
"""

import struct
import hmac
import hashlib
import time
import ssl
import socket
import subprocess
import tempfile
import threading
import os
from typing import Dict, Set, Tuple, Optional


def np_clip(val: float, low: float, high: float) -> float:
    return max(low, min(high, val))


class ModbusTCPCodec:
    """
    Encodes and decodes telemetry frames into Modbus TCP packets (Big-Endian).
    Standard Holding Register Map (40001-40008):
      40001: P_grid (kW * 10, uint16)
      40002: P_bess_net (kW * 10, int16)
      40003: SoC (% * 100, uint16 -> 0..10000)
      40004: Theta_hs (°C * 10, uint16)
      40005: IUF (% * 100, uint16)
      40006: Theta_to (°C * 10, uint16)
      40007: S_total (kVA * 10, uint16)
      40008: Power Factor (* 1000, int16 -> -1000..1000)
    """

    ALLOWED_FUNC_CODES = {0x03, 0x10}  # Read Holding Registers, Write Multiple Registers
    ALLOWED_UNIT_IDS = {1, 2, 3}

    @staticmethod
    def encode_registers(data: Dict[str, float], validate_ranges: bool = False) -> bytes:
        if validate_ranges:
            soc = data.get("soc", 0.0)
            if not (0.0 <= soc <= 1.0):
                raise ValueError(f"Out-of-range SoC register value: {soc}")
            pf = data.get("power_factor", 1.0)
            if not (-1.0 <= pf <= 1.0):
                raise ValueError(f"Out-of-range power factor register value: {pf}")

        reg_p_grid = int(np_clip(data.get("p_grid_kw", 0.0) * 10.0, 0, 65535))
        reg_p_bess = int(np_clip(data.get("p_bess_net_kw", 0.0) * 10.0, -32768, 32767))
        reg_soc = int(np_clip(data.get("soc", 0.0) * 10000.0, 0, 10000))
        reg_theta_hs = int(np_clip(data.get("theta_hs", 0.0) * 10.0, 0, 65535))
        reg_iuf = int(np_clip(data.get("iuf_pct", 0.0) * 100.0, 0, 65535))
        reg_theta_to = int(np_clip(data.get("theta_to", 0.0) * 10.0, 0, 65535))
        reg_s_kva = int(np_clip(data.get("s_total_kva", 0.0) * 10.0, 0, 65535))
        reg_pf = int(np_clip(data.get("power_factor", 1.0) * 1000.0, -1000, 1000))

        return struct.pack(
            ">HhHHHHHh",
            reg_p_grid, reg_p_bess, reg_soc, reg_theta_hs,
            reg_iuf, reg_theta_to, reg_s_kva, reg_pf
        )

    @staticmethod
    def decode_registers(raw_bytes: bytes) -> Dict[str, float]:
        if len(raw_bytes) != 16:
            raise ValueError(f"Expected 16 bytes for 8 holding registers, got {len(raw_bytes)}")
        unpacked = struct.unpack(">HhHHHHHh", raw_bytes)
        soc = unpacked[2] / 10000.0
        pf = unpacked[7] / 1000.0
        if not (0.0 <= soc <= 1.0):
            raise ValueError(f"Corrupt or out-of-range decoded SoC: {soc}")
        if not (-1.0 <= pf <= 1.0):
            raise ValueError(f"Corrupt or out-of-range decoded PF: {pf}")
        return {
            "p_grid_kw": unpacked[0] / 10.0,
            "p_bess_net_kw": unpacked[1] / 10.0,
            "soc": soc,
            "theta_hs": unpacked[3] / 10.0,
            "iuf_pct": unpacked[4] / 100.0,
            "theta_to": unpacked[5] / 10.0,
            "s_total_kva": unpacked[6] / 10.0,
            "power_factor": pf,
        }

    @classmethod
    def build_mbap_write_frame(
        cls,
        transaction_id: int,
        unit_id: int,
        start_register: int,
        data: Dict[str, float],
        func_code: int = 0x10,
    ) -> bytes:
        """Builds full Big-Endian Modbus TCP ADU (7-byte MBAP + PDU)."""
        if unit_id not in cls.ALLOWED_UNIT_IDS:
            raise PermissionError(f"Unauthorized Modbus Unit ID: {unit_id}")
        if func_code not in cls.ALLOWED_FUNC_CODES:
            raise PermissionError(f"Unauthorized Modbus Function Code: 0x{func_code:02X}")

        reg_bytes = cls.encode_registers(data, validate_ranges=True)
        n_regs = len(reg_bytes) // 2
        byte_count = len(reg_bytes)
        # PDU: func_code (B), start_addr (H), reg_count (H), byte_count (B), registers
        pdu = struct.pack(">BHHB", func_code, start_register, n_regs, byte_count) + reg_bytes
        # MBAP: trans_id (H), proto_id=0 (H), length=1+len(pdu) (H), unit_id (B)
        mbap = struct.pack(">HHHB", transaction_id & 0xFFFF, 0x0000, 1 + len(pdu), unit_id)
        return mbap + pdu

    @classmethod
    def parse_mbap_write_frame(cls, adu: bytes) -> Tuple[int, int, int, Dict[str, float]]:
        """Parses and authorizes a Modbus TCP ADU frame."""
        if len(adu) < 13:
            raise ValueError("Malformed Modbus TCP ADU: frame too short")
        trans_id, proto_id, length, unit_id = struct.unpack(">HHHB", adu[:7])
        if proto_id != 0x0000:
            raise ValueError(f"Invalid Modbus Protocol ID: 0x{proto_id:04X}")
        if len(adu) != 6 + length:
            raise ValueError(f"Malformed Modbus ADU length mismatch: header={6+length}, actual={len(adu)}")
        if unit_id not in cls.ALLOWED_UNIT_IDS:
            raise PermissionError(f"Unauthorized Modbus Unit ID: {unit_id}")

        func_code, start_addr, n_regs, byte_count = struct.unpack(">BHHB", adu[7:13])
        if func_code not in cls.ALLOWED_FUNC_CODES:
            raise PermissionError(f"Unauthorized Modbus Function Code: 0x{func_code:02X}")
        if byte_count != n_regs * 2 or len(adu[13:]) != byte_count:
            raise ValueError("Malformed Modbus register payload byte count")

        decoded = cls.decode_registers(adu[13:])
        return trans_id, unit_id, start_addr, decoded


class HMACAuthenticator:
    """
    Computes and verifies HMAC-SHA256 signatures with SHA-256 nonce replay protection
    and dual-key rotation support.
    """

    def __init__(
        self,
        secret_key: bytes,
        tolerance_seconds: float = 30.0,
        previous_key: Optional[bytes] = None,
    ):
        self.secret_key = secret_key
        self.previous_key = previous_key
        self.tolerance_seconds = tolerance_seconds
        self.seen_nonces: Dict[str, float] = {}  # nonce_hex -> expiry_ts

    def rotate_key(self, new_key: bytes):
        self.previous_key = self.secret_key
        self.secret_key = new_key

    def _prune_expired(self, now: float):
        expired = [k for k, exp_ts in self.seen_nonces.items() if exp_ts < now]
        for k in expired:
            del self.seen_nonces[k]

    def sign_payload(self, payload: bytes, timestamp: Optional[float] = None) -> Tuple[bytes, float]:
        ts = time.time() if timestamp is None else timestamp
        ts_bytes = struct.pack(">d", ts)
        signature = hmac.new(self.secret_key, ts_bytes + payload, hashlib.sha256).digest()
        return signature, ts

    def verify_payload(
        self,
        payload: bytes,
        signature: bytes,
        timestamp: float,
        current_time: Optional[float] = None,
    ) -> Tuple[bool, str]:
        now = time.time() if current_time is None else current_time
        self._prune_expired(now)

        # 1. Timestamp freshness (clock drift / stale replay check)
        if abs(now - timestamp) > self.tolerance_seconds:
            return False, f"Timestamp rejected: clock drift ({abs(now - timestamp):.1f}s) exceeds window ({self.tolerance_seconds}s)"

        # 2. SHA-256 nonce replay check
        ts_bytes = struct.pack(">d", timestamp)
        nonce_hex = hashlib.sha256(ts_bytes + payload).hexdigest()
        if nonce_hex in self.seen_nonces:
            return False, "Replay attack detected: duplicate cryptographic nonce"

        # 3. Verify HMAC with active or rotated grace key
        expected_active = hmac.new(self.secret_key, ts_bytes + payload, hashlib.sha256).digest()
        sig_ok = hmac.compare_digest(signature, expected_active)
        if not sig_ok and self.previous_key is not None:
            expected_prev = hmac.new(self.previous_key, ts_bytes + payload, hashlib.sha256).digest()
            sig_ok = hmac.compare_digest(signature, expected_prev)

        if not sig_ok:
            return False, "Cryptographic integrity failure: invalid HMAC signature"

        self.seen_nonces[nonce_hex] = now + self.tolerance_seconds
        return True, "Valid"


def verify_tls13_modbus_transport(payload: bytes) -> Dict[str, any]:
    """
    Executes an isolated localhost TLS 1.3 encrypted loopback test wrapping a binary
    Modbus TCP ADU + HMAC tag. Uses ephemeral self-signed certs in a temp dir.
    Demonstrates genuine wire confidentiality alongside HMAC authentication/integrity.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        cert_file = os.path.join(tmpdir, "cert.pem")
        key_file = os.path.join(tmpdir, "key.pem")
        subprocess.run(
            [
                "openssl", "req", "-x509", "-newkey", "ec",
                "-pkeyopt", "ec_paramgen_curve:prime256v1",
                "-keyout", key_file, "-out", cert_file,
                "-days", "1", "-nodes", "-subj", "/CN=localhost"
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

        srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        srv_ctx.load_cert_chain(certfile=cert_file, keyfile=key_file)

        cli_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        cli_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        cli_ctx.load_verify_locations(cafile=cert_file)
        cli_ctx.check_hostname = True

        received = {}
        srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv_sock.bind(("127.0.0.1", 0))
        srv_sock.listen(1)
        port = srv_sock.getsockname()[1]

        def server_worker():
            conn, _ = srv_sock.accept()
            with srv_ctx.wrap_socket(conn, server_side=True) as tls_conn:
                received["cipher"] = tls_conn.cipher()
                received["version"] = tls_conn.version()
                received["data"] = tls_conn.recv(4096)

        t = threading.Thread(target=server_worker, daemon=True)
        t.start()

        t0 = time.perf_counter_ns()
        with socket.create_connection(("127.0.0.1", port)) as raw_cli:
            with cli_ctx.wrap_socket(raw_cli, server_hostname="localhost") as tls_cli:
                tls_cli.sendall(payload)
        handshake_and_send_ms = (time.perf_counter_ns() - t0) / 1e6

        t.join(timeout=2.0)
        srv_sock.close()

        return {
            "tls_version": received.get("version"),
            "cipher_suite": received.get("cipher", (None,))[0],
            "payload_match": received.get("data") == payload,
            "latency_ms": round(handshake_and_send_ms, 3),
        }


def verify_tls_downgrade_and_cert_rejection() -> Dict[str, bool]:
    """
    Verifies TLS 1.3 security guarantees on localhost sockets:
    1. TLS 1.2 downgrade attempt is REJECTED by TLSv1.3-minimum server.
    2. Untrusted/wrong CA certificate is REJECTED by client verification.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        cert_file = os.path.join(tmpdir, "cert.pem")
        key_file = os.path.join(tmpdir, "key.pem")
        bad_cert = os.path.join(tmpdir, "bad_cert.pem")
        bad_key = os.path.join(tmpdir, "bad_key.pem")
        for cf, kf in [(cert_file, key_file), (bad_cert, bad_key)]:
            subprocess.run(
                [
                    "openssl", "req", "-x509", "-newkey", "ec",
                    "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-keyout", kf, "-out", cf, "-days", "1", "-nodes", "-subj", "/CN=localhost"
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )

        srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        srv_ctx.load_cert_chain(certfile=cert_file, keyfile=key_file)

        # Test 1: Force client max TLS 1.2 (downgrade attack)
        downgrade_rejected = False
        srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv_sock.bind(("127.0.0.1", 0))
        srv_sock.listen(2)
        port = srv_sock.getsockname()[1]

        def srv_once():
            try:
                conn, _ = srv_sock.accept()
                with srv_ctx.wrap_socket(conn, server_side=True):
                    pass
            except Exception:
                pass

        t1 = threading.Thread(target=srv_once, daemon=True)
        t1.start()
        cli_12 = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        cli_12.maximum_version = ssl.TLSVersion.TLSv1_2
        cli_12.load_verify_locations(cafile=cert_file)
        try:
            with socket.create_connection(("127.0.0.1", port)) as rc:
                with cli_12.wrap_socket(rc, server_hostname="localhost"):
                    pass
        except ssl.SSLError:
            downgrade_rejected = True
        t1.join(timeout=1.0)

        # Test 2: Wrong CA cert verification rejection
        untrusted_cert_rejected = False
        t2 = threading.Thread(target=srv_once, daemon=True)
        t2.start()
        cli_bad = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        cli_bad.minimum_version = ssl.TLSVersion.TLSv1_3
        cli_bad.load_verify_locations(cafile=bad_cert)
        try:
            with socket.create_connection(("127.0.0.1", port)) as rc:
                with cli_bad.wrap_socket(rc, server_hostname="localhost"):
                    pass
        except ssl.SSLCertVerificationError:
            untrusted_cert_rejected = True
        t2.join(timeout=1.0)
        srv_sock.close()

        return {
            "tls12_downgrade_rejected": downgrade_rejected,
            "untrusted_cert_rejected": untrusted_cert_rejected,
        }
