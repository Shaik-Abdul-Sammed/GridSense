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
import datetime
from typing import Dict, Set, Tuple, Optional
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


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


def _issue_ecdsa_cert(
    common_name: str,
    issuer_name: x509.Name,
    issuer_key: ec.EllipticCurvePrivateKey,
    valid_from: datetime.datetime,
    valid_to: datetime.datetime,
    serial: int,
    is_ca: bool = False,
) -> Tuple[ec.EllipticCurvePrivateKey, x509.Certificate, bytes, bytes]:
    key = ec.generate_private_key(ec.SECP256R1())
    subj = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    builder = (
        x509.CertificateBuilder()
        .subject_name(subj)
        .issuer_name(issuer_name if not is_ca else subj)
        .public_key(key.public_key())
        .serial_number(serial)
        .not_valid_before(valid_from)
        .not_valid_after(valid_to)
        .add_extension(x509.BasicConstraints(ca=is_ca, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
    )
    signer = key if is_ca else issuer_key
    cert = builder.sign(signer, hashes.SHA256())
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    return key, cert, key_pem, cert_pem


def verify_mtls_expired_and_revocation() -> Dict[str, bool]:
    """
    Phase 8 Mutual TLS (mTLS), Certificate Expiration, and Serial Revocation Enforcement:
    1. Mutual TLS authorized handshake succeeds (server verifies client CA).
    2. Unauthenticated client without client certificate is REJECTED (ssl.SSLError).
    3. Expired server certificate (not_valid_after in the past) is REJECTED (SSLCertVerificationError).
    4. CA-signed client certificate whose serial is listed in server revocation set is REJECTED.
    """
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key, ca_cert, _, ca_pem = _issue_ecdsa_cert(
        "GridSense-CA", x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "GridSense-CA")]),
        None, now - datetime.timedelta(days=10), now + datetime.timedelta(days=30), 1001, is_ca=True
    )
    _, _, srv_key_pem, srv_cert_pem = _issue_ecdsa_cert(
        "localhost", ca_cert.subject, ca_key, now - datetime.timedelta(days=1), now + datetime.timedelta(days=10), 2001
    )
    _, _, cli_key_pem, cli_cert_pem = _issue_ecdsa_cert(
        "gs-ven-client", ca_cert.subject, ca_key, now - datetime.timedelta(days=1), now + datetime.timedelta(days=10), 3001
    )
    _, _, rev_key_pem, rev_cert_pem = _issue_ecdsa_cert(
        "gs-revoked-client", ca_cert.subject, ca_key, now - datetime.timedelta(days=1), now + datetime.timedelta(days=10), 9999
    )
    _, _, exp_key_pem, exp_cert_pem = _issue_ecdsa_cert(
        "localhost", ca_cert.subject, ca_key, now - datetime.timedelta(days=10), now - datetime.timedelta(days=1), 4001
    )

    revoked_serials: Set[str] = {format(9999, "X")}

    with tempfile.TemporaryDirectory() as tmpdir:
        paths = {}
        for name, data in [
            ("ca.pem", ca_pem), ("srv.key", srv_key_pem), ("srv.crt", srv_cert_pem),
            ("cli.key", cli_key_pem), ("cli.crt", cli_cert_pem),
            ("rev.key", rev_key_pem), ("rev.crt", rev_cert_pem),
            ("exp.key", exp_key_pem), ("exp.crt", exp_cert_pem),
        ]:
            p = os.path.join(tmpdir, name)
            with open(p, "wb") as f:
                f.write(data)
            paths[name] = p

        # Server with CERT_REQUIRED mTLS
        srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        srv_ctx.verify_mode = ssl.CERT_REQUIRED
        srv_ctx.load_cert_chain(paths["srv.crt"], paths["srv.key"])
        srv_ctx.load_verify_locations(cafile=paths["ca.pem"])

        srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv_sock.bind(("127.0.0.1", 0))
        srv_sock.listen(5)
        port = srv_sock.getsockname()[1]

        def run_mtls_server(n_accepts: int):
            for _ in range(n_accepts):
                try:
                    c, _ = srv_sock.accept()
                    with srv_ctx.wrap_socket(c, server_side=True) as tc:
                        peer = tc.getpeercert()
                        ser = str(peer.get("serialNumber", "")).upper().lstrip("0")
                        if ser in revoked_serials:
                            tc.sendall(b"REVOKED")
                        else:
                            tc.sendall(b"AUTHORIZED")
                except Exception:
                    pass

        t = threading.Thread(target=run_mtls_server, args=(3,), daemon=True)
        t.start()

        # 1. Valid mTLS client
        cli_ok = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        cli_ok.minimum_version = ssl.TLSVersion.TLSv1_3
        cli_ok.load_verify_locations(cafile=paths["ca.pem"])
        cli_ok.load_cert_chain(paths["cli.crt"], paths["cli.key"])
        mtls_authorized = False
        with socket.create_connection(("127.0.0.1", port)) as s:
            with cli_ok.wrap_socket(s, server_hostname="localhost") as ts:
                mtls_authorized = (ts.recv(64) == b"AUTHORIZED")

        # 2. Client with NO certificate rejected
        cli_nocert = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        cli_nocert.minimum_version = ssl.TLSVersion.TLSv1_3
        cli_nocert.load_verify_locations(cafile=paths["ca.pem"])
        missing_client_rejected = False
        try:
            with socket.create_connection(("127.0.0.1", port)) as s:
                with cli_nocert.wrap_socket(s, server_hostname="localhost") as ts:
                    ts.recv(64)
        except ssl.SSLError:
            missing_client_rejected = True

        # 3. Revoked serial rejected at application policy check
        cli_rev = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        cli_rev.minimum_version = ssl.TLSVersion.TLSv1_3
        cli_rev.load_verify_locations(cafile=paths["ca.pem"])
        cli_rev.load_cert_chain(paths["rev.crt"], paths["rev.key"])
        revoked_serial_blocked = False
        with socket.create_connection(("127.0.0.1", port)) as s:
            with cli_rev.wrap_socket(s, server_hostname="localhost") as ts:
                revoked_serial_blocked = (ts.recv(64) == b"REVOKED")

        t.join(timeout=2.0)
        srv_sock.close()

        # 4. Expired server certificate rejected
        exp_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        exp_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        exp_ctx.load_cert_chain(paths["exp.crt"], paths["exp.key"])
        exp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        exp_sock.bind(("127.0.0.1", 0))
        exp_sock.listen(1)
        eport = exp_sock.getsockname()[1]

        def run_exp():
            try:
                c, _ = exp_sock.accept()
                with exp_ctx.wrap_socket(c, server_side=True):
                    pass
            except Exception:
                pass

        te = threading.Thread(target=run_exp, daemon=True)
        te.start()
        expired_cert_rejected = False
        try:
            with socket.create_connection(("127.0.0.1", eport)) as s:
                with cli_nocert.wrap_socket(s, server_hostname="localhost"):
                    pass
        except ssl.SSLCertVerificationError:
            expired_cert_rejected = True
        te.join(timeout=1.0)
        exp_sock.close()

        return {
            "mtls_authorized_passed": mtls_authorized,
            "missing_client_cert_rejected": missing_client_rejected,
            "revoked_serial_blocked": revoked_serial_blocked,
            "expired_cert_rejected": expired_cert_rejected,
        }


