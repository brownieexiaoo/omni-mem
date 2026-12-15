#!/usr/bin/env python3
"""Static read-only HTML dashboard builder with optional loopback live refresh.

Zero third-party dependencies (Python 3 stdlib only). Strictly read-only on
vault contents, never reads secrets (.env / credentials), and never embeds
external CDNs or remote fonts.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import http.server
import json
import os
import stat
import sys
import tempfile
import threading
import unicodedata
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import parse_qs, unquote

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from omni_mem_core import (  # noqa: E402
    _checked_path,
    _directory_fd,
    _files,
    build_snapshot,
    is_forbidden_name,
    is_forbidden_path,
    is_safe_regular_stat,
    parse_ledger,
    resolve_root,
    safe_read_bytes,
)

PAYLOAD_PLACEHOLDER = "__OMNI_MEM_PAYLOAD__"
META_CSP_STATIC = (
    "default-src 'none'; "
    "style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; "
    "img-src data:; "
    "base-uri 'none'; "
    "form-action 'none';"
)
META_CSP_LIVE = (
    "default-src 'none'; "
    "connect-src 'self'; "
    "style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; "
    "img-src data:; "
    "base-uri 'none'; "
    "form-action 'none';"
)
DEFAULT_TEMPLATE_PATH = REPO_ROOT / "dashboard" / "template.html"
DEFAULT_DEMO_ROOT = REPO_ROOT / "demo" / "vault"
DEFAULT_DEMO_TODAY = dt.date(2026, 12, 9)


def default_out_path() -> Path:
    cache_home = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(cache_home) / "omni-mem" / "dashboard" / "index.html"


def __getattr__(name: str):
    if name == "DEFAULT_OUT_PATH":
        return default_out_path()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


DEFAULT_PORT = 8765
DEFAULT_POLL_MS = 4000
SNAPSHOT_API = "/api/snapshot"
VAULT_PROTECTED_FILES = {"AGENTS.md", "profile.md", "ledger.md", "inbox.md"}
VAULT_PROTECTED_NAMES = {name.casefold() for name in VAULT_PROTECTED_FILES}
VAULT_PROTECTED_DIRS = {"playbooks", "weekly", "archive", "telemetry"}


def parse_iso_date(value: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid --today date {value!r}; expected YYYY-MM-DD"
        ) from exc


def serialize_json_for_html(data: object) -> str:
    """Serialize JSON safely for inline <script> injection.

    Escapes '</' as '<\\/' so closing </script> tags can never break out,
    and neutralizes HTML comment openers and JS line separators.
    """
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("</", r"<\/")
        .replace("<!--", r"\u003c!--")
        .replace("\u2028", r"\u2028")
        .replace("\u2029", r"\u2029")
    )


def _path_key(path: Path) -> Path:
    # Also guard case and Unicode aliases on case-insensitive macOS volumes.
    return Path(unicodedata.normalize("NFD", str(path)).casefold())


def _local_roots(root: str | Path | None) -> tuple[Path, ...]:
    # An explicit --root does not unprotect the configured or default vault.
    roots = [resolve_root(), resolve_root(Path.home() / ".omni-mem"), REPO_ROOT]
    if root is not None:
        roots.append(resolve_root(root))
    return tuple(dict.fromkeys(roots))


def _validate_output_target(
    path: Path,
    *,
    protected_roots: tuple[Path, ...] = (),
    protected_files: tuple[Path, ...] = (),
) -> Path:
    raw = Path(path).expanduser()
    if is_forbidden_path(raw):
        raise ValueError(f"Refusing to write to forbidden path: {raw}")
    target = _checked_path(raw.parent) / raw.name
    if not raw.name:
        raise ValueError(f"Refusing to overwrite directory: {raw}")
    try:
        with _directory_fd(target.parent) as fd:
            info = os.stat(target.name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(f"Refusing to write through output symlink: {target}")
        if not is_safe_regular_stat(info):
            raise ValueError(f"Refusing to overwrite a non-regular or linked output: {target}")

    key = _path_key(target)
    for pfile in protected_files:
        if key == _path_key(_checked_path(pfile)):
            raise ValueError(f"Refusing to overwrite protected input file: {target}")
    for vroot in protected_roots:
        root = resolve_root(vroot)
        resolved_root = _path_key(root)
        if key == resolved_root:
            raise ValueError(f"Refusing to overwrite vault root: {target}")
        if key.is_relative_to(resolved_root):
            rel = key.relative_to(resolved_root)
            if len(rel.parts) == 1 and rel.parts[0] in VAULT_PROTECTED_NAMES:
                raise ValueError(f"Refusing to overwrite vault input file: {target}")
            if rel.parts and rel.parts[0] in VAULT_PROTECTED_DIRS:
                raise ValueError(f"Refusing to write inside vault input directory: {target}")
        # A vault input may itself be a symlink to an otherwise innocuous name.
        for name in VAULT_PROTECTED_FILES | VAULT_PROTECTED_DIRS:
            source = root / name
            if source.is_symlink() and key.is_relative_to(_path_key(_checked_path(source))):
                raise ValueError(f"Refusing to overwrite a linked vault input: {target}")
    return target


@contextmanager
def _stage_output(target: Path, content: str, mode: int):
    """Publish only after all destinations have been staged successfully."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.chmod(tmp_path, mode)
        yield
        os.replace(tmp_path, target)
    except BaseException:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def _vault_directory(path: str | Path) -> Path | None:
    try:
        resolved = _checked_path(Path(path))
        with _directory_fd(resolved):
            return resolved
    except (OSError, ValueError, RuntimeError):
        return None


