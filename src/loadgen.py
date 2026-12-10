import argparse
import json
import random
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

MB = 1024 * 1024

USERS = ["alice", "bob", "carol", "dave", "admin", "deploy"]
PATHS = ["/", "/login", "/api/items", "/api/items/42", "/static/app.js", "/search?q=boots"]
SQLI_PAYLOADS = [
    "GET /login?user=admin' OR '1'='1' --",            
    "GET /items?id=1 UNION SELECT username, password FROM users",  
    "POST /search q=x'; DROP TABLE users; --",   
    "GET /items?id=1 AND sleep(5)",                     
]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def rand_ip(prefix="10.0"):
    return f"{prefix}.{random.randint(0, 255)}.{random.randint(1, 254)}"




def normal_event():
    service = random.choice(["sshd", "nginx", "webapp"])
    ip = rand_ip()
    if service == "sshd":
        event_type = "login_failed" if random.random() < 0.05 else "login_success"
        details = f"{event_type} for {random.choice(USERS)} from {ip} port 22"
        return {"timestamp": now(), "source_ip": ip, "event_type": event_type,
                "service": service, "details": details}
    if service == "nginx":
        return {"timestamp": now(), "source_ip": ip, "event_type": "http_request",
                "service": service, "details": f"GET {random.choice(PATHS)} 200",
                "bytes": random.randint(500, 2 * MB)}
    return {"timestamp": now(), "source_ip": ip, "event_type": "api_call",
            "service": service, "details": f"user {random.choice(USERS)} viewed item {random.randint(1, 999)}"}

def sqli_attack():
    return "sql_injection", [{
        "timestamp": now(), "source_ip": rand_ip("203.0"), "event_type": "http_request",
        "service": "webapp", "details": random.choice(SQLI_PAYLOADS)}]


def exfil_attack():
    size = random.choice([150 * MB, 2500 * MB])  #
    return "data_exfiltration", [{
        "timestamp": now(), "source_ip": rand_ip("198.51"), "event_type": "file_transfer",
        "service": "nginx", "details": f"GET /export/db.tar.gz {size} bytes", "bytes": size}]


def brute_attack():
    ip = rand_ip("192.0")
    user = random.choice(USERS)
    return "brute_force", [{
        "timestamp": now(), "source_ip": ip, "event_type": "login_failed",
        "service": "sshd", "details": f"login_failed for {user} from {ip} port 22"}
        for _ in range(6)]


ATTACKS = [sqli_attack, exfil_attack, brute_attack]


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.status = Counter()       
        self.sent = 0
        self.attacks = Counter()      
        self.alerts = Counter()       
        self.latencies = []

    def snapshot(self):
        with self.lock:
            return self.sent, dict(self.status), dict(self.attacks), dict(self.alerts), list(self.latencies)


def post(url, event, stats, timeout):
    body = json.dumps(event).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    start = time.monotonic()
    alerts = []
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = resp.status
            alerts = json.loads(resp.read() or b"{}").get("alerts", [])
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception:
        code = "error"
    elapsed = time.monotonic() - start
    with stats.lock:
        stats.sent += 1
        stats.status[code] += 1
        stats.latencies.append(elapsed)
        for a in alerts:
            stats.alerts[a.get("rule", "unknown")] += 1


def send_job(url, events, stats, timeout):
    for ev in events:
        post(url, ev, stats, timeout)


def percentile(values, p):
    if not values:
        return 0.0
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * p))]


def report(stats, elapsed, final=False):
    sent, status, attacks, alerts, lat = stats.snapshot()
    ok = status.get(200, 0)
    line = (f"[{elapsed:6.1f}s] sent {sent:6d}  ok {ok:6d}  "
            f"failed {sent - ok:4d}  p50 {percentile(lat, .5) * 1000:5.0f} ms  "
            f"p95 {percentile(lat, .95) * 1000:5.0f} ms  alerts {sum(alerts.values())}")
    print(line, flush=True)
    if final:
        print("\nStatus codes:", ", ".join(f"{k}: {v}" for k, v in sorted(status.items(), key=str)))
        print("\nRule                 attacks sent   alerts returned")
        for rule in ["sql_injection", "data_exfiltration", "brute_force"]:
            print(f"{rule:20s} {attacks.get(rule, 0):12d}   {alerts.get(rule, 0):15d}")
        extra = set(alerts) - {"sql_injection", "data_exfiltration", "brute_force"}
        for rule in sorted(extra):
            print(f"{rule:20s} {'-':>12s}   {alerts[rule]:15d}")
        print(f"\nThroughput: {sent / elapsed:.1f} req/s over {elapsed:.0f} s")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://localhost:8080/ingest",
                    help="ingest URL (default: dashboard nginx through the tunnel)")
    ap.add_argument("--rate", type=float, default=20, help="jobs per second (default 20)")
    ap.add_argument("--duration", type=float, default=60, help="seconds to run (default 60)")
    ap.add_argument("--workers", type=int, default=32, help="concurrent senders (default 32)")
    ap.add_argument("--attack-ratio", type=float, default=0.05,
                    help="share of jobs that are attacks (default 0.05)")
    ap.add_argument("--timeout", type=float, default=5, help="per-request timeout in seconds")
    ap.add_argument("--seed", type=int, help="random seed, for a repeatable run")
    args = ap.parse_args()

    if args.seed is not None:
        random.seed(args.seed)

    stats = Stats()
    interval = 1.0 / args.rate
    start = time.monotonic()
    next_report = start + 5
    next_job = start

    print(f"Sending to {args.url} at {args.rate:g} jobs/s for {args.duration:g} s "
          f"({args.attack_ratio:.0%} attacks). Ctrl-C stops early.\n", flush=True)
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            while time.monotonic() - start < args.duration:
                if random.random() < args.attack_ratio:
                    rule, events = random.choice(ATTACKS)()
                    with stats.lock:
                        stats.attacks[rule] += 1
                else:
                    events = [normal_event()]
                pool.submit(send_job, args.url, events, stats, args.timeout)

                next_job += interval
                pause = next_job - time.monotonic()
                if pause > 0:
                    time.sleep(pause)
                if time.monotonic() >= next_report:
                    report(stats, time.monotonic() - start)
                    next_report += 5
    except KeyboardInterrupt:
        print("\nStopping; waiting for requests in flight...")
    report(stats, time.monotonic() - start, final=True)


if __name__ == "__main__":
    main()