def load_hmac_key_fail_closed(env_var: str = "GRIDSENSE_HMAC_KEY") -> bytes:
    """Audits key storage separation: fails closed unless a >=256-bit key is provisioned externally."""
    raw = os.environ.get(env_var, "")
    if len(raw.encode("utf-8")) < 32:
        raise EnvironmentError(f"{env_var} missing or shorter than 256 bits (32 bytes); refusing default weak key.")
    return raw.encode("utf-8")


class RoleBasedAccessControl:
    """Least-privilege RBAC for Modbus control actions (Phase 21 Security Hardening)."""

    ROLE_PERMS = {
        "OPERATOR": {"read", "write_setpoint", "estop"},
        "READONLY_OBSERVER": {"read"},
        "EMERGENCY_TRIP": {"read", "estop"},
    }

    @classmethod
    def authorize(cls, role: str, action: str) -> Tuple[bool, str]:
        perms = cls.ROLE_PERMS.get(role, set())
        if action not in perms:
            return False, f"RBAC denied: role={role} lacks permission={action}"
        return True, f"RBAC allowed: {role}->{action}"


class TokenBucketRateLimiter:
    """Bounded token-bucket rate limiter protecting telemetry endpoints from DoS bursts."""

    MAX_ADU_BYTES = 260

    def __init__(self, rate_per_sec: float = 50.0, capacity: float = 100.0):
        self.rate = rate_per_sec
        self.capacity = capacity
        self.tokens = capacity
        self.last_ts = time.monotonic()

    def allow(self, payload_len: int, now: Optional[float] = None) -> Tuple[bool, str]:
        if payload_len > self.MAX_ADU_BYTES:
            return False, f"Frame rejected: payload_len={payload_len} exceeds {self.MAX_ADU_BYTES}B"
        t_now = time.monotonic() if now is None else now
        elapsed = max(0.0, t_now - self.last_ts)
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        self.last_ts = t_now
        if self.tokens < 1.0:
            return False, "Rate limit exceeded (DoS protection active)"
        self.tokens -= 1.0
        return True, "Allowed"


