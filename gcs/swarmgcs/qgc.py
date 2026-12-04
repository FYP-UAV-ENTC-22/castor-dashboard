"""What QGroundControl on this computer may send to the drones through the dashboard's one radio.

The link process copies all telemetry to QGroundControl by UDP. Its answers come back on the same
socket and end here. A short list of messages passes, depending on what Setup allows; everything
else, so every way to arm or move a drone, is refused and QGroundControl is told so. What
it asks about all parameters is answered from the dashboard's copy (params.py), not by the drone.
"""
import struct

from . import params
from .px4 import mav

LOOK, ASK, PARAMS, CARE = 0, 1, 2, 3        # config "qgc": nothing passes | it may ask | and change parameters | and calibrate and restart
READS = {"PARAM_REQUEST_READ", "MISSION_REQUEST_LIST", "MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK"}
ASKS = {mav.MAV_CMD_REQUEST_MESSAGE, mav.MAV_CMD_GET_HOME_POSITION, mav.MAV_CMD_REQUEST_PROTOCOL_VERSION, mav.MAV_CMD_REQUEST_AUTOPILOT_CAPABILITIES}
NAMES = {mav.MAV_CMD_COMPONENT_ARM_DISARM: "arm or disarm", mav.MAV_CMD_DO_SET_MODE: "flight mode", mav.MAV_CMD_NAV_TAKEOFF: "take-off",
         mav.MAV_CMD_NAV_LAND: "land", mav.MAV_CMD_DO_REPOSITION: "go to", mav.MAV_CMD_MISSION_START: "start mission",
         mav.MAV_CMD_PREFLIGHT_CALIBRATION: "calibration", mav.MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN: "restart", mav.MAV_CMD_ACTUATOR_TEST: "motor test"}
# what may be calibrated, per field of MAV_CMD_PREFLIGHT_CALIBRATION: gyroscope, compass, barometer, remote control, accelerometer.
# The last two run motors: in ArduCopter (drone 4) the sixth starts compassmot, for PX4 it is the airspeed sensor, which no
# drone here has; the seventh is for the motor controllers.
CALIBRATE = ({0, 1}, {0, 1}, {0, 1}, {0, 1, 2}, {0, 1, 2, 4}, {0}, {0})
SILENT = {mav.MAV_CMD_SET_MESSAGE_INTERVAL}         # it asks for these by itself


def about_all(m):
    """Whether a message belongs to loading all parameters, which the radio could not bear."""
    ty = m.get_type()
    return ty == "PARAM_REQUEST_LIST" or ty == "PARAM_REQUEST_READ" and (m.param_index >= 0 or m.param_id == params.HASH) or ty == "PARAM_SET" and m.param_id == params.HASH


def judge(m, level, drones, t):
    """(passes, what to tell the user or ""). drones: the link's table, t: its clock."""
    ty = m.get_type()
    if level < ASK or ty in ("HEARTBEAT", "BAD_DATA"):
        return False, ""                    # the dashboard sends the ground station's heartbeat itself
    d = drones.get(getattr(m, "target_system", 0))
    if d is None or m.get_msgId() > 255 or about_all(m):        # to nobody, to all at once, or too new for the radio
        return False, ""
    if ty in READS:
        return True, ""
    if ty == "PARAM_SET":
        if level < PARAMS:
            return False, f"change of {m.param_id} refused, see Setup"
        if d["armed"] is not False or t - d["t"] > 5:
            return False, f"change of {m.param_id} refused, " + ("the drone is armed" if d["armed"] else "no data from the drone")
        v = struct.unpack("<i" if m.param_type == mav.MAV_PARAM_TYPE_INT32 else "<f", payload(m)[:4].ljust(4, b"\0"))[0]       # an integer's bits are in the float field
        return True, f"sets {m.param_id} to {v:.7g}"
    if ty in ("COMMAND_LONG", "COMMAND_INT"):
        if ty == "COMMAND_LONG" and m.command in ASKS:
            return True, ""
        if level >= CARE and ty == "COMMAND_LONG" and harmless(m):
            what = NAMES[m.command]
            if d["armed"] is not False or t - d["t"] > 5:
                return False, f"{what} refused, " + ("the drone is armed" if d["armed"] else "no data from the drone")
            return True, what
        e = mav.enums["MAV_CMD"].get(m.command)
        return False, "" if m.command in SILENT else NAMES.get(m.command, e.name[8:].lower().replace("_", " ") if e else f"command {m.command}") + " refused"
    if ty in ("MISSION_COUNT", "MISSION_CLEAR_ALL", "MISSION_SET_CURRENT"):
        return False, "mission change refused"
    return False, "flight mode refused" if ty == "SET_MODE" else ""


