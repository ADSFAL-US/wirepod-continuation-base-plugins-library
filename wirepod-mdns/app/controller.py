from __future__ import annotations

import json
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("wirepod-mdns")

PLUGIN_NAME = "wirepod-mdns"
DEFAULT_DOMAIN = "wirepod.local"
ESCAPEPOD_DOMAIN = "escapepod.local"
DOMAIN_RE = re.compile(
    r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+local$"
)

CORE_URL = os.environ.get("WIREPOD_CORE_URL", "http://127.0.0.1:8000").rstrip("/")
WUI_UPSTREAM = os.environ.get("WIREPOD_WUI_UPSTREAM", "127.0.0.1:18080")
CHIPPER_TLS_UPSTREAM = os.environ.get("WIREPOD_CHIPPER_TLS_UPSTREAM", "127.0.0.1:8084")
CHIPPER_HTTP_UPSTREAM = os.environ.get("WIREPOD_CHIPPER_HTTP_UPSTREAM", "127.0.0.1:8085")
NGINX_CONF = Path(os.environ.get("WIREPOD_NGINX_CONF", "/etc/nginx/nginx.conf"))
CERT_DIR = Path(os.environ.get("WIREPOD_NGINX_CERT_DIR", "/etc/nginx/certs"))
HEALTH_ADDR = os.environ.get("WIREPOD_MDNS_HEALTH_ADDR", "127.0.0.1:18082")
MDNS_DISABLE = os.environ.get("WIREPOD_MDNS_DISABLE", "0") == "1"
CHIPPER_TLS_PORT = int(os.environ.get("WIREPOD_CHIPPER_TLS_PORT", "8084"))


def normalize_domain(value: Any) -> str:
    if not isinstance(value, str):
        return DEFAULT_DOMAIN
    domain = value.strip().lower().rstrip(".")
    if not DOMAIN_RE.match(domain) or domain == ESCAPEPOD_DOMAIN:
        return DEFAULT_DOMAIN
    return domain


def normalize_ssh_domain(value: Any, panel_domain: str) -> str | None:
    if not isinstance(value, str):
        return None
    domain = value.strip().lower().rstrip(".")
    if not domain or not DOMAIN_RE.match(domain):
        return None
    if domain in (ESCAPEPOD_DOMAIN, panel_domain):
        return None
    return domain


def render_nginx_config(panel_domain: str) -> str:
    return f"""worker_processes auto;
error_log /dev/stderr warn;
pid /var/run/nginx.pid;

events {{
    worker_connections 1024;
}}

stream {{
    log_format stream '$remote_addr [$time_iso8601] $protocol $ssl_preread_server_name -> port=$server_port status=$status bytes=$bytes_sent time=$session_time';
    map $ssl_preread_server_name $wpc_log_escapepod {{
        {ESCAPEPOD_DOMAIN}  1;
        default  0;
    }}
    access_log /dev/stdout stream if=$wpc_log_escapepod;

    map $ssl_preread_server_name $wpc_backend {{
        {ESCAPEPOD_DOMAIN}  {CHIPPER_TLS_UPSTREAM};
        {panel_domain}  127.0.0.1:18443;
        default  {CHIPPER_TLS_UPSTREAM};
    }}

    server {{
        listen 443;
        ssl_preread on;
        proxy_pass $wpc_backend;
    }}
}}

http {{
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    access_log off;
    error_log /dev/stderr warn;

    server {{
        listen 80 default_server;
        server_name {ESCAPEPOD_DOMAIN};

        location / {{
            proxy_pass http://{CHIPPER_HTTP_UPSTREAM};
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
        }}
    }}

    server {{
        listen 80;
        server_name {panel_domain};
        return 301 https://$host$request_uri;
    }}

    server {{
        listen 127.0.0.1:18443 ssl;
        server_name {panel_domain};

        ssl_certificate /etc/nginx/certs/panel.crt;
        ssl_certificate_key /etc/nginx/certs/panel.key;
        ssl_protocols TLSv1.2 TLSv1.3;

        client_max_body_size 50m;

        location / {{
            proxy_pass http://{WUI_UPSTREAM};
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto https;
            proxy_read_timeout 300s;
        }}
    }}
}}
"""


