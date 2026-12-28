"""Ce que l'outil doit voir. Chaque test correspond à une faille de docs/AUDIT.md."""
import hashlib
import os
import shutil
import threading

import pytest

from app.integrity import fingerprint, sensitive


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def test_first_scan_happens_on_add(watch, tmp_path):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target).get()
    assert item["integrity"] == "ok"
    assert item["original_hash"] == item["reference_hash"] == sha("v1")


def test_modification_is_reported_once_until_it_changes_again(watch, tmp_path):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    target.write_text("v2")
    for _ in range(5):
        item.scan()
    assert len(item.events("modified")) == 1
    target.write_text("v3")
    item.scan()
    events = item.events("modified")
    assert len(events) == 2
    assert events[-1]["original"]["hash"] == sha("v1")
    assert events[-1]["observed"]["hash"] == sha("v3")


def test_unchanged_scans_write_nothing(watch, tmp_path):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    before = len(item.events())
    for _ in range(20):
        item.scan()
    assert len(item.events()) == before


def test_original_reference_survives_every_accept(watch, tmp_path):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    for text in ("v2", "v3"):
        target.write_text(text)
        assert item.scan().accept(reason=f"passage à {text}").status_code == 200
    state, history = item.get(), item.get("/history")
    assert state["integrity"] == "ok"
    assert state["original_hash"] == sha("v1") and state["reference_hash"] == sha("v3")
    assert [(r["version"], r["origin"], r["hash"]) for r in history["references"]] == [
        (1, "initial", sha("v1")), (2, "accepted", sha("v2")), (3, "accepted", sha("v3"))]
    assert history["references"][1]["reason"] == "passage à v2"
    assert history["references"][1]["created_by"] == "root-admin"


def test_accept_refuses_a_state_nobody_reviewed(watch, tmp_path):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    target.write_text("légitime")
    reviewed = item.scan().get("/changes")["signature"]
    target.write_text("porte dérobée")
    assert item.accept(signature=reviewed).status_code == 409
    assert item.get()["reference_version"] == 1


def test_stop_does_not_forget_the_reference(watch, http, admin, tmp_path):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    http.patch(item.url + "/status", headers=admin, json={"status": "stopped"})
    target.write_text("modifié pendant l'arrêt")
    http.patch(item.url + "/status", headers=admin, json={"status": "active"})
    item.scan()
    assert item.get()["integrity"] == "changed"


def test_removing_then_adding_again_keeps_history(watch, http, admin, tmp_path):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    assert http.delete(item.url, headers=admin).status_code == 204
    assert http.get(item.url, headers=admin).status_code == 404
    assert item.get("/history")["references"][0]["hash"] == sha("v1")
    target.write_text("v2")
    again = watch("file", target)
    assert again.id == item.id
    assert again.get()["integrity"] == "changed"


def test_deletion_and_return(watch, tmp_path):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    target.unlink()
    item.scan().scan()
    assert item.get()["integrity"] == "missing"
    assert len(item.events("deleted")) == 1
    target.write_text("v1")
    item.scan()
    assert item.get()["integrity"] == "ok" and item.events("restored")


def test_appearance_of_a_file_that_should_not_exist(watch, tmp_path):
    target = tmp_path / "ld.so.preload"
    item = watch("file", target)
    assert item.get()["integrity"] == "ok"
    target.write_text("/tmp/evil.so")
    item.scan()
    assert item.events("created") and item.get()["integrity"] == "changed"


def test_permissions_and_setuid(watch, tmp_path):
    target = tmp_path / "tool"
    target.write_text("x")
    target.chmod(0o755)
    item = watch("file", target)
    target.chmod(0o777)
    item.scan()
    assert item.events("modified")[-1]["changes"][0]["fields"] == ["mode"]
    target.chmod(0o4755)
    item.scan()
    event = item.events("modified")[-1]
    assert event["severity"] == "critical"
    assert "T1548.001" in [t["id"] for t in event["techniques"]]


def test_modified_then_put_back_between_two_scans(watch, tmp_path):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    stat = target.stat()
    target.write_text("attaque")
    target.write_text("v1")
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    item.scan()
    assert item.get()["integrity"] == "ok"
    assert len(item.events("rewritten")) == 1


def test_an_old_change_is_not_a_falsified_date(watch, tree):
    item = watch("folder", tree)
    (tree / "un").write_text("x")
    item.scan()
    (tree / "un").write_text("modifié")
    item.scan()
    (tree / "deux").write_text("x")
    item.scan()
    assert not any(e["details"].get("reasons") for e in item.events("modified"))


def test_falsified_modification_date(watch, tmp_path):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    stat = target.stat()
    target.write_text("v2")
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    item.scan()
    event = item.events("modified")[-1]
    assert event["severity"] == "critical"
    assert "modification_date_unchanged" in event["details"]["reasons"]


@pytest.fixture()
def tree(tmp_path):
    root = tmp_path / "tree"
    (root / "sub").mkdir(parents=True)
    (root / "a").write_text("AAA")
    (root / "b").write_text("BBB")
    (root / "sub" / "c").write_text("CCC")
    return root


def changes_of(item):
    return {(c["path"], c["change"]) for c in item.get("/changes")["changes"]}


def test_folder_names_every_changed_file(watch, tree):
    item = watch("folder", tree)
    (tree / "a").write_text("modifié")
    (tree / "b").unlink()
    (tree / "sub" / "new").write_text("nouveau")
    item.scan()
    assert changes_of(item) == {("a", "modified"), ("b", "removed"), ("sub/new", "added")}
    assert item.events("modified")[-1]["changes_total"] == 3