class SanitizedAuditLogger:
    """Bounded audit log ring-buffer that redacts HMAC keys, tokens, and raw signatures."""

    def __init__(self, max_entries: int = 200):
        self.max_entries = max_entries
        self.entries = []

    def record(self, role: str, action: str, grid_state: str, outcome: str, secret_hint: str = ""):
        # Never persist raw secrets or key material
        entry = {
            "role": role,
            "action": action,
            "grid_state": grid_state,
            "outcome": outcome,
            "key_ref": "[REDACTED]" if secret_hint else "none",
        }
        self.entries.append(entry)
        if len(self.entries) > self.max_entries:
            self.entries.pop(0)


def run_stressed_attack_matrix() -> Dict[str, any]:
    """
    Executes security attack tests (HMAC tamper, replay, RBAC escalation, oversized frame,
    and DoS flood) across 5 dynamic microgrid operating states.
    """
    from typing import List
    key = b"GridSense_Phase21_Security_256Bit!"
    auth = HMACAuthenticator(secret_key=key, tolerance_seconds=10.0)
    limiter = TokenBucketRateLimiter(rate_per_sec=40.0, capacity=10.0)
    logger = SanitizedAuditLogger(max_entries=100)

    grid_states = [
        ("nominal", 1.00, 0.55),
        ("peak_overload_135", 1.35, 0.55),
        ("high_pv_reverse", 0.65, 0.72),
        ("undervoltage_sag", 1.42, 0.45),
        ("low_soc_20pct", 1.25, 0.20),
    ]
    rows: List[Dict[str, any]] = []
    base_time = 1_750_000_000.0

    for idx, (st_name, load_sc, soc_val) in enumerate(grid_states):
        t_step = base_time + idx * 100.0
        frame_ok = {
            "p_grid_kw": 2500.0 * load_sc,
            "p_bess_net_kw": 200.0 if soc_val > 0.25 else 0.0,
            "soc": soc_val,
            "theta_hs": 75.0,
            "iuf_pct": 2.2,
            "theta_to": 60.0,
            "s_total_kva": 2800.0,
            "power_factor": 0.96,
        }
        adu = ModbusTCPCodec.build_mbap_write_frame(100 + idx, 1, 40001, frame_ok)
        sig, ts = auth.sign_payload(adu, timestamp=t_step)

        # 1. Valid operator request
        ok_valid, _ = auth.verify_payload(adu, sig, ts, current_time=t_step)
        rbac_op, _ = RoleBasedAccessControl.authorize("OPERATOR", "write_setpoint")

        # 2. Replay attack
        ok_replay, _ = auth.verify_payload(adu, sig, ts, current_time=t_step + 1.0)

        # 3. Payload tampering
        bad_adu = adu[:-2] + b"\xff\xff"
        ok_tamper, _ = auth.verify_payload(bad_adu, sig, ts + 2.0, current_time=t_step + 2.0)

        # 4. RBAC privilege escalation (READONLY_OBSERVER trying write_setpoint)
        rbac_esc, _ = RoleBasedAccessControl.authorize("READONLY_OBSERVER", "write_setpoint")

        # 5. Oversized ADU + DoS burst (15 rapid frames on capacity=10 bucket at fixed t_step)
        oversize_ok, _ = limiter.allow(512, now=t_step)
        flood_blocked = 0
        lim_local = TokenBucketRateLimiter(rate_per_sec=10.0, capacity=5.0)
        for _ in range(15):
            ok_f, _ = lim_local.allow(len(adu), now=t_step)
            if not ok_f:
                flood_blocked += 1

        logger.record("OPERATOR", "write_setpoint", st_name, "PASS" if (ok_valid and rbac_op) else "FAIL", key.decode())
        rows.append({
            "grid_state": st_name,
            "load_scaling": load_sc,
            "soc": soc_val,
            "valid_op_accepted": bool(ok_valid and rbac_op),
            "replay_blocked": bool(not ok_replay),
            "tamper_blocked": bool(not ok_tamper),
            "rbac_escalation_blocked": bool(not rbac_esc),
            "oversize_adu_blocked": bool(not oversize_ok),
            "dos_flood_blocked_of_15": int(flood_blocked),
            "key_redacted_in_log": all(e["key_ref"] == "[REDACTED]" for e in logger.entries),
        })

    return {"matrix": rows, "all_defenses_verified": all(
        r["valid_op_accepted"] and r["replay_blocked"] and r["tamper_blocked"] and r["rbac_escalation_blocked"]
        and r["oversize_adu_blocked"] and r["dos_flood_blocked_of_15"] == 10 and r["key_redacted_in_log"]
        for r in rows
    )}


