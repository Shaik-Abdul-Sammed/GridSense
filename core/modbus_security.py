"""
GridSense Modbus Security: Binary Modbus TCP Protocol Encoder/Decoder and HMAC-SHA256
Telemetry Integrity Verification.

Provides:
- Big-Endian 16-bit unsigned integer encoding/decoding for standard Modbus Holding Registers (40001-40016).
- Scaled floating-point representation (e.g. 0.01 kW resolution).
- Cryptographic HMAC-SHA256 signature generation and constant-time verification.
- Replay prevention using monotonic timestamp nonces and configurable tolerance windows.
"""

import struct
import hmac
import hashlib
import time
from typing import Dict, List, Tuple, Optional


class ModbusTCPCodec:
    """
    Encodes and decodes telemetry frames into binary Modbus TCP packets.
    Standard Register Mapping:
    40001: Grid Active Power P_grid (kW * 10)
    40002: BESS Net Power P_bess (kW * 10, signed int16)
    40003: Battery State of Charge SoC (% * 100)
    40004: Transformer Hotspot Temp Theta_hs (°C * 10)
    40005: Current Unbalance Factor IUF (% * 100)
    40006: Top-Oil Temp Theta_to (°C * 10)
    40007: Apparent Power S (kVA * 10)
    40008: Power Factor PF (* 1000)
    """

    @staticmethod
    def encode_registers(data: Dict[str, float]) -> bytes:
        """
        Converts floating telemetry into 8 holding registers (16 bytes, big-endian).
        """
        reg_p_grid = int(np_clip(data.get("p_grid_kw", 0.0) * 10.0, 0, 65535))
        reg_p_bess = int(np_clip(data.get("p_bess_net_kw", 0.0) * 10.0, -32768, 32767))
        reg_soc = int(np_clip(data.get("soc", 0.0) * 10000.0, 0, 10000))
        reg_theta_hs = int(np_clip(data.get("theta_hs", 0.0) * 10.0, 0, 65535))
        reg_iuf = int(np_clip(data.get("iuf_pct", 0.0) * 100.0, 0, 65535))
        reg_theta_to = int(np_clip(data.get("theta_to", 0.0) * 10.0, 0, 65535))
        reg_s_kva = int(np_clip(data.get("s_total_kva", 0.0) * 10.0, 0, 65535))
        reg_pf = int(np_clip(data.get("power_factor", 1.0) * 1000.0, -1000, 1000))

        payload = struct.pack(
            ">HhHHHhHH",
            reg_p_grid,
            reg_p_bess,
            reg_soc,
            reg_theta_hs,
            reg_iuf,
            reg_theta_to,
            reg_s_kva,
            reg_pf
        )
        return payload

    @staticmethod
    def decode_registers(raw_bytes: bytes) -> Dict[str, float]:
        """
        Unpacks 16 bytes of big-endian register data into telemetry dictionary.
        """
        if len(raw_bytes) != 16:
            raise ValueError(f"Expected 16 bytes for 8 holding registers, got {len(raw_bytes)}")

        unpacked = struct.unpack(">HhHHHhHH", raw_bytes)
        return {
            "p_grid_kw": unpacked[0] / 10.0,
            "p_bess_net_kw": unpacked[1] / 10.0,
            "soc": unpacked[2] / 10000.0,
            "theta_hs": unpacked[3] / 10.0,
            "iuf_pct": unpacked[4] / 100.0,
            "theta_to": unpacked[5] / 10.0,
            "s_total_kva": unpacked[6] / 10.0,
            "power_factor": unpacked[7] / 1000.0
        }


def np_clip(val: float, low: float, high: float) -> float:
    return max(low, min(high, val))


class HMACAuthenticator:
    """
    Computes and verifies HMAC-SHA256 signatures for edge telemetry packets.
    Includes replay attack protection via timestamp nonces.
    """

    def __init__(self, secret_key: bytes, tolerance_seconds: float = 30.0):
        self.secret_key = secret_key
        self.tolerance_seconds = tolerance_seconds
        self.seen_nonces = set()

    def sign_payload(self, payload: bytes, timestamp: Optional[float] = None) -> Tuple[bytes, float]:
        """
        Generates HMAC-SHA256(secret_key, timestamp_bytes + payload).
        """
        ts = time.time() if timestamp is None else timestamp
        ts_bytes = struct.pack(">d", ts)
        message = ts_bytes + payload
        signature = hmac.new(self.secret_key, message, hashlib.sha256).digest()
        return signature, ts

    def verify_payload(
        self,
        payload: bytes,
        signature: bytes,
        timestamp: float,
        current_time: Optional[float] = None
    ) -> Tuple[bool, str]:
        """
        Verifies signature in constant time and checks replay window.
        """
        now = time.time() if current_time is None else current_time

        # 1. Check timestamp freshness
        if abs(now - timestamp) > self.tolerance_seconds:
            return False, f"Timestamp rejected: clock drift ({abs(now - timestamp):.1f}s) exceeds window ({self.tolerance_seconds}s)"

        # 2. Check replay nonce
        nonce = (timestamp, hashlib.md5(payload).hexdigest()[:8])
        if nonce in self.seen_nonces:
            return False, "Replay attack detected: duplicate payload nonce within active window"

        # 3. Verify HMAC signature
        ts_bytes = struct.pack(">d", timestamp)
        expected_sig = hmac.new(self.secret_key, ts_bytes + payload, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected_sig):
            return False, "Cryptographic integrity failure: invalid HMAC signature"

        self.seen_nonces.add(nonce)
        return True, "Valid"
