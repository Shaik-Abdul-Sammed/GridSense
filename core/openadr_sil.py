"""
GridSense OpenADR 2.0b Software-in-the-Loop (SIL) VEN/VTN Schema & Event State Machine.

IMPORTANT ACADEMIC DISTINCTION:
- Implements local OpenADR 2.0b JSON/XML-aligned event structures, schema validation,
  interval scheduling, curtailment dispatch mapping, communication timeout recovery,
  and audit logging for SIL simulation.
- Uses an internal Mock VTN server simulator; does NOT claim OpenADR Alliance certification
  or live utility VTN field interoperability.
"""

import time
import uuid
from typing import Dict, List, Optional, Tuple


class OpenADRMockVTN:
    """Simulated OpenADR 2.0b Virtual Top Node (VTN) for SIL testing."""

    VALID_SIGNALS = {"SIMPLE", "ELECTRICITY_PRICE", "LOAD_CONTROL"}

    @staticmethod
    def create_distribute_event(
        target_curtailment_kw: float,
        duration_sec: int = 900,
        signal_name: str = "LOAD_CONTROL",
        level: int = 2,
        fail_mode: bool = False,
    ) -> Dict[str, any]:
        if fail_mode:
            raise TimeoutError("Mock VTN unreachable: simulated WAN link outage")
        if signal_name not in OpenADRMockVTN.VALID_SIGNALS:
            raise ValueError(f"Invalid OpenADR signalName: {signal_name}")

        return {
            "oadrDistributeEvent": {
                "schemaVersion": "2.0b",
                "eiResponse": {"responseCode": "200", "responseDescription": "OK"},
                "vtnID": "GS_MOCK_VTN_01",
                "events": [
                    {
                        "eventDescriptor": {
                            "eventID": f"evt-{uuid.uuid4().hex[:8]}",
                            "modificationNumber": 0,
                            "eventStatus": "active",
                            "priority": 1,
                        },
                        "eiActivePeriod": {
                            "dtstart": time.time(),
                            "durationSeconds": duration_sec,
                        },
                        "eiEventSignals": [
                            {
                                "signalName": signal_name,
                                "signalType": "level" if signal_name == "SIMPLE" else "delta",
                                "intervals": [
                                    {"uid": 0, "payloadValue": level, "curtailmentKw": target_curtailment_kw}
                                ],
                            }
                        ],
                    }
                ],
            }
        }


class OpenADRVENClient:
    """GridSense OpenADR 2.0b Virtual End Node (VEN) SIL Client."""

    def __init__(self, ven_id: str = "GS_EDGE_VEN_01", max_retries: int = 3):
        self.ven_id = ven_id
        self.max_retries = max_retries
        self.active_events: Dict[str, Dict] = {}
        self.audit_log: List[Dict] = []

    def validate_event_payload(self, payload: Dict) -> Tuple[bool, str]:
        root = payload.get("oadrDistributeEvent")
        if not isinstance(root, dict) or root.get("schemaVersion") != "2.0b":
            return False, "Missing or invalid OpenADR 2.0b root/schemaVersion"
        events = root.get("events", [])
        if not isinstance(events, list) or len(events) == 0:
            return False, "Empty event list"
        for ev in events:
            desc = ev.get("eventDescriptor", {})
            sigs = ev.get("eiEventSignals", [])
            if "eventID" not in desc or not sigs:
                return False, "Malformed eventDescriptor or missing eiEventSignals"
            if sigs[0].get("signalName") not in OpenADRMockVTN.VALID_SIGNALS:
                return False, "Unsupported OpenADR signalName"
        return True, "Valid 2.0b schema"

    def process_event(self, payload: Dict) -> Dict[str, any]:
        valid, msg = self.validate_event_payload(payload)
        if not valid:
            self.audit_log.append({"status": "REJECTED_400", "reason": msg, "ts": time.time()})
            return {"oadrCreatedEvent": {"responseCode": "400", "optType": "optOut", "reason": msg}}

        ev = payload["oadrDistributeEvent"]["events"][0]
        ev_id = ev["eventDescriptor"]["eventID"]
        mod_num = int(ev["eventDescriptor"].get("modificationNumber", 0))
        status = ev["eventDescriptor"]["eventStatus"]
        curtail_kw = float(ev["eiEventSignals"][0]["intervals"][0].get("curtailmentKw", 0.0))

        # Idempotent duplicate event handling (same eventID + same modificationNumber)
        if ev_id in self.active_events and self.active_events[ev_id].get("mod") == mod_num and status != "cancelled":
            self.audit_log.append({"eventID": ev_id, "status": "DUPLICATE_IGNORED", "ts": time.time()})
            return {"oadrCreatedEvent": {"responseCode": "200", "eventID": ev_id, "optType": "optIn", "duplicate": True}}

        if status == "cancelled":
            self.active_events.pop(ev_id, None)
            self.audit_log.append({"eventID": ev_id, "status": "CANCELLED", "ts": time.time()})
            return {"oadrCreatedEvent": {"responseCode": "200", "eventID": ev_id, "optType": "optOut"}}

        # Opt-out safety override if requested curtailment exceeds controllable resource limit (>1500 kW)
        if curtail_kw > 1500.0 or curtail_kw < 0.0:
            self.audit_log.append({"eventID": ev_id, "status": "OPT_OUT_CAPACITY", "curtailment_kw": curtail_kw, "ts": time.time()})
            return {"oadrCreatedEvent": {"schemaVersion": "2.0b", "venID": self.ven_id, "responseCode": "200", "eventID": ev_id, "optType": "optOut"}}

        self.active_events[ev_id] = {"curtailment_kw": curtail_kw, "status": status, "mod": mod_num}
        self.audit_log.append({"eventID": ev_id, "status": "OPT_IN", "curtailment_kw": curtail_kw, "ts": time.time()})
        return {
            "oadrCreatedEvent": {
                "schemaVersion": "2.0b",
                "venID": self.ven_id,
                "responseCode": "200",
                "eventID": ev_id,
                "optType": "optIn",
                "dispatchedCurtailmentKw": curtail_kw,
            }
        }

    def poll_with_recovery(self, target_kw: float, fail_first_n: int = 1) -> Tuple[bool, int, Optional[Dict]]:
        """Demonstrates bounded retry/backoff recovery on VTN communication failure."""
        attempts = 0
        while attempts < self.max_retries:
            attempts += 1
            try:
                fail = (attempts <= fail_first_n)
                ev_payload = OpenADRMockVTN.create_distribute_event(target_kw, fail_mode=fail)
                resp = self.process_event(ev_payload)
                return True, attempts, resp
            except TimeoutError:
                self.audit_log.append({"status": "COMM_RETRY", "attempt": attempts, "ts": time.time()})
        return False, attempts, None
