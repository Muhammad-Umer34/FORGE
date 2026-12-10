"""Previews and sharing (D-256, D-276): several previews run at once, one per request, each on its own port; while
scripts/share.py runs each preview gets its own public address; without the file nothing is public."""
import json
import subprocess

import pytest

from agents import preview


def _preview(port, request_id="req_share"):
    return preview.Preview(request_id, preview.bw.ROOT, port, subprocess.Popen.__new__(subprocess.Popen))


def test_without_sharing_previews_stay_private(tmp_path, monkeypatch):
    monkeypatch.setattr(preview, "SHARE_FILE", tmp_path / "none.json")
    assert preview.sharing() == {}
    live = _preview(54321)
    assert live.url == "http://localhost:54321" and preview._free_port() != 3100


def test_while_sharing_each_preview_has_its_own_free_port_and_its_own_address(tmp_path, monkeypatch):
    share = tmp_path / ".forge_share.json"
    share.write_text(json.dumps({"preview_tunnels": True}))
    monkeypatch.setattr(preview, "SHARE_FILE", share)
    assert preview.sharing()["preview_tunnels"] and preview._free_port() != 3100     # no shared fixed port any more
    a, b = _preview(54321, "req_a"), _preview(54322, "req_b")
    a.public_url, b.public_url = "https://a.trycloudflare.com", "https://b.trycloudflare.com"
    assert a.url != b.url and a.local_url == "http://localhost:54321"
    assert _preview(54323).url == "http://localhost:54323"                           # no tunnel (yet): private


class _Proc:
    """A stand-in for `next dev`: prints Ready and keeps running until killed."""
    def __init__(self, *a, **k):
        self.stdout, self.alive = iter(["Ready in 1s"]), True

    def poll(self):
        return None if self.alive else 0


@pytest.fixture
def fake_server(tmp_path, monkeypatch):
    stopped = []
    monkeypatch.setattr(preview.bw, "prepare", lambda files, build_id: tmp_path / build_id)
    monkeypatch.setattr(preview.bw, "_tool", lambda folder, name: name)
    monkeypatch.setattr(preview.bw, "build_env", lambda: {})
    monkeypatch.setattr(preview.bw, "cleanup", lambda folder: None)
    monkeypatch.setattr(preview.bw, "_kill_tree", lambda proc: (setattr(proc, "alive", False), stopped.append(proc)))
    monkeypatch.setattr(preview, "site_env", lambda request_id: {})
    monkeypatch.setattr(preview, "SHARE_FILE", tmp_path / "none.json")
    monkeypatch.setattr(preview.subprocess, "Popen", _Proc)
    monkeypatch.setattr(preview.time, "sleep", lambda s: None)
    preview._running.clear()
    yield stopped
    preview._running.clear()


def test_a_second_request_does_not_stop_the_first(fake_server):
    mine = preview.start("req_tot", {})
    friend = preview.start("req_bakery", {})
    assert preview.get("req_tot") is mine and preview.get("req_bakery") is friend
    assert mine.port != friend.port and mine.proc.alive and fake_server == []


def test_starting_the_same_request_again_replaces_only_its_own_preview(fake_server):
    first, other = preview.start("req_tot", {}), preview.start("req_bakery", {})
    again = preview.start("req_tot", {})
    assert preview.get("req_tot") is again and again is not first
    assert fake_server == [first.proc] and preview.get("req_bakery") is other


def test_past_the_cap_the_preview_used_longest_ago_stops(fake_server):
    for n in range(preview.MAX_PREVIEWS):
        preview.start(f"req_{n}", {})
    preview.get("req_0")                                  # req_0 was just used, so req_1 is now the oldest
    newest = preview.start("req_new", {})
    assert preview.get("req_1") is None and preview.get("req_0") and preview.get("req_new") is newest
    assert len(preview._running) == preview.MAX_PREVIEWS


def test_an_evicted_preview_says_so_and_a_new_start_clears_it(fake_server):
    """KI-47: the studio learns that FORGE stopped its preview and asks for it again."""
    preview._stopped.clear()
    for n in range(preview.MAX_PREVIEWS + 1):
        preview.start(f"req_{n}", {})
    assert preview.status("req_0") == {"running": False, "url": None, "stopped": "too_many_previews"}
    assert preview.status("req_unknown")["stopped"] == "not_running"
    again = preview.start("req_0", {})
    assert preview.status("req_0") == {"running": True, "url": again.url}


def test_a_port_taken_meanwhile_is_retried_on_another(fake_server, monkeypatch):
    tries = []

    class Taken(_Proc):
        def __init__(self, *a, **k):
            super().__init__()
            tries.append(a[0][a[0].index("-p") + 1])
            if len(tries) == 1:                           # the first port was taken between the check and the bind
                self.stdout, self.alive = iter(["Error: listen EADDRINUSE: address already in use"]), False

    monkeypatch.setattr(preview.subprocess, "Popen", Taken)
    live = preview.start("req_port", {})
    assert len(tries) == 2 and live.proc.alive and str(live.port) == tries[1]
