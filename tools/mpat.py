"""Gentle AT helper for MP SiK radios (slow AT handling): CR-only, waits for OK/ERROR, logs every byte."""
import serial, time, sys
class Radio:
    def __init__(self, port, log=None):
        self.port = port; self.s = serial.Serial(port, 57600, timeout=0.05)
        self.log = log or open(__import__("pathlib").Path(__file__).resolve().parent.parent / f"backups/serial_{port.split('/')[-1]}.log", "ab")
    def _read(self, secs, until=(b"OK", b"ERROR")):
        buf = b""; t = time.time()
        while time.time() - t < secs:
            d = self.s.read(512)
            if d: buf += d; self.log.write(d); self.log.flush()
            if any(u in buf for u in until) and buf.endswith(b"\n"): break
        return buf
    def drain(self, secs=1.0): return self._read(secs, until=())
    def cmd_mode(self):
        self.drain(1.2); self.s.write(b"+++"); r = self._read(2.5)
        if b"OK" in r: return True
        self.s.write(b"\r"); time.sleep(0.5); self.drain(0.3)      # maybe already in AT mode
        self.s.write(b"AT\r"); return b"OK" in self._read(3)
    def at(self, c, secs=3):
        self.s.write(c.encode() + b"\r"); r = self._read(secs).decode(errors="replace")
        return r.replace(c, "", 1).strip()
    def online(self): self.s.write(b"ATO\r"); self._read(1)
