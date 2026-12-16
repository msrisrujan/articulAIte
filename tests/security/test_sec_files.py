"""Security regression suite, part 3: files, paths and programs (spec 13, 16).

Threats covered here: path traversal through ids, names and manifests, uploads that are
not what they claim, links that could make the app fetch something (SSRF), and text that
could end up in a command line.
"""

from __future__ import annotations

import ast
import json
import shutil
import socket
from pathlib import Path
from urllib.parse import quote

import pytest
from conftest import drain
from knowledge_support import docx_bytes
from tests_support import answer_text, silent_wav, start_session

from app.audio import media
from app.audio.storage import KEY_RE, MediaStore
from app.services import backup as backup_service
from app.services.backup import BackupError

pytestmark = pytest.mark.security

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "backend" / "app"
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def test_stored_files_are_named_by_the_app_and_a_name_from_outside_is_never_a_path(tmp_path, settings):
    store = MediaStore(tmp_path / "media")
    for key in (store.new_key("orig"), store.new_key("wav")):
        assert KEY_RE.fullmatch(key) and store.path_for(key).parent == store.root
    for bad in (
        "../articulaite.sqlite3",
        "..\\articulaite.sqlite3",
        "/etc/passwd",
        "a/b.wav",
        "0" * 32 + ".wav/../../x",
        "0" * 32 + ".exe",
        "0" * 31 + ".wav",
        "0" * 32 + ".wav\n",
        "",
        ".",
        "..",
    ):
        with pytest.raises(ValueError):
            store.path_for(bad)
        with pytest.raises(ValueError):
            store.delete(bad)
    with pytest.raises(ValueError):
        store.new_key("../x")


def test_a_backup_name_or_manifest_cannot_reach_outside_its_folder(client, settings, tmp_path):
    s = start_session(client)
    answer_text(client, s["turns"][0]["id"])
    drain(client)
    made = client.post("/api/v1/backups", json={}).json()
    name = made["backups"][0]["name"]
    folder = Path(made["folder"]) / name
    keep = settings.data_dir / "keep-me"
    keep.mkdir()
    (keep / "note.txt").write_text("mine")
    # Sent percent-encoded, so the name arrives as written instead of being tidied on the way.
    for bad in ("..", "../keep-me", "keep-me", f"{name}/..", f"../backups/{name}", f"./{name}", "/tmp", "."):
        r = client.delete(f"/api/v1/backups/{quote(bad, safe='')}", params={"confirm": "true"})
        assert r.status_code in (400, 404, 405, 422), (bad, r.status_code)
        with pytest.raises(BackupError):
            backup_service.delete_backup(settings, bad)
    assert (keep / "note.txt").read_text() == "mine" and folder.is_dir() and settings.db_path.is_file()

    def tampered(i, path):
        target = tmp_path / f"copy{i}"
        shutil.copytree(folder, target)
        manifest = json.loads((target / "manifest.json").read_text())
        manifest["files"].append({"path": path, "bytes": 4, "sha256": "0" * 64})
        (target / "manifest.json").write_text(json.dumps(manifest))
        return target

    outside = tmp_path / "outside.txt"
    outside.write_text("mine")
    for i, path in enumerate(
        (
            "../outside.txt",
            str(outside),
            "media/../../outside.txt",
            "media/../articulaite.sqlite3",
            "local-token",
            "a.py",
        )
    ):
        with pytest.raises(BackupError) as err:
            backup_service.restore_backup(tampered(i, path), tmp_path / f"restored{i}")
        assert err.value.code == "bad_manifest", path
        assert not (tmp_path / f"restored{i}").exists()
    assert outside.read_text() == "mine"