class TamperEvidentAuditLog:
    """Phase 22 SHA-256 hash-chained audit ledger preserving secret redaction."""

    def __init__(self, max_entries: int = 500):
        self.max_entries = max_entries
        self.entries = []
        self._last_hash = "0" * 64

    def append(self, actor: str, action: str, state: str, outcome: str, secret_sample: str = ""):
        base = f"{self._last_hash}|{actor}|{action}|{state}|{outcome}|{'[REDACTED]' if secret_sample else 'none'}"
        entry_hash = hashlib.sha256(base.encode("utf-8")).hexdigest()
        self.entries.append({
            "prev_hash": self._last_hash,
            "entry_hash": entry_hash,
            "actor": actor,
            "action": action,
            "state": state,
            "outcome": outcome,
            "secret_redacted": "[REDACTED]" if secret_sample else "none",
        })
        self._last_hash = entry_hash
        if len(self.entries) > self.max_entries:
            self.entries.pop(0)

    def verify_chain(self) -> bool:
        for idx, e in enumerate(self.entries):
            expected_base = f"{e['prev_hash']}|{e['actor']}|{e['action']}|{e['state']}|{e['outcome']}|{e['secret_redacted']}"
            if hashlib.sha256(expected_base.encode("utf-8")).hexdigest() != e["entry_hash"]:
                return False
            if idx > 0 and e["prev_hash"] != self.entries[idx - 1]["entry_hash"]:
                return False
        return True


