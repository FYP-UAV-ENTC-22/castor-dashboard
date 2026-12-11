"""PX4 specifics on top of pymavlink: EVENT message, event text, flight mode names."""
import json
import os
import re
import struct
from pymavlink.dialects.v20 import common as mav

# pymavlink's common dialect has no EVENT (410); register it so the parser decodes it.
if 410 not in mav.mavlink_map:
    class MAVLink_event_message(mav.MAVLink_message):
        id = 410
        msgname = "EVENT"
        fieldnames = ["destination_component", "destination_system", "id_", "event_time_boot_ms",
                      "sequence", "log_levels", "arguments"]
        ordered_fieldnames = ["id_", "event_time_boot_ms", "sequence", "destination_component",
                              "destination_system", "log_levels", "arguments"]
        fieldtypes = ["uint8_t", "uint8_t", "uint32_t", "uint32_t", "uint16_t", "uint8_t", "uint8_t"]
        fielddisplays_by_name, fieldenums_by_name, fieldunits_by_name = {}, {}, {}
        native_format = bytearray(b"<IIHBBBB")
        orders = [3, 4, 0, 1, 2, 5, 6]
        lengths = [1, 1, 1, 1, 1, 1, 40]
        array_lengths = [0, 0, 0, 0, 0, 0, 40]
        crc_extra = 160
        unpacker = struct.Struct("<IIHBBB40B")
        instance_field, instance_offset = None, -1

        def __init__(self, destination_component, destination_system, id_, event_time_boot_ms,
                     sequence, log_levels, arguments):
            mav.MAVLink_message.__init__(self, 410, "EVENT")
            self._fieldnames = self.fieldnames
            self._instance_field, self._instance_offset = None, -1
            self.destination_component, self.destination_system = destination_component, destination_system
            self.id_, self.event_time_boot_ms = id_, event_time_boot_ms
            self.sequence, self.log_levels, self.arguments = sequence, log_levels, arguments

        def pack(self, m, force_mavlink1=False):
            return self._pack(m, self.crc_extra, self.unpacker.pack(
                self.id_, self.event_time_boot_ms, self.sequence, self.destination_component,
                self.destination_system, self.log_levels, *self.arguments), force_mavlink1=force_mavlink1)
    mav.mavlink_map[410] = MAVLink_event_message

# CURRENT_EVENT_SEQUENCE (411) is sent by PX4 too. If it is not decoded it looks like a lost packet.
if 411 not in mav.mavlink_map:
    class MAVLink_current_event_sequence_message(mav.MAVLink_message):
        id = 411
        msgname = "CURRENT_EVENT_SEQUENCE"
        fieldnames = ordered_fieldnames = ["sequence", "flags"]
        fieldtypes = ["uint16_t", "uint8_t"]
        fielddisplays_by_name, fieldenums_by_name, fieldunits_by_name = {}, {}, {}
        native_format = bytearray(b"<HB")
        orders, lengths, array_lengths = [0, 1], [1, 1], [0, 0]
        crc_extra = 106
        unpacker = struct.Struct("<HB")
        instance_field, instance_offset = None, -1

        def __init__(self, sequence, flags):
            mav.MAVLink_message.__init__(self, 411, "CURRENT_EVENT_SEQUENCE")
            self._fieldnames = self.fieldnames
            self._instance_field, self._instance_offset = None, -1
            self.sequence, self.flags = sequence, flags

        def pack(self, m, force_mavlink1=False):
            return self._pack(m, self.crc_extra, self.unpacker.pack(self.sequence, self.flags), force_mavlink1=force_mavlink1)
    mav.mavlink_map[411] = MAVLink_current_event_sequence_message

MAIN = {1: "Manual", 2: "Altitude", 3: "Position", 5: "Acro", 6: "Offboard", 7: "Stabilized",
        8: "Rattitude", 9: "Simple", 10: "Termination", 11: "Altitude Cruise"}
AUTO = {1: "Ready", 2: "Takeoff", 3: "Hold", 4: "Mission", 5: "Return", 6: "Land", 8: "Follow",
        9: "Precision Land", 10: "VTOL Takeoff", 19: "Course"}
POS = {1: "Orbit", 2: "Position Slow"}
FIX = {0: "No GPS", 1: "No fix", 2: "2D", 3: "3D", 4: "DGPS", 5: "RTK Float", 6: "RTK Fixed",
       7: "Static", 8: "PPP"}
