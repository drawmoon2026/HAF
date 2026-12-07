"""Run the local file-sharing page and store uploads in one folder."""

from __future__ import annotations

import argparse
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, IPv4Network
import json
import os
from pathlib import Path
import re
import shutil
import socket
import tempfile
from typing import Final
from urllib.parse import parse_qs, quote, urlsplit

_DEFAULT_PORT: Final = 8788
_DEFAULT_PREFIX: Final = 24
_MAX_FILE_BYTES: Final = 64 * 1024 * 1024
_MAX_NOTE_BYTES: Final = 1024 * 1024
_CHUNK_BYTES: Final = 64 * 1024
_SOCKET_TIMEOUT_SEC: Final = 30
_INVALID_NAME_CHARS: Final = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_RESERVED_NAMES: Final = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])$", re.I)
_PAGE_DIR: Final = Path(__file__).resolve().parent / "dist"


def get_default_address() -> IPv4Address:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))
        return IPv4Address(probe.getsockname()[0])


def is_valid_filename(name: str) -> bool:
    return (
        0 < len(name) <= 180
        and not name.startswith(".")
        and not name.endswith((".", " "))
        and not _INVALID_NAME_CHARS.search(name)
        and not _RESERVED_NAMES.fullmatch(name.split(".", 1)[0].strip())
    )


def save_upload(staged_path: Path, destination: Path) -> Path:
    original_path = destination
    name_index = 1
    while True:
        try:
            # Publishing a hard link is atomic and fails if another upload won the name.
            os.link(staged_path, destination)
            return destination
        except FileExistsError:
            name_index += 1
            destination = original_path.with_name(
                f"{original_path.stem} ({name_index}){original_path.suffix}"
            )


class ShareServer(ThreadingHTTPServer):
    def __init__(self, address: IPv4Address, port: int, prefix: int, share_dir: Path) -> None:
        self.share_dir = share_dir
        self.network = IPv4Network((address, prefix), strict=False)
        super().__init__((str(address), port), ShareHandler)
        self.authority = f"{self.server_address[0]}:{self.server_address[1]}"

    def verify_request(self, request: socket.socket, client_address: tuple[str, int]) -> bool:
        return IPv4Address(client_address[0]) in self.network


class ShareHandler(BaseHTTPRequestHandler):
    server: ShareServer

    def setup(self) -> None:
        self.request.settimeout(_SOCKET_TIMEOUT_SEC)
        super().setup()

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def do_GET(self) -> None:
        if not self._has_local_host():
            return

        request_url = urlsplit(self.path)
        if request_url.path in ("/", "/index.html"):
            self._send_file(_PAGE_DIR / "index.html", "text/html; charset=utf-8")
        elif request_url.path == "/api/files":
            self._send_json(HTTPStatus.OK, self._list_files())
        elif request_url.path == "/api/download":
            name = parse_qs(request_url.query).get("name", [""])[0]
            self._send_download(name)
        elif request_url.path == "/sing-box-clash-lan.json":
            self._send_download("sing-box-clash-lan.json")
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if not self._has_local_host():
            return
        if self.headers.get("Origin") != f"http://{self.server.authority}":
            self.send_error(HTTPStatus.FORBIDDEN)
            return

        request_url = urlsplit(self.path)
        if request_url.path != "/api/files":
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        name = parse_qs(request_url.query).get("name", [""])[0].strip()
        is_note = self.headers.get_content_type() == "text/plain"
        if is_note:
            if not name:
                name = datetime.now().strftime("note-%Y%m%d-%H%M%S.txt")
            elif not Path(name).suffix:
                name += ".txt"
        if not is_valid_filename(name):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "文件名包含不支持的字符。"})
            return

        try:
            size_bytes = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.send_error(HTTPStatus.LENGTH_REQUIRED)
            return
        if size_bytes < 0:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        limit_bytes = _MAX_NOTE_BYTES if is_note else _MAX_FILE_BYTES
        if size_bytes > limit_bytes:
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"error": f"上传大小上限为 {limit_bytes // (1024 * 1024)} MiB。"},
            )
            return

        try:
            saved_path = self._save_body(name, size_bytes)
        except (ConnectionError, TimeoutError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "上传中断，请重试。"})
            return
        except OSError as error:
            self.log_error("Could not save upload: %s", error.strerror or type(error).__name__)
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "无法写入共享目录。"})
            return
        self._send_json(HTTPStatus.CREATED, {"name": saved_path.name})

    def _has_local_host(self) -> bool:
        if self.headers.get("Host") == self.server.authority:
            return True
        self.send_error(HTTPStatus.FORBIDDEN)
        return False

    def _list_files(self) -> list[dict[str, str | int]]:
        files: list[dict[str, str | int]] = []
        for path in self.server.share_dir.iterdir():
            if not is_valid_filename(path.name) or path.is_symlink() or not path.is_file():
                continue
            try:
                metadata = path.stat()
            except FileNotFoundError:
                continue
            files.append(
                {"name": path.name, "size": metadata.st_size, "modified": int(metadata.st_mtime)}
            )
        return sorted(files, key=lambda item: int(item["modified"]), reverse=True)

    def _save_body(self, name: str, size_bytes: int) -> Path:
        staged = tempfile.NamedTemporaryFile(
            dir=self.server.share_dir, prefix=".upload-", delete=False
        )
        staged_path = Path(staged.name)
        try:
            with staged:
                remaining_bytes = size_bytes
                while remaining_bytes:
                    block = self.rfile.read(min(remaining_bytes, _CHUNK_BYTES))
                    if not block:
                        raise ConnectionError("Incomplete upload")
                    staged.write(block)
                    remaining_bytes -= len(block)
            return save_upload(staged_path, self.server.share_dir / name)
        finally:
            staged_path.unlink(missing_ok=True)

    def _send_download(self, name: str) -> None:
        if not is_valid_filename(name):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        path = self.server.share_dir / name
        if path.is_symlink() or not path.is_file() or path.resolve().parent != self.server.share_dir:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        disposition = f"attachment; filename*=UTF-8''{quote(name)}"
        self._send_file(path, "application/octet-stream", disposition)

    def _send_file(self, path: Path, content_type: str, disposition: str = "") -> None:
        try:
            file = path.open("rb")
        except FileNotFoundError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        with file:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(os.fstat(file.fileno()).st_size))
            if disposition:
                self.send_header("Content-Disposition", disposition)
            self.end_headers()
            shutil.copyfileobj(file, self.wfile, _CHUNK_BYTES)

    def _send_json(self, status: HTTPStatus, payload: object) -> None:
        content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", type=IPv4Address, help="IPv4 address of the LAN adapter")
    parser.add_argument("--port", type=int, default=_DEFAULT_PORT)
    parser.add_argument("--prefix", type=int, default=_DEFAULT_PREFIX)
    parser.add_argument("--directory", type=Path, default=_PAGE_DIR.parent / "shared")
    args = parser.parse_args()

    try:
        address = args.bind if args.bind is not None else get_default_address()
        if address.is_unspecified or not address.is_private or address.is_link_local:
            parser.error("Choose a private LAN IPv4 address with --bind.")
        share_dir = args.directory.resolve()
        share_dir.mkdir(parents=True, exist_ok=True)
        with ShareServer(address, args.port, args.prefix, share_dir) as server:
            print(f"Open in a browser: http://{server.authority}/", flush=True)
            print(f"Shared folder: {share_dir}", flush=True)
            print("Press Ctrl+C to stop.", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("Stopped.")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not start the share: {error}\n")


if __name__ == "__main__":
    main()