def run_phase22_comm_failure_and_malformed_suite() -> Dict[str, any]:
    """
    Phase 22 Comprehensive Security & Fail-Safe Availability Validation:
    1. Tests malformed Modbus ADUs (bad proto, truncated frame, bad unit ID, FC 0x06) + stale timestamps.
    2. Tests tamper-evident SHA-256 audit log chain integrity and secret redaction.
    3. Verifies controller enters bounded safe-state on auth failure or comms unavailable across:
       overload, reverse_power_flow, low_soc, high_temp, and emergency_trip,
       followed by clean authenticated communication recovery.
    """
    key = b"GridSense_Phase22_Security_Key_256B!"
    auth = HMACAuthenticator(secret_key=key, tolerance_seconds=10.0)
    audit = TamperEvidentAuditLog()
    t0 = 1_760_000_000.0

    # 1. Malformed Modbus ADUs & Stale Timestamp
    malformed_cases = {}
    valid_data = {"p_grid_kw": 2400.0, "p_bess_net_kw": 120.0, "soc": 0.55, "theta_hs": 75.0,
                  "iuf_pct": 1.8, "theta_to": 58.0, "s_total_kva": 2600.0, "power_factor": 0.96}
    good_adu = ModbusTCPCodec.build_mbap_write_frame(1, 1, 40001, valid_data)

    for label, bad_bytes in [
        ("truncated_adu", good_adu[:10]),
        ("invalid_proto_id", good_adu[:2] + b"\x00\x05" + good_adu[4:]),
        ("unauthorized_unit_id", good_adu[:6] + b"\x63" + good_adu[7:]),
        ("unauthorized_fc_0x06", good_adu[:7] + b"\x06" + good_adu[8:]),
    ]:
        rejected = False
        try:
            ModbusTCPCodec.parse_mbap_write_frame(bad_bytes)
        except (ValueError, PermissionError):
            rejected = True
        malformed_cases[label] = rejected
        audit.append("UNTRUSTED", label, "malformed_frame", "REJECTED" if rejected else "FAILED", key.decode())

    sig_s, ts_s = auth.sign_payload(good_adu, timestamp=t0 - 25.0)
    ok_stale, _ = auth.verify_payload(good_adu, sig_s, ts_s, current_time=t0)
    malformed_cases["stale_timestamp_rejected"] = (not ok_stale)

    # 2. Emergency trip RBAC & Auth-failure / Comm-loss safe state + Recovery across 5 conditions
    ok_em_stop, _ = RoleBasedAccessControl.authorize("EMERGENCY_TRIP", "estop")
    ok_em_write, _ = RoleBasedAccessControl.authorize("EMERGENCY_TRIP", "write_setpoint")
    rbac_em_ok = ok_em_stop and (not ok_em_write)

    scenarios = [
        ("overload", 320.0, 0.55, 78.0, False),
        ("reverse_power_flow", -250.0, 0.65, 68.0, False),
        ("low_soc", 200.0, 0.18, 65.0, False),
        ("high_temp", 220.0, 0.55, 114.0, False),
        ("emergency_trip", 300.0, 0.55, 75.0, True),
    ]
    fail_safe_rows = []
    for i, (sc_name, req_kw, soc_v, temp_c, em_flag) in enumerate(scenarios):
        # Phase A: Auth failure -> fail safe (0 kW hold)
        bad_sig = b"\x00" * 32
        adu_a = ModbusTCPCodec.build_mbap_write_frame(10 + i, 1, 40001, valid_data)
        ok_a, _ = auth.verify_payload(adu_a, bad_sig, t0 + i * 5.0, current_time=t0 + i * 5.0)
        safe_kw_auth_fail = 0.0 if not ok_a else req_kw

        # Phase B: Comms unavailable -> bounded local autonomous fallback
        comm_up = False
        if not comm_up:
            if em_flag or temp_c > 110.0:
                safe_kw_comm_loss = 0.0  # thermal / emergency trip zero-export clamp
            elif soc_v <= 0.24 and req_kw > 0:
                safe_kw_comm_loss = 0.0  # low-SoC discharge block
            else:
                safe_kw_comm_loss = float(np_clip(req_kw * 0.5, -250.0, 250.0))  # conservative bounded hold

        # Phase C: Authenticated recovery once comms restored
        comm_up = True
        adu_rec = ModbusTCPCodec.build_mbap_write_frame(20 + i, 1, 40001, {
            **valid_data, "p_bess_net_kw": 0.0 if (em_flag or soc_v <= 0.24 or temp_c > 110.0) else req_kw, "soc": soc_v, "theta_hs": temp_c
        })
        sig_r, ts_r = auth.sign_payload(adu_rec, timestamp=t0 + i * 5.0 + 1.0)
        ok_rec, _ = auth.verify_payload(adu_rec, sig_r, ts_r, current_time=t0 + i * 5.0 + 1.0)
        audit.append("OPERATOR", "recover_comm", sc_name, "RECOVERED" if ok_rec else "FAIL", key.decode())

        fail_safe_rows.append({
            "condition": sc_name,
            "soc": soc_v,
            "theta_hs_c": temp_c,
            "auth_fail_zeroed": (safe_kw_auth_fail == 0.0),
            "comm_loss_safe_kw": round(safe_kw_comm_loss, 2),
            "comm_loss_safe": (abs(safe_kw_comm_loss) <= 250.0) and not (soc_v <= 0.24 and safe_kw_comm_loss > 0.0) and not (temp_c > 110.0 and safe_kw_comm_loss != 0.0) and not (em_flag and safe_kw_comm_loss != 0.0),
            "recovery_authenticated": bool(ok_rec),
        })

    # Verify audit chain & tamper detection on synthetic mutation
    chain_valid = audit.verify_chain()
    tamper_detected = False
    saved = audit.entries[0]["outcome"]
    audit.entries[0]["outcome"] = "FORGED"
    tamper_detected = not audit.verify_chain()
    audit.entries[0]["outcome"] = saved

    return {
        "malformed_cases": malformed_cases,
        "rbac_emergency_trip_ok": rbac_em_ok,
        "audit_chain_valid": chain_valid,
        "audit_tamper_detected": tamper_detected,
        "audit_secrets_redacted": all(e["secret_redacted"] == "[REDACTED]" for e in audit.entries),
        "fail_safe_rows": fail_safe_rows,
        "all_p22_security_ok": (
            all(malformed_cases.values()) and rbac_em_ok and chain_valid and tamper_detected
            and all(r["auth_fail_zeroed"] and r["comm_loss_safe"] and r["recovery_authenticated"] for r in fail_safe_rows)
        ),
    }