def _check_demo_tree(directory: Path) -> None:
    # Do not follow links, including links inside an otherwise genuine fixture.
    with _directory_fd(directory) as fd, os.scandir(fd) as entries:
        for entry in entries:
            if is_forbidden_name(entry.name):
                raise ValueError("Forbidden name in demo fixture")
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                _check_demo_tree(directory / entry.name)
            elif not is_safe_regular_stat(info):
                raise ValueError("Demo fixture must contain only unlinked regular files")


def _demo_directory(
    demo_root: str | Path | None, *, demo_only: bool, root: str | Path | None
) -> Path | None:
    if not demo_only:
        return _vault_directory(demo_root) if demo_root is not None else None
    if demo_root is None:
        raise FileNotFoundError("Demo vault directory not specified")
    demo = Path(demo_root).expanduser().absolute()
    if demo != DEFAULT_DEMO_ROOT or _checked_path(demo) != demo:
        raise ValueError("--demo-only requires the bundled demo/vault without symlinks")

    demo_key = _path_key(demo)
    repo_key = _path_key(REPO_ROOT)
    for local in _local_roots(root):
        # The public sync builds from a repo that is itself OMNI_MEM_DIR.
        local_key = _path_key(local)
        if (
            local_key.is_relative_to(demo_key)
            or (demo_key.is_relative_to(local_key) and local_key != repo_key)
            or (local.exists() and demo.samefile(local))
        ):
            raise ValueError("Demo fixture overlaps a local vault")
    _check_demo_tree(demo)
    return demo