def test_an_uploaded_file_name_is_a_label_and_nothing_is_written_for_a_document(client, settings):
    before = sorted(p.relative_to(settings.data_dir).as_posix() for p in settings.data_dir.rglob("*"))
    text = b"Queues with redelivery give at-least-once delivery, so a consumer must be idempotent."
    names = ("../../../etc/cron.d/evil.txt", "..\\..\\windows\\evil.txt", "/abs/evil.txt", "a/b/c.md")
    for i, name in enumerate(names):
        r = client.post("/api/v1/sources/upload", params={"filename": name}, content=text + str(i).encode())
        assert r.status_code == 201, (name, r.text)
        kept = r.json()["original_name"]
        assert "/" not in kept and "\\" not in kept and ".." not in kept, kept
    hidden = client.post("/api/v1/sources/upload", params={"filename": "notes.txt\x00.exe"}, content=text)
    assert hidden.status_code == 415  # the type is read from the real end of the name
    after = sorted(p.relative_to(settings.data_dir).as_posix() for p in settings.data_dir.rglob("*"))
    assert [p for p in after if p not in before and not p.startswith("articulaite.sqlite3")] == []
    # A file is what its bytes say it is, never what its name or a header claims.
    exe = client.post(
        "/api/v1/sources/upload", params={"filename": "notes.pdf"}, content=b"MZ\x90\x00 not a pdf"
    )
    assert exe.status_code == 422 and exe.json()["code"] == "invalid_document"
    script = client.post(
        "/api/v1/sources/upload", params={"filename": "run.sh"}, content=b"#!/bin/sh\nrm -rf ~\n"
    )
    assert script.status_code == 415 and script.json()["code"] == "unsupported_type"
    # A Word file that points at something outside itself is read as text only.
    external = docx_bytes(
        [("Quarterly plan for the data platform team.", None)],
        extra={
            "word/_rels/document.xml.rels": (
                b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Id="r1" Type="x" Target="http://169.254.169.254/latest/meta-data/" '
                b'TargetMode="External"/></Relationships>'
            )
        },
    )
    ok = client.post("/api/v1/sources/upload", params={"filename": "plan.docx"}, content=external)
    assert ok.status_code == 201 and "169.254" not in json.dumps(ok.json())


