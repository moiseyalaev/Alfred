import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import page


@pytest.fixture
def built(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/index-new.js").write_text("run()")
    (tmp_path / "sw.js").write_text("work()")
    (tmp_path / "index.html").write_text('<script type="module" crossorigin src="./assets/index-new.js"></script>')
    monkeypatch.setattr(page, "FOLDER", tmp_path)
    app = FastAPI()
    app.mount("/", page.Page(directory=str(tmp_path), html=True))
    return TestClient(app)


@pytest.mark.parametrize("path", ["/", "/index.html", "/sw.js"])
def test_a_browser_asks_for_the_page_every_time(built, path):
    first = built.get(path)
    assert first.headers["cache-control"] == "no-cache"
    again = built.get(path, headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304
    assert again.headers["cache-control"] == "no-cache"


def test_files_named_after_their_content_are_kept(built):
    assert "immutable" in built.get("/assets/index-new.js").headers["cache-control"]
    assert built.get("/assets/index-old.js").status_code == 404


def test_the_current_script_is_named(built):
    assert page.current_script() == "index-new.js"


def test_no_script_is_named_before_the_page_is_built(tmp_path, monkeypatch):
    monkeypatch.setattr(page, "FOLDER", tmp_path / "missing")
    assert page.current_script() is None
