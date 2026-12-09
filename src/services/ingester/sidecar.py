import json, os, time
import requests

STORAGE_URL = os.environ.get("STORAGE_URL", "http://storage:8001")
AUDIT_LOG = os.environ.get("AUDIT_LOG", "/audit/audit.log")
OFFSET_FILE = AUDIT_LOG + ".offset"

def load_offset():
    try:
        with open(OFFSET_FILE) as f:
            return int(f.read().strip() or 0)
    except (OSError, ValueError):
        return 0

def save_offset(pos):
    with open(OFFSET_FILE, "w") as f:
        f.write(str(pos))

def send(record):
    delay = 1
    while True:
        try:
            r = requests.post(f"{STORAGE_URL}/audits", json=record, timeout=2)
            if r.status_code < 500:
                if r.status_code >= 400:
                    print(f"storage rejected audit record {record.get('request_id')}: {r.text}", flush=True)
                return
        except requests.RequestException as e:
            print(f"storage unreachable, retrying in {delay}s: {e}", flush=True)
        time.sleep(delay)
        delay = min(delay * 2, 30)

def main():
    while not os.path.exists(AUDIT_LOG):
        time.sleep(1)

    pos = load_offset()
    print(f"following {AUDIT_LOG} from byte {pos}", flush=True)
    with open(AUDIT_LOG) as f:
        f.seek(pos)
        while True:
            line = f.readline()
            if not line or not line.endswith("\n"):
                f.seek(pos)
                time.sleep(0.5)
                continue
            try:
                send(json.loads(line))
            except json.JSONDecodeError:
                print(f"skipping malformed line: {line!r}", flush=True)
            pos = f.tell()
            save_offset(pos)

if __name__ == "__main__":
    main()
