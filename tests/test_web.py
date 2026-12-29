"""The web server with simulated rides."""

import gzip
import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from sensor_probe import web
from test_rides import Simulation


@pytest.fixture
def site(tmp_path):
    folder = tmp_path / "recordings"
    ride = Simulation(folder)
    ride.run(60, 200)
    ride.logger.finish()
    (folder / "20200101-000000-ride.jsonl").write_text('{"time": 1, "dev')  # The power failed.
    (tmp_path / "secret-ride.jsonl").write_text("secret")
    server = web.server(folder, tmp_path / "live.json", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.folder, server.live = folder, tmp_path / "live.json"
    server.address = f"http://127.0.0.1:{server.server_port}"
    server.get = lambda path: urlopen(path if isinstance(path, Request) else server.address + path)
    yield server
    server.shutdown()
    server.server_close()


def test_pages_and_live_data(site):
    for path in web.PAGES:
        assert site.get(path).read()
    with pytest.raises(HTTPError, match="404"):
        site.get("/live.json")
    site.live.write_text('{"devices": []}')
    answer = site.get("/live.json")
    assert json.load(answer) == {"devices": []} and answer.headers["Last-Modified"]


def test_rides(site):
    good, broken = json.load(site.get("/rides.json"))
    assert json.loads(good["summary"])["minutes"] == 1.0
    assert broken == {"name": "20200101-000000-ride", "summary": None}
    answer = site.get(f"/rides/{good['name']}.jsonl")
    assert answer.read() == (site.folder / f"{good['name']}.jsonl").read_bytes()
    assert "immutable" in answer.headers["Cache-Control"]
    assert site.get(f"/rides/{broken['name']}.jsonl").headers["Cache-Control"] == "no-cache"


@pytest.mark.parametrize("path", ["/rides/../secret-ride.jsonl", "/rides/%2e%2e/secret-ride.jsonl",
                                  "/rides/20990101-000000-ride.jsonl", "/../pyproject.toml", "/recordings"])
def test_other_files_are_not_sent(site, path):
    with pytest.raises(HTTPError, match="404"):
        site.get(path)


def test_a_finished_ride_is_sent_compressed(site):
    (name,) = [path.stem for path in site.folder.glob("*-ride.jsonl") if path.with_suffix(".json").exists()]
    web.compress_rides(site.folder)
    answer = site.get(Request(f"{site.address}/rides/{name}.jsonl", headers={"Accept-Encoding": "gzip"}))
    original = (site.folder / f"{name}.jsonl").read_bytes()
    small = answer.read()
    assert answer.headers["Content-Encoding"] == "gzip" and len(small) < len(original) / 3
    assert int(answer.headers["X-Full-Size"]) == len(original) and gzip.decompress(small) == original
    assert [path.name for path in site.folder.glob("*.gz")] == [f"{name}.jsonl.gz"]  # not the broken ride
    assert not list(site.folder.glob("*.tmp"))


def test_a_page_file_is_not_sent_twice(site):
    changed = site.get("/app.js").headers["Last-Modified"]
    with pytest.raises(HTTPError, match="304"):
        site.get(Request(f"{site.address}/app.js", headers={"If-Modified-Since": changed}))
