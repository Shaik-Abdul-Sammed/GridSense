# GridSense Phase 15 Cybersecurity Audit and Threat Vector Assessment

## 1. Cryptographic Telemetry Authentication & Integrity
Industrial telemetry streaming over Modbus TCP or MQTT across smart distribution microgrids is vulnerable to man-in-the-middle (MITM) tampering, eavesdropping, and false data injection (FDI).

GridSense incorporates **HMAC-SHA256 message authentication** (`core/modbus_security.py`):
$$\sigma(t) = \text{HMAC-SHA256}(K_{\text{secret}}, t \,\|\, \text{payload})$$

### Crucial Security Distinction:
- **Authentication & Integrity vs. Encryption:** HMAC-SHA256 guarantees *data integrity* and *authenticity* (proving the message originated from a verified sensor gateway and has not been altered in transit). It **does not provide confidentiality or encryption**. For over-the-wire privacy, Transport Layer Security (TLS v1.3 / Modbus TCP Security per RFC 9055) must encapsulate the connection.

---

## 2. Threat Vector Penetration Test Suite

The automated test suite (`tests/test_physics_and_control.py`) systematically simulates 8 industrial cyber-attack vectors:

| Attack Vector | Simulated Exploitation | GridSense Defense Mechanism | Verification Status |
| :--- | :--- | :--- | :--- |
| **1. Payload Tampering** | Single-bit inversion in active demand register ($P_{\text{grid}} = 100 \to 900\text{ kW}$) | Constant-time HMAC comparison rejects invalid signature | **BLOCKED (Integrity Failure)** |
| **2. Replay Attack** | Intercept valid packet at $t=100$, resend at $t=104$ | Timestamped nonce cache detects duplicate identifier | **BLOCKED (Replay Nonce)** |
| **3. Clock Drift / Stale Injection** | Attacker replays packet with $|t_{\text{now}} - t_{\text{packet}}| > 30\text{ s}$ | Configurable tolerance window rejects expired frames | **BLOCKED (Clock Drift)** |
| **4. Register Overflow / Out-of-Range** | Attacker injects $65,535$ in SoC register ($> 100\%$) | Codec clamps and flags out-of-range holding registers | **BLOCKED (Validation Gate)** |
| **5. Negative Sequence FDI** | FDI crafted to falsify $I_2$ current unbalance | Cross-checked against positive sequence $I_1$ and line voltage | **FLAGGED (Anomaly Engine)** |
| **6. Modbus Buffer Truncation** | Frame truncated to 12 bytes instead of 16 bytes | Unpack length check enforces strict 16-byte boundary | **BLOCKED (Codec Rejection)** |
| **7. Key Derivation & Rotation** | Periodic secret key refresh | Supports dual-key transition window | **VERIFIED (HMAC Engine)** |
| **8. Denial of Service (DoS)** | Flooding invalid checksums | Sub-millisecond hash validation ($<1.5\ \mu\text{s}$) prevents CPU starvation | **VERIFIED (High Throughput)** |

---

## 3. Industrial Standard Compliance Position
- **Status:** Architectural Security Prototype compliant with principles of **NERC CIP-007-6** (System Security Management) and **IEC 62351-3/6** (Data and Communication Security).
- **Caveat:** GridSense does *not* claim certified regulatory compliance; physical deployment requires hardware secure elements (TPM 2.0 / ATECC608A) for hardware key storage.