LANDED = {0: "--", 1: "On ground", 2: "In air", 3: "Takeoff", 4: "Landing"}


# ArduCopter (the payload's FC: ID 9 in every setup, 4 before setups): custom_mode is the mode number itself.
COPTER = {0: "Stabilize", 1: "Acro", 2: "Alt Hold", 3: "Auto", 4: "Guided", 5: "Loiter", 6: "RTL", 7: "Circle",
          9: "Land", 11: "Drift", 13: "Sport", 14: "Flip", 15: "AutoTune", 16: "PosHold", 17: "Brake", 18: "Throw",
          19: "Avoid ADSB", 20: "Guided NoGPS", 21: "Smart RTL", 22: "FlowHold", 23: "Follow", 24: "ZigZag",
          25: "SystemID", 26: "Autorotate", 27: "Auto RTL", 28: "Turtle"}
ARDUPILOT = 3       # MAV_AUTOPILOT_ARDUPILOTMEGA


def mode_name(custom_mode, autopilot=12):
    if autopilot == ARDUPILOT:
        return COPTER.get(custom_mode, f"Mode {custom_mode}")
    main, sub = (custom_mode >> 16) & 0xFF, (custom_mode >> 24) & 0xFF
    if main == 4:
        return f"External {sub - 10}" if 11 <= sub <= 18 else AUTO.get(sub, f"Auto {sub}")
    if main == 3 and sub in POS:
        return POS[sub]
    return MAIN.get(main, f"Mode {main}/{sub}")


_FMT = {"uint8_t": "B", "int8_t": "b", "uint16_t": "H", "int16_t": "h", "uint32_t": "I",
        "int32_t": "i", "float": "f", "uint64_t": "Q", "int64_t": "q"}
_TOK = re.compile(r"\{(\d+)(?::(?:\.(\d+))?(C)?)?([a-zA-Z/_%]*)\}")


class Events:
    def __init__(self, path=None):
        path = path or os.path.join(os.path.dirname(__file__), "px4_events.json")
        self.ev, self.enums = {}, {}
        try:
            comps = json.load(open(path))["components"]
        except (OSError, ValueError, KeyError):
            return
        for cid, c in comps.items():
            for n, e in c.get("enums", {}).items():
                self.enums[f"{c.get('namespace')}::{n}"] = e
            for gname, g in c.get("event_groups", {}).items():
                for sub, e in g["events"].items():
                    self.ev[(int(cid) << 24) | int(sub)] = (gname, e, c.get("namespace"))

    def _enum(self, t, ns):
        return self.enums.get(t) or self.enums.get(f"{ns}::{t}") or self.enums.get(f"common::{t}")

    def _val(self, e, v):
        ent = e["entries"]
        if e.get("is_bitfield"):
            on = [d.get("description", d["name"]) for k, d in ent.items() if v & int(k, 0)]
            return ", ".join(on) or "none"
        d = ent.get(str(v))
        return d.get("description", d["name"]) if d else str(v)

    def text(self, eid, args):
        """(group, message) or None if this event is not user-facing / unknown."""
        hit = self.ev.get(eid)
        if not hit:
            return "default", f"Event {eid >> 24}:{eid & 0xFFFFFF}"
        group, e, ns = hit
        vals, off, raw = [], 0, bytes(args)
        for a in e.get("arguments", []):
            en = self._enum(a["type"], ns)
            f = _FMT.get(en["type"] if en else a["type"])
            if f is None or off + struct.calcsize(f) > len(raw):
                break
            v = struct.unpack_from("<" + f, raw, off)[0]
            off += struct.calcsize(f)
            vals.append((v, en))

        def sub(m):
            i = int(m[1]) - 1
            if i >= len(vals):
                return "?"
            v, en = vals[i]
            if en:
                return self._val(en, v)
            s = f"{v:.{int(m[2])}f}" if m[2] is not None and isinstance(v, (int, float)) else \
                (f"{v:g}" if isinstance(v, float) else str(v))
            unit = {"m_v": " m", "C": " C"}.get(m[4], (" " + m[4]) if m[4] else "")
            return s + unit
        return group, _TOK.sub(sub, e["message"])
