#!/usr/bin/env python3
"""Magic Home / LEDEN LED controller control - pure sockets, no vendor libs.

Protocol reverse-engineered from jangxx/node-magichome and MoonLiightz/magic-home.
Control channel: TCP port 5577. Discovery: UDP broadcast 48899 'HF-A11ASSISTHREAD'.

Discovered devices are persisted to ~/.local/state/magic-led-control/devices.json
keyed by MAC address, with an optional user-assigned name for easy control by name.
"""
import socket, struct, sys, os, json, time, random
from pathlib import Path

PORT = 5577
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "magic-led-control"
DEVICES_FILE = STATE_DIR / "devices.json"

# ---------------------------------------------------------------------------
# Low-level protocol
# ---------------------------------------------------------------------------

def checksum(buf: bytes) -> int:
    return sum(buf) & 0xFF

class MagicHome:
    def __init__(self, ip, port=PORT, timeout=3):
        self.ip = ip
        self.port = port
        self.timeout = timeout
        self.sock = None

    def connect(self):
        self.sock = socket.create_connection((self.ip, self.port), timeout=self.timeout)
        self.sock.settimeout(self.timeout)

    def close(self):
        if self.sock:
            try: self.sock.close()
            except: pass
            self.sock = None

    def _send(self, payload: bytes, expect_reply=True):
        frame = payload + bytes([checksum(payload)])
        self.sock.sendall(frame)
        if not expect_reply:
            return b""
        self.sock.settimeout(self.timeout)
        data = b""
        try:
            while True:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                data += chunk
                self.sock.settimeout(0.3)
        except socket.timeout:
            pass
        return data

    def power(self, on: bool):
        return self._send(bytes([0x71, 0x23 if on else 0x24]), expect_reply=False)

    def color(self, r, g, b, ww=0):
        payload = bytes([0x31, r & 0xFF, g & 0xFF, b & 0xFF, ww & 0xFF, 0x00, 0x0F])
        return self._send(payload)

    def pattern(self, code: int, speed: int):
        delay = self.speed_to_delay(speed)
        payload = bytes([0x61, (code >> 8) & 0xFF, code & 0xFF, delay, 0x0F])
        return self._send(payload)

    def query_state(self):
        return self._send(bytes([0x81, 0x8A, 0x8B]), expect_reply=True)

    @staticmethod
    def parse_state(raw: bytes):
        """Decode a state reply into a dict, or None if unparseable.
        Layout: [81][33][on=23/24][mode][..][speed][R][G][B][WW][..][..][cksum][..]
        """
        if not raw or len(raw) < 14 or raw[0] != 0x81:
            return None
        return {
            "on": raw[2] == 0x23,
            "mode": raw[3],
            "speed": raw[5],
            "rgb": (raw[6], raw[7], raw[8]),
            "ww": raw[9],
        }

    @staticmethod
    def speed_to_delay(speed):
        speed = max(0, min(100, speed))
        return int((30 - (speed / 100) * 30)) + 1

# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def discover(timeout=3):
    """Broadcast HF-A11ASSISTHREAD on 48899 and collect replies."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        s.bind(("0.0.0.0", 48899))
    except OSError:
        pass
    s.settimeout(timeout)
    s.sendto(b"HF-A11ASSISTHREAD", ("255.255.255.255", 48899))
    found = []
    try:
        while True:
            data, addr = s.recvfrom(1024)
            parts = data.decode(errors="replace").split(",")
            if len(parts) == 3:
                found.append({"ip": parts[0], "id": parts[1], "model": parts[2]})
    except socket.timeout:
        pass
    s.close()
    return found

def _arp_table():
    """Parse /proc/net/arp -> {ip: mac}."""
    table = {}
    try:
        with open("/proc/net/arp") as f:
            next(f)  # header
            for line in f:
                parts = line.split()
                if len(parts) >= 4 and parts[3] != "00:00:00:00:00:00":
                    table[parts[0]] = parts[3]
    except OSError:
        pass
    return table

def _mac_for_ip(ip):
    """Best-effort MAC for an IP: check ARP table, else ping then re-check."""
    table = _arp_table()
    if ip in table:
        return table[ip]
    # try to populate ARP by pinging
    import subprocess
    try:
        subprocess.run(["ping", "-c", "1", "-W", "1", ip],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
    except Exception:
        pass
    time.sleep(0.2)
    return _arp_table().get(ip)

# ---------------------------------------------------------------------------
# Device registry (persisted, keyed by MAC)
# ---------------------------------------------------------------------------

def _load_registry():
    if DEVICES_FILE.exists():
        try:
            return json.loads(DEVICES_FILE.read_text())
        except (json.JSONDecodeError, OSError):
            pass
    return {}

def _save_registry(reg):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = DEVICES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, indent=2, sort_keys=True))
    tmp.replace(DEVICES_FILE)

def _register_device(ip, name=None, model=None, dev_id=None):
    """Add/refresh a device in the registry. Returns (key, name).
    Key is the device MAC (from broadcast id) if known, else 'ip:<address>'."""
    reg = _load_registry()
    # Prefer the MAC advertised by the device itself in discovery (id field).
    mac = ""
    if dev_id and len(dev_id.replace(":", "").replace("-", "")) == 12:
        hexstr = dev_id.replace(":", "").replace("-", "").lower()
        mac = ":".join(hexstr[i:i+2] for i in range(0, 12, 2))
    if not mac:
        mac = _mac_for_ip(ip)
    key = mac if mac else f"ip:{ip}"
    entry = reg.get(key, {})
    entry["ip"] = ip
    entry["mac"] = mac
    if model:
        entry["model"] = model
    if dev_id:
        entry["id"] = dev_id
    entry["last_seen"] = int(time.time())
    # preserve existing name unless a new one is given
    if name:
        entry["name"] = name
    elif "name" not in entry:
        # auto-assign a default name: MAC tail, else last IP octet
        if mac:
            entry["name"] = mac.replace(":", "")[-6:]
        else:
            entry["name"] = ip.rsplit(".", 1)[-1]
    reg[key] = entry
    # Drop stale ip:-keyed entries that point at the same IP (superseded by MAC key)
    for k in list(reg.keys()):
        if k.startswith("ip:") and reg[k].get("ip") == ip and k != key:
            del reg[k]
    _save_registry(reg)
    return key, entry["name"]

def _resolve_target(spec):
    """Resolve a user-supplied target (name, MAC, or IP) to an IP."""
    reg = _load_registry()
    # by name (case-insensitive)
    for key, entry in reg.items():
        if entry.get("name", "").lower() == spec.lower():
            return entry["ip"], entry
    # by MAC (normalized: accept 'aabbccddeeff', 'aa-bb-..', 'aa:bb:..')
    raw = spec.lower().replace("-", "").replace(":", "")
    if len(raw) == 12 and all(c in "0123456789abcdef" for c in raw):
        norm = ":".join(raw[i:i+2] for i in range(0, 12, 2))
        if norm in reg:
            return reg[norm]["ip"], reg[norm]
    # by IP literal
    try:
        socket.inet_aton(spec)
        return spec, {"ip": spec, "name": spec}
    except OSError:
        pass
    raise ValueError(f"unknown device: {spec!r} (run 'scan' to discover devices)")

def _list_devices():
    reg = _load_registry()
    return reg

# ---------------------------------------------------------------------------
# Color parsing
# ---------------------------------------------------------------------------

def parse_color(spec):
    named = {
        "red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255),
        "white": (255, 255, 255), "black": (0, 0, 0),
        "yellow": (255, 255, 0), "cyan": (0, 255, 255), "aqua": (0, 255, 255),
        "magenta": (255, 0, 255), "fuchsia": (255, 0, 255),
        "orange": (255, 165, 0), "purple": (128, 0, 128), "pink": (255, 192, 203),
    }
    s = spec.strip().lower()
    if s in named:
        return named[s]
    h = s.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) == 6 and all(c in "0123456789abcdef" for c in h):
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    parts = [p for p in s.replace(",", " ").split() if p]
    if len(parts) == 3:
        try:
            return (max(0, min(255, int(parts[0]))),
                    max(0, min(255, int(parts[1]))),
                    max(0, min(255, int(parts[2]))))
        except ValueError:
            pass
    raise ValueError(f"cannot parse color: {spec!r}")

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def usage():
    print("usage: mh_control.py <target> [command]")
    print("  <target>: device name, MAC, or IP (use 'scan' to find devices)")
    print("commands:")
    print("  scan [subnet]        discover Magic Home devices and save to registry")
    print("  list                 show registered devices")
    print("  rename <name>        assign a name to this device")
    print("  on / off             power")
    print("  <color>              set color (hex ff00aa, rgb 255,0,170, or name)")
    print("  red green blue white random")
    print("  query                show device state")

def cmd_scan(args):
    subnet = args[0] if args else None
    print(f"scanning for Magic Home devices (broadcast)...")
    found = discover(timeout=3)
    if found:
        for d in found:
            key, name = _register_device(d["ip"], model=d["model"], dev_id=d["id"])
            print(f"  broadcast: ip={d['ip']} id={d['id']} model={d['model']} -> name={name}")
    else:
        print("  no broadcast replies (network may block broadcast)")
    # Fallback: probe the 192.168.2.0/24 range on TCP 5577 for controllers
    if subnet:
        base = subnet.rsplit(".", 1)[0]
        print(f"  probing {base}.1-254 on tcp/{PORT}...")
        import concurrent.futures as cf
        def probe(ip):
            try:
                s = socket.create_connection((ip, PORT), timeout=0.5)
                s.settimeout(1.0)
                # send state query and see if we get a reply
                s.sendall(bytes([0x81, 0x8A, 0x8B, checksum(bytes([0x81,0x8A,0x8B]))]))
                try:
                    r = s.recv(64)
                except socket.timeout:
                    r = b""
                s.close()
                if len(r) >= 4:
                    return ip, r
            except OSError:
                pass
            return None
        ips = [f"{base}.{i}" for i in range(1, 255)]
        with cf.ThreadPoolExecutor(max_workers=128) as ex:
            for res in ex.map(probe, ips):
                if res:
                    ip, r = res
                    mac, name = _register_device(ip)
                    print(f"  FOUND {ip}  mac={mac}  name={name}  state={r.hex()}")

def cmd_list():
    reg = _list_devices()
    if not reg:
        print("no devices registered. run 'scan' first.")
        return
    for mac, entry in sorted(reg.items(), key=lambda kv: kv[1].get("name", "")):
        print(f"  {entry.get('name','?'):20s}  ip={entry.get('ip','?'):15s}  mac={mac}")

def cmd_rename(target, new_name):
    reg = _load_registry()
    ip, entry = _resolve_target(target)
    # find the registry key for this entry (by mac or ip fallback)
    key = entry.get("mac") or f"ip:{ip}"
    if key not in reg:
        # entry not yet registered under a stable key; create it
        reg[key] = {"ip": ip, "mac": entry.get("mac", ""), "name": new_name,
                    "last_seen": int(time.time())}
    else:
        reg[key]["name"] = new_name
        reg[key]["ip"] = ip
    _save_registry(reg)
    print(f"renamed {target} -> {new_name}")

def main():
    if len(sys.argv) < 2:
        usage(); sys.exit(1)
    # Global commands that don't take a device target as argv[1]
    if sys.argv[1] in ("scan", "list"):
        if sys.argv[1] == "scan":
            cmd_scan(sys.argv[2:]); return
        else:
            cmd_list(); return
    target = sys.argv[1]
    args = sys.argv[2:]
    cmd = args[0] if args else "query"

    if cmd == "rename":
        if len(args) < 2:
            print("usage: rename <name>"); sys.exit(1)
        cmd_rename(target, args[1]); return

    # Otherwise resolve target to an IP and send a command
    try:
        ip, entry = _resolve_target(target)
    except ValueError as e:
        print("error:", e); sys.exit(1)

    mh = MagicHome(ip)
    try:
        mh.connect()
        if cmd == "on": mh.power(True); print("sent ON")
        elif cmd == "off": mh.power(False); print("sent OFF")
        elif cmd == "red": mh.color(255,0,0); print("sent RED")
        elif cmd == "green": mh.color(0,255,0); print("sent GREEN")
        elif cmd == "blue": mh.color(0,0,255); print("sent BLUE")
        elif cmd == "white": mh.color(255,255,255); print("sent WHITE")
        elif cmd == "random":
            r,g,b = random.randint(0,255), random.randint(0,255), random.randint(0,255)
            mh.color(r,g,b); print(f"sent RANDOM #{r:02x}{g:02x}{b:02x}")
        elif cmd == "query":
            r = mh.query_state()
            if not r:
                print("(empty reply)")
            else:
                st = MagicHome.parse_state(r)
                if st:
                    print(f"on={st['on']} mode=0x{st['mode']:02x} "
                          f"rgb=#{st['rgb'][0]:02x}{st['rgb'][1]:02x}{st['rgb'][2]:02x} "
                          f"ww={st['ww']} speed={st['speed']}")
                else:
                    print("state reply:", r.hex())
        else:
            r,g,b = parse_color(cmd)
            mh.color(r,g,b)
            print(f"sent color #{r:02x}{g:02x}{b:02x} ({r},{g},{b})")
        mh.close()
    except ValueError as e:
        print("error:", e)
    except Exception as e:
        print("error:", e)

if __name__ == "__main__":
    main()