def test_folder_change_stays_open_until_accepted(watch, tree):
    item = watch("folder", tree)
    (tree / "evil").write_text("x")
    item.scan().scan().scan()
    assert item.get()["integrity"] == "changed"
    assert len(item.events("modified")) == 1
    assert item.accept().status_code == 200
    assert item.get()["integrity"] == "ok"


def test_folder_swapped_contents_and_rename(watch, tree):
    item = watch("folder", tree)
    (tree / "a").rename(tree / "x")
    (tree / "b").rename(tree / "a")
    (tree / "x").rename(tree / "b")
    item.scan()
    assert changes_of(item) == {("a", "modified"), ("b", "modified")}
    (tree / "sub" / "c").rename(tree / "sub" / "renamed")
    item.scan()
    assert ("sub/renamed", "moved") in changes_of(item)


def test_folder_recreated_with_a_trojan(watch, tree):
    item = watch("folder", tree)
    shutil.rmtree(tree)
    item.scan()
    assert item.get()["integrity"] == "missing"
    tree.mkdir()
    (tree / "trojan").write_text("x")
    item.scan()
    assert item.get()["integrity"] == "changed"
    assert ("trojan", "added") in changes_of(item)


def test_folder_history_is_replayed_from_deltas(watch, tree):
    item = watch("folder", tree)
    for n in range(4):
        (tree / f"n{n}").write_text(str(n))
        (tree / "a").write_text(f"a{n}")
        assert item.scan().accept().status_code == 200
    (tree / "n0").unlink()
    item.scan()
    assert changes_of(item) == {("n0", "removed")}


def test_link_target_change(watch, tmp_path):
    (tmp_path / "good").write_text("x")
    (tmp_path / "evil").write_text("x")
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "good")
    item = watch("file", link)
    link.unlink()
    link.symlink_to(tmp_path / "evil")
    item.scan()
    assert "link_target" in item.events("modified")[-1]["changes"][0]["fields"]
    link.unlink()
    link.symlink_to(tmp_path / "good")
    item.scan()
    (tmp_path / "good").write_text("contenu changé derrière le lien")
    item.scan()
    assert item.get()["integrity"] == "changed"


def test_fifo_does_not_block_the_scanner(watch, tree):
    os.mkfifo(tree / "pipe")
    done = threading.Thread(target=lambda: fingerprint.observe_folder(str(tree)), daemon=True)
    done.start()
    done.join(5)
    assert not done.is_alive()
    item = watch("folder", tree)
    (tree / "a").unlink()
    os.mkfifo(tree / "a")
    item.scan()
    assert ("a", "modified") in changes_of(item)


@pytest.mark.skipif(os.geteuid() == 0, reason="root lit tout")
def test_unreadable_file_is_announced(watch, tree):
    (tree / "a").chmod(0)
    item = watch("folder", tree)
    event = item.events("baseline_created")[0]
    assert event["severity"] == "medium" and event["details"]["unreadable"] == ["a"]


def test_read_error_is_an_alert_not_a_silence(watch, tree, monkeypatch):
    item = watch("folder", tree)
    real = fingerprint._hash_file

    def deny(path, info):
        if path.endswith("/a"):
            raise PermissionError(13, "denied")
        return real(path, info)

    monkeypatch.setattr(fingerprint, "_hash_file", deny)
    item.scan()
    assert "read_error" in item.events("modified")[-1]["changes"][0]["fields"]


def test_scan_crash_is_reported_once_and_recovers(watch, tmp_path, monkeypatch):
    target = tmp_path / "f"
    target.write_text("v1")
    item = watch("file", target)
    with monkeypatch.context() as patch:
        patch.setitem(fingerprint.OBSERVERS, "file", lambda path: 1 / 0)
        item.scan().scan()
    assert item.get()["integrity"] == "error"
    assert len(item.events("scan_failed")) == 1
    item.scan()
    assert item.get()["integrity"] == "ok"


def test_too_many_entries_is_an_error_not_a_partial_reference(watch, tree, monkeypatch):
    item = watch("folder", tree)
    monkeypatch.setattr(fingerprint.settings, "MAX_FOLDER_ENTRIES", 2)
    item.scan()
    assert item.get()["integrity"] == "error"


def test_hostile_file_names(watch, http, admin, tree):
    item = watch("folder", tree)
    (tree / "x\n2026-01-01 | INFO | tout va bien \x1b[2J").write_text("x")
    with open(os.path.join(os.fsencode(tree), b"\xff\xfe"), "w") as handle:
        handle.write("y")
    item.scan()
    paths = [c["path"] for c in item.get("/changes")["changes"]]
    assert len(paths) == 2 and not any("\n" in p or "\x1b" in p for p in paths)
    assert http.get("/api/events", headers=admin).status_code == 200


def test_own_directories_are_never_watched(watch, http, admin, home):
    response = http.post("/api/monitoring/folders", headers=admin, json={"path": str(home / "logs")})
    assert response.status_code == 400
    assert not [p for p in fingerprint.observe_folder(str(home)) if p.startswith(("logs", "data"))]


def test_sensitive_paths():
    assert sensitive.lookup("/etc/cron.d/backup").title == "Tâches planifiées"
    assert sensitive.lookup("/home/bob/.ssh/authorized_keys").techniques == ("T1098.004",)
    assert sensitive.lookup("/home/bob/notes.txt") is None
    assert all(t in sensitive.TECHNIQUES for s in sensitive.CATALOG for t in s.techniques)