def ensure_certificate(panel_domain: str) -> None:
    CERT_DIR.mkdir(parents=True, exist_ok=True)
    cert = CERT_DIR / "panel.crt"
    key = CERT_DIR / "panel.key"
    stamp = CERT_DIR / "panel.domain"
    existing = stamp.read_text(encoding="utf-8").strip() if stamp.is_file() else ""
    if cert.is_file() and key.is_file() and existing == panel_domain:
        return
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-nodes",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            "3650",
            "-subj",
            f"/CN={panel_domain}",
            "-addext",
            f"subjectAltName=DNS:{panel_domain}",
        ],
        check=True,
        capture_output=True,
    )
    stamp.write_text(panel_domain, encoding="utf-8")
    logger.info("generated self-signed certificate for %s", panel_domain)


def fetch_options() -> dict[str, Any]:
    url = f"{CORE_URL}/api/plugins/{PLUGIN_NAME}/options"
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return {}
    values = data.get("values") if isinstance(data, dict) else None
    return values if isinstance(values, dict) else {}


def resolve_domains(values: dict[str, Any]) -> tuple[str, str | None]:
    panel_domain = normalize_domain(values.get("panel_domain"))
    return panel_domain, normalize_ssh_domain(values.get("ssh_domain"), panel_domain)