def test_a_link_is_a_label_the_app_stores_and_never_opens(client, monkeypatch):
    opened: list[object] = []

    def refuse(self, address, *a, **k):
        opened.append(address)
        raise AssertionError(f"the app tried to open a connection to {address!r}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    text = "Standard queues provide at-least-once delivery, so consumers must be idempotent. " * 2
    for i, url in enumerate(
        (
            "http://169.254.169.254/latest/meta-data/iam/security-credentials/",
            "http://127.0.0.1:8765/api/v1/local-token",
            "http://localhost:22/",
            "https://example.com/redirect?to=http://10.0.0.1/",
        )
    ):
        r = client.post(
            "/api/v1/sources/text", json={"title": f"Guide {i}", "text": text + str(i), "url": url}
        )
        assert r.status_code == 201, r.text
        source = r.json()
        assert source["url"] == url
        assert client.post(f"/api/v1/sources/{source['id']}/approve").status_code == 200
        assert client.put(f"/api/v1/sources/{source['id']}", json={"url": url + "x"}).status_code == 200
    assert client.get("/api/v1/sources/search", params={"q": "idempotent"}).json()["hits"]
    s = start_session(client)
    answer_text(client, s["turns"][0]["id"])
    drain(client)
    assert opened == []
    # Only web links are accepted as labels at all.
    for bad in (
        "file:///etc/passwd",
        "javascript:alert(1)",
        "data:text/html,<script>1</script>",
        "ftp://x/y",
        "//x",
    ):
        r = client.post("/api/v1/sources/text", json={"title": "x", "text": text + bad, "url": bad})
        assert r.status_code == 422 and r.json()["code"] == "invalid_url", bad


def _imports(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def test_the_app_has_no_code_that_fetches_an_address_or_runs_a_shell():
    """There is no URL import, so the SSRF answer is that nothing in the app can fetch at all."""
    network = ("httpx", "requests", "aiohttp", "urllib.request", "urllib3", "http.client", "socket", "ftplib")
    network += ("smtplib", "websockets", "pycurl", "anthropic", "openai")
    # The one exception (ADR 0012): the API gateway uses the provider's own client to reach
    # the model endpoint the user configured. It fetches nothing else.
    model_clients = {"agents/gateway/api_adapter.py": {"anthropic", "openai"}}
    launchers: dict[str, set[str]] = {}
    for path in sorted(APP.rglob("*.py")):
        name = path.relative_to(APP).as_posix()
        used = _imports(path) - model_clients.get(name, set())
        assert not [m for m in used if any(m == n or m.startswith(n + ".") for n in network)], name
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                called = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                on = getattr(f.value, "id", "") if isinstance(f, ast.Attribute) else ""
                assert (on, called) not in (("os", "system"), ("os", "popen")), (name, called)
                assert called != "create_subprocess_shell", name
                assert not (isinstance(f, ast.Name) and called in ("eval", "exec", "compile")), (name, called)
                assert not any(
                    k.arg == "shell" and getattr(k.value, "value", None) is not False for k in node.keywords
                ), name
                if called in ("create_subprocess_exec", "Popen", "run", "check_output", "check_call", "call"):
                    owner = f.value if isinstance(f, ast.Attribute) else None
                    module = getattr(owner, "attr", None) or getattr(owner, "id", "")
                    if module in ("subprocess", "asyncio") or called == "create_subprocess_exec":
                        launchers.setdefault(name, set()).add(called)
        assert "pickle" not in used and "marshal" not in used and "shelve" not in used, name
    # Two places start a program, each with a fixed argument list: ffmpeg/ffprobe for a
    # recording, and the bundled Claude Code binary for `auth status`.
    assert launchers == {
        "audio/media.py": {"create_subprocess_exec"},
        "services/health.py": {"create_subprocess_exec"},
    }


@needs_ffmpeg
def test_nothing_from_a_request_reaches_a_command_line(client, settings, monkeypatch):
    seen: list[list[str]] = []
    real = media._run

    async def spy(argv, timeout):
        seen.append(list(argv))
        return await real(argv, timeout)

    monkeypatch.setattr(media, "_run", spy)
    s = start_session(client)
    hostile = "audio/wav; $(touch /tmp/articulaite-pwned) `id` | cat /etc/passwd; -i /etc/passwd"
    r = client.post(
        f"/api/v1/turns/{s['turns'][0]['id']}/attempts/audio?filename=-i%20/etc/passwd",
        content=silent_wav(),
        headers={"content-type": hostile, "x-file-name": "; rm -rf ~"},
    )
    assert r.status_code == 202, r.text
    drain(client)
    assert client.get(f"/api/v1/attempts/{r.json()['id']}").json()["status"] in ("EVALUATED", "TRANSCRIBED")
    assert len(seen) >= 2  # ffprobe, then ffmpeg
    media_dir = str(settings.media_dir)
    for argv in seen:
        assert Path(argv[0]).name in ("ffprobe", "ffmpeg")
        assert argv[argv.index("-protocol_whitelist") + 1] == "file"
        for arg in argv[1:]:
            assert "pwned" not in arg and "passwd" not in arg and "rm -rf" not in arg, argv
            if arg.startswith("file:"):
                path = Path(arg.removeprefix("file:"))
                assert str(path.parent) == media_dir and KEY_RE.fullmatch(path.name), arg
            else:
                assert "/" not in arg or arg == "0:a:0", arg  # a flag or a fixed value, never a path
    assert not Path("/tmp/articulaite-pwned").exists()


@needs_ffmpeg
def test_an_upload_that_points_at_other_files_is_not_read_as_a_recording(client, settings):
    """A playlist is a text file that tells a media tool to open other files or addresses."""
    secret = settings.data_dir / "local-token"
    playlists = (
        f"#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:0\n#EXTINF:10.0,\nfile://{secret}\n#EXT-X-ENDLIST\n",
        f"#EXTM3U\n#EXTINF:10.0,\nconcat:{secret}|{settings.db_path}\n#EXT-X-ENDLIST\n",
        "#EXTM3U\n#EXTINF:10.0,\nhttp://169.254.169.254/latest/meta-data/\n#EXT-X-ENDLIST\n",
        f"ffconcat version 1.0\nfile '{secret}'\n",
    )
    for i, body in enumerate(playlists):
        s = start_session(client)
        r = client.post(
            f"/api/v1/turns/{s['turns'][0]['id']}/attempts/audio",
            content=body.encode(),
            headers={"content-type": "application/vnd.apple.mpegurl"},
        )
        assert r.status_code == 202, r.text
        drain(client)
        a = client.get(f"/api/v1/attempts/{r.json()['id']}").json()
        assert a["status"] == "FAILED" and a["transcript"] is None, (i, a["status"], a["error_code"])
        assert a["error_code"] in ("invalid_media", "no_audio", "normalize_failed"), (i, a["error_code"])
        assert secret.read_text() not in json.dumps(a)