def _file_fingerprint(
    path: Path, *, root: Path | None = None
) -> tuple[int, int, int, int] | None:
    try:
        resolved = _checked_path(path)
        if root is not None and not resolved.is_relative_to(root):
            return None
        with _directory_fd(resolved.parent) as fd:
            info = os.stat(resolved.name, dir_fd=fd, follow_symlinks=False)
    except (OSError, ValueError, RuntimeError):
        return None
    if is_safe_regular_stat(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns
    return None


def compute_vault_fingerprint(
    root: Path, *, include_ledger_paths: bool = False
) -> str:
    """Fingerprint snapshot inputs (and optionally ledger project existence)."""
    root = resolve_root(root)
    files = [root / name for name in sorted(VAULT_PROTECTED_FILES)]
    for directory, pattern in (
        ("archive", "*"),
        ("playbooks", "*.md"),
        ("telemetry", "events-*.jsonl"),
        ("weekly", "*.md"),
    ):
        files.extend(_files(root / directory, pattern, root=root))

    digest = hashlib.sha256()
    for path in files:
        identity = _file_fingerprint(path, root=root)
        if identity is not None:
            entry = (path.relative_to(root).as_posix(), *identity)
            digest.update(json.dumps(entry, separators=(",", ":")).encode("ascii"))
    if include_ledger_paths:
        ledger = parse_ledger(root, dt.date.today(), check_paths=True)
        path_states = [[p["project_key"], p["status"] != "broken"] for p in ledger["projects"]]
        digest.update(
            json.dumps(["__ledger_paths__", path_states], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
    return digest.hexdigest()


def build_payload(
    *,
    root: str | Path | None = None,
    demo_root: str | Path | None = DEFAULT_DEMO_ROOT,
    default_mode: str = "local",
    demo_only: bool = False,
    today: dt.date | None = None,
    demo_today: dt.date | None = None,
    live_api: str | None = None,
    poll_interval_ms: int = DEFAULT_POLL_MS,
    include_explicit_hits: bool = False,
) -> tuple[dict, dict]:
    """Build the dashboard bundle payload and primary snapshot.

    In --demo-only mode, local vault paths are checked only as metadata.
    The bundled synthetic demo uses DEFAULT_DEMO_TODAY unless overridden via demo_today.
    Returns (payload, primary_snapshot).
    """
    if default_mode not in {"local", "demo"}:
        raise ValueError(f"Invalid default_mode: {default_mode!r}")

    demo_path = _demo_directory(demo_root, demo_only=demo_only, root=root)
    effective_demo_today = demo_today if demo_today is not None else (
        today if (demo_only and today is not None) else DEFAULT_DEMO_TODAY
    )

    snapshots: dict[str, dict] = {}
    if not demo_only:
        snapshots["local"] = build_snapshot(
            resolve_root(root),
            today=today,
            source_label="local",
            check_paths=True,
            redact_root=False,
            include_explicit_hits=include_explicit_hits,
        )

    if demo_path is not None:
        snapshots["demo"] = build_snapshot(
            demo_path,
            today=effective_demo_today,
            source_label="demo",
            check_paths=False,
            redact_root=True,
            include_explicit_hits=include_explicit_hits,
        )
    elif default_mode == "demo":
        raise FileNotFoundError(
            f"Demo vault directory not found for --default-mode demo: {demo_root}"
        )

    effective_mode = "demo" if demo_only else default_mode
    payload = {
        "schema_version": "omni-mem-dashboard/v1",
        "demo_only": demo_only,
        "default_mode": effective_mode,
        "live_api": live_api,
        "poll_interval_ms": poll_interval_ms,
        "snapshots": snapshots,
    }
    primary_snapshot = snapshots[effective_mode]
    return payload, primary_snapshot


def render_dashboard_html(
    payload: dict, template_path: Path = DEFAULT_TEMPLATE_PATH
) -> str:
    """Inject serialized JSON payload safely into the HTML template."""
    raw = safe_read_bytes(template_path)
    if raw is None:
        raise FileNotFoundError(f"Unable to read dashboard template: {template_path}")
    template = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    if PAYLOAD_PLACEHOLDER not in template:
        raise ValueError(
            f"Template {template_path} is missing placeholder {PAYLOAD_PLACEHOLDER}"
        )
    target_meta_csp = META_CSP_LIVE if payload.get("live_api") else META_CSP_STATIC
    if META_CSP_STATIC in template:
        template = template.replace(META_CSP_STATIC, target_meta_csp, 1)
    elif META_CSP_LIVE in template:
        template = template.replace(META_CSP_LIVE, target_meta_csp, 1)
    serialized = serialize_json_for_html(payload)
    return template.replace(PAYLOAD_PLACEHOLDER, serialized, 1)


def _allowed_loopback_hosts(server_port: int) -> set[str]:
    hosts = {
        f"127.0.0.1:{server_port}",
        f"localhost:{server_port}",
        f"[::1]:{server_port}",
    }
    if server_port == 80:
        hosts.update({"127.0.0.1", "localhost", "[::1]"})
    return hosts


def _etag_matches(header: str, etag: str) -> bool:
    # Keep the quotes when comparing so a substring of another tag cannot match.
    return header.strip() == "*" or any(
        tag.strip().removeprefix("W/") == etag for tag in header.split(",")
    )


def create_read_only_server(
    html_path: Path,
    port: int = DEFAULT_PORT,
    *,
    root: str | Path | None = None,
    demo_root: str | Path | None = DEFAULT_DEMO_ROOT,
    default_mode: str = "local",
    demo_only: bool = False,
    today: dt.date | None = None,
    demo_today: dt.date | None = None,
    template_path: Path | None = None,
    poll_ms: int = DEFAULT_POLL_MS,
    out_name: str | None = None,
) -> http.server.ThreadingHTTPServer:
    """Serve live snapshots when given a root, template, or demo-only mode."""
    live = root is not None or template_path is not None or demo_only
    template = template_path if template_path is not None else DEFAULT_TEMPLATE_PATH
    static_html = None if live else _checked_path(Path(html_path))
    served_name = out_name or (static_html or Path(html_path)).name
    allowed_paths = {"/", "/index.html", f"/{served_name}"}
    cache_lock = threading.Lock()
    cache_key = None
    cache: tuple[str, bytes, bytes] | None = None

    def live_response(*, force: bool = False) -> tuple[str, bytes, bytes]:
        nonlocal cache_key, cache
        with cache_lock:
            date = dt.date.today()
            local_root = None if demo_only else resolve_root(root)
            demo_path = _demo_directory(demo_root, demo_only=demo_only, root=root)
            key = (
                date,
                compute_vault_fingerprint(local_root, include_ledger_paths=True)
                if local_root is not None
                else None,
                compute_vault_fingerprint(demo_path) if demo_path is not None else None,
                _file_fingerprint(template),
            )
            if force or cache is None or key != cache_key:
                payload, _ = build_payload(
                    root=root,
                    demo_root=demo_path,
                    default_mode=default_mode,
                    demo_only=demo_only,
                    today=today if demo_only else today or date,
                    demo_today=demo_today,
                    live_api=SNAPSHOT_API,
                    poll_interval_ms=poll_ms,
                )
                payload_json = json.dumps(
                    payload, ensure_ascii=False, separators=(",", ":")
                ).encode("utf-8")
                html = render_dashboard_html(payload, template).encode("utf-8")
                etag = f'"{hashlib.sha256(payload_json).hexdigest()}"'
                cache = (etag, payload_json, html)
                cache_key = key
            return cache

    connect_src = "connect-src 'self'; " if live else ""
    csp_header = (
        "default-src 'none'; "
        f"{connect_src}"
        "style-src 'unsafe-inline'; "
        "script-src 'unsafe-inline'; "
        "img-src data:; "
        "base-uri 'none'; "
        "form-action 'none'; "
        "frame-ancestors 'none'"
    )

    class ReadOnlyDashboardHandler(http.server.BaseHTTPRequestHandler):
        def _host_allowed(self) -> bool:
            hosts = self.headers.get_all("Host") or []
            if len(hosts) != 1:
                return False
            authority = hosts[0].strip().lower()
            return authority in _allowed_loopback_hosts(self.server.server_port)

        def parse_request(self) -> bool:
            if not super().parse_request():
                return False
            if self.command not in {"GET", "HEAD"}:
                self.send_response(405)
                self.send_header("Allow", "GET, HEAD")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return False
            if not self._host_allowed():
                self.send_error(403, "Forbidden Host")
                return False
            return True

        def _send_dashboard(self, *, head_only: bool) -> None:
            path, _, query = self.path.split("#", 1)[0].partition("?")
            req_path = unquote(path)
            is_api = live and req_path == SNAPSHOT_API
            if not is_api and req_path not in allowed_paths:
                self.send_error(404, "Not Found")
                return

            force_refresh = "1" in parse_qs(query).get("force", ())
            etag = None
            content_type = "text/html; charset=utf-8"
            try:
                if static_html is not None:
                    body = safe_read_bytes(static_html)
                    if body is None:
                        raise FileNotFoundError
                else:
                    snapshot_etag, payload_json, html = live_response(force=force_refresh)
                    if is_api:
                        etag = snapshot_etag
                        body = payload_json
                        content_type = "application/json; charset=utf-8"
                    else:
                        body = html
            except (OSError, ValueError):
                self.send_error(500, "Unable to read dashboard")
                return

            if (
                etag is not None
                and not force_refresh
                and any(
                    _etag_matches(header, etag)
                    for header in self.headers.get_all("If-None-Match", ())
                )
            ):
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return

            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if etag is not None:
                self.send_header("ETag", etag)
            else:
                self.send_header("Content-Security-Policy", csp_header)
            self.end_headers()
            if not head_only:
                self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            self._send_dashboard(head_only=False)

        def do_HEAD(self) -> None:  # noqa: N802
            self._send_dashboard(head_only=True)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            sys.stderr.write(f"[omni-mem dashboard] {format % args}\n")

    class LoopbackThreadingHTTPServer(http.server.ThreadingHTTPServer):
        allow_reuse_address = True

    return LoopbackThreadingHTTPServer(("127.0.0.1", port), ReadOnlyDashboardHandler)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build the read-only static HTML dashboard for omni-mem."
    )
    parser.add_argument(
        "--root",
        default=None,
        help="Path to local omni-mem vault (default: OMNI_MEM_DIR or ~/.omni-mem).",
    )
    parser.add_argument(
        "--demo-root",
        default=str(DEFAULT_DEMO_ROOT),
        help="Path to synthetic demo vault (--demo-only requires the bundled repo_root/demo/vault).",
    )
    parser.add_argument(
        "-o",
        "--out",
        default=None,
        help=(
            "Output HTML file path (default: "
            "$XDG_CACHE_HOME/omni-mem/dashboard/index.html, or "
            "~/.cache/omni-mem/dashboard/index.html)."
        ),
    )
    parser.add_argument(
        "--json-out",
        default=None,
        help="Optional path to write the atomic JSON snapshot.",
    )
    parser.add_argument(
        "--default-mode",
        choices=("local", "demo"),
        default="local",
        help="Initial data source shown in the dashboard (default: local).",
    )
    parser.add_argument(
        "--demo-only",
        action="store_true",
        help="Build ONLY with redacted demo snapshot and zero local data (safe for GitHub Pages).",
    )
    parser.add_argument(
        "--today",
        type=parse_iso_date,
        default=None,
        help="Optional YYYY-MM-DD date override for local snapshots (and --demo-only).",
    )
    parser.add_argument(
        "--demo-today",
        type=parse_iso_date,
        default=None,
        help=f"Optional YYYY-MM-DD reference date for the synthetic demo vault (default: {DEFAULT_DEMO_TODAY.isoformat()}).",
    )
    parser.add_argument(
        "--include-ack-hits",
        action="store_true",
        help="Opt-in: include validated local ack_rules hit dates in forgetting calculations.",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Serve live dashboard snapshots on a read-only HTTP server bound to 127.0.0.1.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Port for --serve on 127.0.0.1 (default: {DEFAULT_PORT}).",
    )
    parser.add_argument(
        "--poll-ms",
        type=int,
        default=DEFAULT_POLL_MS,
        help=f"Live refresh interval in milliseconds for --serve (default: {DEFAULT_POLL_MS}).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.port < 1 or args.port > 65535:
        parser.error("--port must be between 1 and 65535")
    if args.poll_ms < 1000:
        parser.error("--poll-ms must be at least 1000")

    demo_root_path = Path(args.demo_root) if args.demo_root else None
    build_options = dict(
        root=args.root,
        demo_root=demo_root_path,
        default_mode=args.default_mode,
        demo_only=args.demo_only,
        today=args.today,
        demo_today=args.demo_today,
        include_explicit_hits=args.include_ack_hits,
    )
    payload, primary_snapshot = build_payload(**build_options)

    protected_roots = _local_roots(args.root)
    demo_vault = _vault_directory(demo_root_path) if demo_root_path is not None else None
    if demo_vault is not None:
        protected_roots += (demo_vault,)

    def output_target(path: str) -> Path:
        return _validate_output_target(
            Path(path), protected_roots=protected_roots, protected_files=(DEFAULT_TEMPLATE_PATH,)
        )

    out_path = output_target(args.out if args.out is not None else default_out_path())
    json_path = output_target(args.json_out) if args.json_out is not None else None
    if json_path is not None:
        html_key, json_key = _path_key(out_path), _path_key(json_path)
        if html_key.is_relative_to(json_key) or json_key.is_relative_to(html_key):
            raise ValueError("HTML and JSON output paths must be distinct and non-overlapping")

    file_mode = 0o644 if args.demo_only else 0o600
    html_output = render_dashboard_html(payload, DEFAULT_TEMPLATE_PATH)
    with ExitStack() as outputs:
        outputs.enter_context(_stage_output(out_path, html_output, file_mode))
        if json_path is not None:
            json_text = json.dumps(primary_snapshot, ensure_ascii=False, indent=2) + "\n"
            outputs.enter_context(_stage_output(json_path, json_text, file_mode))

    mode_desc = "demo-only" if args.demo_only else f"default={payload['default_mode']}"
    print(f"Built omni-mem dashboard ({mode_desc}) -> {out_path}")
    if json_path is not None:
        print(f"Wrote JSON snapshot -> {json_path}")

    if args.serve:
        server = create_read_only_server(
            out_path,
            port=args.port,
            template_path=DEFAULT_TEMPLATE_PATH,
            poll_ms=args.poll_ms,
            out_name=out_path.name,
            **build_options,
        )
        host, port = server.server_address
        print(
            f"Serving read-only dashboard at http://{host}:{port}/ "
            "(live refresh enabled; Ctrl+C to stop)"
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped dashboard server.")
        finally:
            server.server_close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