def harmless(m):
    """A calibration that moves nothing, or a plain restart of the flight controller (not into its bootloader)."""
    p = [getattr(m, f"param{i}") for i in range(1, 8)]
    if m.command == mav.MAV_CMD_PREFLIGHT_CALIBRATION:
        return all(x in ok for x, ok in zip(p, CALIBRATE))
    return m.command == mav.MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN and p[0] == 1 and not any(p[1:6])


def refusal(m, seq):
    """The answer that ends QGroundControl's waiting, as from the drone, or b"" if it expects none.
    seq: the number of the drone's last message; QGroundControl does not take a repeated one for a loss."""
    ty, out = m.get_type(), mav.MAVLink(None, getattr(m, "target_system", 0), getattr(m, "target_component", 0) or 1)
    out.seq, me = seq % 256, (m.get_srcSystem(), m.get_srcComponent())
    if ty in ("COMMAND_LONG", "COMMAND_INT"):
        r = mav.MAVLink_command_ack_message(m.command, mav.MAV_RESULT_DENIED, 0, 0, *me)
    elif ty == "PARAM_SET":
        r = mav.MAVLink_param_error_message(*me, m.param_id.encode(), -1, mav.MAV_PARAM_ERROR_PERMISSION_DENIED)
    elif ty in ("MISSION_COUNT", "MISSION_CLEAR_ALL"):
        r = mav.MAVLink_mission_ack_message(*me, mav.MAV_MISSION_DENIED, m.mission_type)
    elif ty == "FILE_TRANSFER_PROTOCOL":    # files would fill the radio for minutes
        n, session, op = struct.unpack_from("<HBB", bytes(m.payload))
        r = mav.MAVLink_file_transfer_protocol_message(0, *me, list(struct.pack("<HBBBBBBIB", (n + 1) % 65536, session, 129, 1, op, 0, 0, 0, 1)) + [0] * 238)
    else:
        return b""
    return r.pack(out)


def payload(m):
    """As it came. Not m.get_payload(): that cuts a MAVLink 2 message as if it were a MAVLink 1 one."""
    b = bytes(m.get_msgbuf())
    at = 10 if b[0] == 0xFD else 6
    return b[at:at + b[1]]


def frame(m, seq):
    """The message as the radio takes it, in a MAVLink 1 frame, with the payload as it came: numbers
    in float fields (integer parameters) keep their bits. The zeros MAVLink 2 leaves out come back,
    and fields it added stay (the kind of mission); PX4 reads them in either frame."""
    return pack(type(m), payload(m).ljust(type(m).unpacker.size, b"\0"), seq)


def pack(kind, p, seq, system=255, component=190, v2=False):
    """QGroundControl (5.1) reads MAVLink 2 only, the radio carries MAVLink 1 only."""
    b = struct.pack("<BBBBBB", len(p), 0, 0, seq % 256, system, component) + kind.id.to_bytes(3, "little") if v2 else struct.pack("<BBBBB", len(p), seq % 256, system, component, kind.id)
    c = mav.x25crc(b + p)
    c.accumulate(bytes([kind.crc_extra]))
    return (b"\xfd" if v2 else b"\xfe") + b + p + struct.pack("<H", c.crc)


def ask(drone, name, index, seq):
    """PARAM_REQUEST_READ"""
    return pack(mav.MAVLink_param_request_read_message, struct.pack("<hBB16s", index, drone, 1, name.encode()), seq)
