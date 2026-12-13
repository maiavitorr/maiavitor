from cdark.bambu import download_new, list_remote


class FakeFTP:
    def __init__(self, files): self.files = files
    def mlsd(self, d): return [(n, {"type": "file", "size": str(len(b))}) for n, b in self.files.items()] + [("sub", {"type": "dir"})]
    def retrbinary(self, cmd, cb): cb(self.files[cmd.split("/")[-1]])


def test_lists_only_videos():
    f = FakeFTP({"a.mp4": b"123", "b.avi": b"45", "notas.txt": b"x"})
    assert sorted(list_remote(f, "/timelapse")) == [("a.mp4", 3), ("b.avi", 2)]


def test_download_new_is_incremental_and_clean(cfg, tmp_path):
    f, seen = FakeFTP({"a.mp4": b"123", "b.avi": b"45"}), set()
    got = download_new(f, cfg, tmp_path / "inbox", seen)
    assert sorted(p.name for p in got) == ["a.mp4", "b.avi"]
    assert (tmp_path / "inbox" / "a.mp4").read_bytes() == b"123"
    assert not list((tmp_path / "inbox").glob("*.part"))
    assert download_new(f, cfg, tmp_path / "inbox", seen) == []          # 2ª rodada: nada novo
    f.files["c.mp4"] = b"6"
    assert [p.name for p in download_new(f, cfg, tmp_path / "inbox", seen)] == ["c.mp4"]
