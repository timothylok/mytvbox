"""Find the Google TV box when its DHCP address changed and mDNS shows nothing.

Scans this PC's /24 for the wireless-debugging port (default 2025), then asks each hit for its serial number over adb and
returns "ip:port" for the one whose serial matches. Used as the last fallback by daily_sync.py and health_pass.py.
Takes a few seconds (parallel TCP connects, 0.6 s timeout). Never raises.

usage: python boxscan.py [--adb PATH] [--serial 1e5517831b69e12c] [--port 2025]
"""
import argparse, concurrent.futures, socket, subprocess, sys

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def local_prefix():
    """'192.168.3.' for a PC at 192.168.3.95 (the interface that reaches the LAN), or None."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.3.1", 9))           # no packet is sent; picks the interface towards the router
        ip = s.getsockname()[0]
        return ip.rsplit(".", 1)[0] + "."
    except OSError:
        return None
    finally:
        s.close()


def _open(ip, port):
    try:
        with socket.create_connection((ip, port), 0.6):
            return ip
    except OSError:
        return None


def find(adb, serial="1e5517831b69e12c", port=2025, prefix=None):
    prefix = prefix or local_prefix()
    if not prefix:
        return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
        hits = [h for h in ex.map(lambda n: _open(prefix + str(n), port), range(1, 255)) if h]
    for ip in hits:
        addr = "%s:%d" % (ip, port)
        try:
            subprocess.run([adb, "connect", addr], capture_output=True, timeout=20, creationflags=NOWIN)
            r = subprocess.run([adb, "-s", addr, "shell", "getprop", "ro.serialno"], capture_output=True, text=True,
                               timeout=20, creationflags=NOWIN)
            if serial and serial in r.stdout:
                return addr
        except (OSError, subprocess.SubprocessError):
            continue
    return None


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--adb", default=r"D:\ai\KaraokeKingApp\tools\sdk\platform-tools\adb.exe")
    ap.add_argument("--serial", default="1e5517831b69e12c")
    ap.add_argument("--port", type=int, default=2025)
    a = ap.parse_args()
    r = find(a.adb, a.serial, a.port)
    print(r or "not found")
    sys.exit(0 if r else 1)