class MdnsAdvertiser:
    def __init__(self) -> None:
        self._zeroconf: Any | None = None
        self._infos: list[Any] = []
        self._hosts: tuple[str, ...] = ()
        self._ip = ""
        self._entries: list[tuple[str, str, str, int]] = []

    @staticmethod
    def _detect_ip() -> str:
        explicit = os.environ.get("WIREPOD_MDNS_IP", "").strip()
        if explicit:
            return explicit
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect(("8.8.8.8", 80))
                return str(sock.getsockname()[0])
        except OSError:
            return "127.0.0.1"

    def apply(self, panel_domain: str, ssh_domain: str | None) -> None:
        if MDNS_DISABLE:
            logger.warning("mDNS is disabled by WIREPOD_MDNS_DISABLE=1")
            return
        hosts = (ESCAPEPOD_DOMAIN, panel_domain, ssh_domain or "")
        if hosts == self._hosts:
            return
        try:
            from zeroconf import IPVersion, ServiceInfo, Zeroconf
        except ImportError as exc:
            logger.warning("zeroconf is not installed; skipping mDNS advertisement: %s", exc)
            return
        try:
            if self._zeroconf is None:
                self._zeroconf = Zeroconf(ip_version=IPVersion.V4Only)
            for info in self._infos:
                self._zeroconf.unregister_service(info)
            self._infos = []
            ip = self._detect_ip()
            self._ip = ip
            address = socket.inet_aton(ip)
            entries = [
                (ESCAPEPOD_DOMAIN, "_app-proto._tcp.local.", "escapepod", CHIPPER_TLS_PORT),
                (panel_domain, "_wirepod-panel._tcp.local.", "panel", 443),
            ]
            if ssh_domain:
                entries.append((ssh_domain, "_ssh._tcp.local.", "ssh", 22))
            self._entries = entries
            for host, service_type, instance, port in entries:
                info = ServiceInfo(
                    service_type,
                    f"{instance}.{service_type}",
                    addresses=[address],
                    port=port,
                    properties={"hostname": host},
                    server=f"{host}.",
                )
                self._zeroconf.register_service(info)
                self._infos.append(info)
                logger.info(
                    "mDNS registered: host=%s service=%s instance=%s port=%d address=%s",
                    host,
                    service_type,
                    instance,
                    port,
                    ip,
                )
            self._hosts = hosts
            logger.info(
                "advertising mDNS: %s (ip=%s)",
                ", ".join(host for host in hosts if host),
                ip,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            logger.warning("mDNS advertisement failed: %s", exc)

    def reannounce(self) -> None:
        if self._zeroconf is None or not self._infos:
            return
        try:
            update = getattr(self._zeroconf, "update_service", None)
            for info in self._infos:
                if callable(update):
                    update(info)
                else:
                    self._zeroconf.register_service(info, allow_name_change=True)
            logger.info(
                "mDNS re-announced: %s (ip=%s)",
                ", ".join(
                    f"{host}:{port}" for host, _service_type, _instance, port in self._entries
                ),
                self._ip,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            logger.warning("mDNS re-announce failed: %s", exc)

    def close(self) -> None:
        if self._zeroconf is not None:
            try:
                self._zeroconf.close()
            except OSError as exc:
                logger.warning("mDNS shutdown failed: %s", exc)


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path != "/health":
            self.send_response(404)
            self.end_headers()
            return
        body = json.dumps({"status": "ok", "plugin": PLUGIN_NAME}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        return


def start_health_server() -> None:
    host, _, port_text = HEALTH_ADDR.partition(":")
    try:
        server = HTTPServer((host, int(port_text)), HealthHandler)
    except OSError as exc:
        logger.warning("health server failed on %s: %s", HEALTH_ADDR, exc)
        return
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()


def apply_config(panel_domain: str, nginx_process: subprocess.Popen[bytes] | None) -> bool:
    ensure_certificate(panel_domain)
    config = render_nginx_config(panel_domain)
    changed = not NGINX_CONF.is_file() or NGINX_CONF.read_text(encoding="utf-8") != config
    if changed:
        NGINX_CONF.write_text(config, encoding="utf-8")
        if nginx_process is not None and nginx_process.poll() is None:
            subprocess.run(["nginx", "-s", "reload"], check=False, capture_output=True)
            logger.info("nginx reloaded for panel domain %s", panel_domain)
    return changed


def main() -> int:
    start_health_server()
    panel_domain, ssh_domain = resolve_domains(fetch_options())
    ensure_certificate(panel_domain)
    NGINX_CONF.write_text(render_nginx_config(panel_domain), encoding="utf-8")
    nginx_process = subprocess.Popen(["nginx", "-g", "daemon off;"])
    advertiser = MdnsAdvertiser()
    advertiser.apply(panel_domain, ssh_domain)
    logger.info(
        "wirepod-mdns started: panel=%s ssh=%s chipper_tls=%s chipper_http=%s wui=%s",
        panel_domain,
        ssh_domain or "-",
        CHIPPER_TLS_UPSTREAM,
        CHIPPER_HTTP_UPSTREAM,
        WUI_UPSTREAM,
    )

    stop = threading.Event()
    last_announce = time.monotonic()

    def handle_signal(signum: int, _frame: Any) -> None:
        logger.info("received signal %s, stopping", signum)
        stop.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    try:
        while not stop.wait(3.0):
            desired_panel, desired_ssh = resolve_domains(fetch_options())
            changed = False
            if desired_panel != panel_domain:
                logger.info("panel domain changed: %s -> %s", panel_domain, desired_panel)
                panel_domain = desired_panel
                apply_config(panel_domain, nginx_process)
                changed = True
            if desired_ssh != ssh_domain:
                logger.info("ssh domain changed: %s -> %s", ssh_domain, desired_ssh)
                ssh_domain = desired_ssh
                changed = True
            if changed:
                advertiser.apply(panel_domain, ssh_domain)
                last_announce = time.monotonic()
            elif time.monotonic() - last_announce >= 30.0:
                advertiser.reannounce()
                last_announce = time.monotonic()
            if nginx_process.poll() is not None:
                logger.error("nginx exited unexpectedly, restarting")
                nginx_process = subprocess.Popen(["nginx", "-g", "daemon off;"])
    finally:
        advertiser.close()
        if nginx_process.poll() is None:
            nginx_process.terminate()
            try:
                nginx_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                nginx_process.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
