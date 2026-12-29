"""The web server with simulated rides."""

import json
import threading
from urllib.error import HTTPError
from urllib.request import urlopen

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
    server.get = lambda path: urlopen(f"http://127.0.0.1:{server.server_port}{path}")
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
