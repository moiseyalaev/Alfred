"""Version history: nothing is overwritten unsaved, and outside edits are picked up."""
import json

import httpx
import pytest
import respx
import yaml

from backend import versions
from backend.config import settings


class FakeHA:
    """Automations and scripts behind the bridge's HTTP API."""

    def __init__(self, mock):
        self.stored = {"automation": {}, "script": {}, "scene": {}}
        self.loaded_at = {}  # by id, for entries that Home Assistant gives a time and a state
        self.reads = 0
        self.broken = False
        self.write_error = None
        for kind in self.stored:
            mock.get(f"/{kind}s/list").mock(side_effect=lambda _r, kind=kind: httpx.Response(
                200, json=[
                    {"id": i, "alias": c.get("alias") or c.get("name"), **self.loaded_at.get(i, {})}
                    for i, c in self.stored[kind].items()]))
            mock.get(path__regex=rf"^/{kind}s/(?P<entry_id>[^/]+)$").mock(
                side_effect=lambda _r, entry_id, kind=kind: self.read(kind, entry_id))
            mock.post(f"/{kind}s").mock(side_effect=lambda r, kind=kind: self.write(kind, r))

    def read(self, kind, entry_id):
        self.reads += 1
        if self.broken:
            return httpx.Response(502, text="HA is down")
        config = self.stored[kind].get(entry_id)
        return httpx.Response(200, json={**config, "id": entry_id}) if config else httpx.Response(404)

    def write(self, kind, request):
        if self.write_error:
            return httpx.Response(502, text=self.write_error)
        body = json.loads(request.content)
        self.stored[kind][body["id"]] = body["config"]
        return httpx.Response(200, json={"status": "written"})


@pytest.fixture
def ha():
    with respx.mock(base_url=settings.bridge_url, assert_all_called=False) as mock:
        yield FakeHA(mock)


def sources(kind="automation", entry_id="1"):
    return [v["source"] for v in versions.list_versions(kind, entry_id)]


@pytest.mark.asyncio
async def test_deploy_saves_the_version_it_replaces(ha):
    ha.stored["automation"]["1"] = {"alias": "Old", "mode": "single"}
    await versions.deploy("automation", "1", "alias: New\nmode: single\n")
    assert sources() == ["app", "baseline"]
    new, old = versions.list_versions("automation", "1")
    assert (new["added"], new["removed"]) == (1, 1)
    assert versions.get(old["id"])["config"] == {"alias": "Old", "mode": "single"}


@pytest.mark.asyncio
async def test_new_entry_has_only_the_written_version(ha):
    await versions.deploy("script", "hi", "alias: Hi\nsequence: []\n")
    assert sources("script", "hi") == ["app"]


@pytest.mark.asyncio
async def test_nothing_is_written_when_the_current_version_cannot_be_read(ha):
    ha.stored["automation"]["1"] = {"alias": "Old"}
    ha.broken = True
    with pytest.raises(versions.NotSavedError):
        await versions.deploy("automation", "1", "alias: New\n")
    assert ha.stored["automation"]["1"] == {"alias": "Old"}


@pytest.mark.asyncio
async def test_nothing_is_written_when_history_cannot_be_saved(ha, monkeypatch, tmp_path):
    ha.stored["automation"]["1"] = {"alias": "Old"}
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(settings, "version_db_path", str(tmp_path / "file" / "versions.db"))
    with pytest.raises(versions.NotSavedError):
        await versions.deploy("automation", "1", "alias: New\n")
    assert ha.stored["automation"]["1"] == {"alias": "Old"}


@pytest.mark.asyncio
async def test_rejected_write_adds_no_version(ha):
    ha.stored["automation"]["1"] = {"alias": "Old"}
    ha.write_error = "bad trigger"
    with pytest.raises(httpx.HTTPStatusError):
        await versions.deploy("automation", "1", "alias: New\n")
    assert sources() == ["baseline"]


@pytest.mark.asyncio
async def test_sync_saves_outside_edits_once(ha):
    ha.stored["automation"]["1"] = {"alias": "Old"}
    ha.stored["script"]["hi"] = {"alias": "Hi"}
    ha.stored["scene"]["m"] = {"name": "Movie", "entities": {"light.a": "off"}}
    assert await versions.sync() == 3
    ha.stored["automation"]["1"] = {"alias": "Edited in HA"}
    await versions.sync()
    await versions.sync()
    assert sources() == ["home_assistant", "baseline"]
    assert sources("script", "hi") == ["baseline"]
    assert [v["name"] for v in versions.list_versions("scene", "m")] == ["Movie"]


def loaded(at, state="on"):
    return {"1": {"last_modified": at, "state": state}}


@pytest.mark.asyncio
async def test_only_what_home_assistant_loaded_again_is_read_again(ha):
    ha.stored["automation"]["1"] = {"alias": "Old"}
    ha.loaded_at = loaded("10:00")
    await versions.sync()
    await versions.sync()
    listed = {"id": "1", **ha.loaded_at["1"]}
    assert await versions.read_listed("automation", listed) == {"alias": "Old"}
    assert ha.reads == 1

    ha.stored["automation"]["1"] = {"alias": "Edited in HA"}
    ha.loaded_at = loaded("11:00")
    await versions.sync()
    assert sources() == ["home_assistant", "baseline"]
    assert await versions.read_listed("automation", listed | ha.loaded_at["1"]) == {"alias": "Edited in HA"}


@pytest.mark.asyncio
async def test_an_entry_that_cannot_load_is_read_every_time(ha):
    # Home Assistant doesn't give it a new time when its YAML changes
    ha.stored["automation"]["1"] = {"alias": "Broken"}
    ha.loaded_at = loaded("10:00", state="unavailable")
    await versions.sync()
    ha.stored["automation"]["1"] = {"alias": "Still broken"}
    await versions.sync()
    assert sources() == ["home_assistant", "baseline"]


@pytest.mark.asyncio
async def test_sync_never_saves_a_remembered_config(ha):
    """The app can write an entry between the list and its turn in sync()."""
    ha.stored["automation"]["1"] = {"alias": "Old"}
    ha.loaded_at = loaded("10:00")
    await versions.read_listed("automation", {"id": "1", **ha.loaded_at["1"]})
    await versions.deploy("automation", "1", "alias: New\n")
    await versions.sync()  # the bridge hasn't heard of the change yet
    assert sources() == ["app", "baseline"]


@pytest.mark.asyncio
async def test_a_sync_that_failed_is_tried_again(ha):
    ha.stored["automation"]["1"] = {"alias": "Old"}
    ha.loaded_at = loaded("10:00")
    ha.broken = True
    await versions.sync()
    ha.broken = False
    await versions.sync()
    assert sources() == ["baseline"]


@pytest.mark.asyncio
async def test_outside_edit_made_just_before_a_deploy_is_kept(ha):
    ha.stored["automation"]["1"] = {"alias": "Old"}
    await versions.sync()
    ha.stored["automation"]["1"] = {"alias": "Edited in HA"}
    await versions.deploy("automation", "1", "alias: New\n")
    assert sources() == ["app", "home_assistant", "baseline"]


def test_restore_brings_back_a_deleted_automation(client, ha):
    ha.stored["automation"]["1"] = {"alias": "Old"}
    client.get("/api/history/automation/1")
    del ha.stored["automation"]["1"]

    body = client.get("/api/history/automation/1").json()
    assert body["status"] == "deleted"
    [version] = body["versions"]
    assert client.get("/api/history").json()["entries"][0]["entry_id"] == "1"

    assert client.post("/api/version/restore", json={"version_id": version["id"]}).status_code == 200
    assert ha.stored["automation"]["1"] == {"alias": "Old"}


def test_restore_writes_the_old_version_and_can_be_undone(client, ha):
    ha.stored["automation"]["1"] = {"alias": "Old"}
    client.get("/api/history/automation/1")
    ha.stored["automation"]["1"] = {"alias": "Broken"}

    old = versions.list_versions("automation", "1")[-1]
    detail = client.get(f"/api/version/{old['id']}").json()
    assert yaml.safe_load(detail["yaml"]) == {"alias": "Old"}
    assert detail["restore_diff"][1:] == ["-alias: Broken", "+alias: Old"]

    client.post("/api/version/restore", json={"version_id": old["id"]})
    assert ha.stored["automation"]["1"] == {"alias": "Old"}
    assert sources() == ["restore", "home_assistant", "baseline"]


def test_restore_reports_why_home_assistant_refused(client, ha):
    ha.stored["automation"]["1"] = {"alias": "Old"}
    [version] = client.get("/api/history/automation/1").json()["versions"]
    ha.write_error = "unknown device"
    resp = client.post("/api/version/restore", json={"version_id": version["id"]})
    assert resp.status_code == 502
    assert resp.json()["error"] == "unknown device"


def test_history_still_shows_when_home_assistant_is_down(client, ha):
    ha.stored["automation"]["1"] = {"alias": "Old"}
    client.get("/api/history/automation/1")
    ha.broken = True
    body = client.get("/api/history/automation/1").json()
    assert body["status"] == "unknown"
    assert len(body["versions"]) == 1
    assert client.get(f"/api/version/{body['versions'][0]['id']}").json()["restore_diff"] is None


CURRENT = {
    "actions": [{"action": "light.turn_on", "data": {"brightness_pct": 60}, "target": {"entity_id": "light.hall"}}],
    "alias": "Hall light", "conditions": [], "mode": "single",
    "triggers": [{"at": "07:00:00", "trigger": "time"}],
}


def changes(client, draft, entry_id="1"):
    resp = client.post("/api/diff", json={"kind": "automation", "id": entry_id, "yaml": draft})
    assert resp.status_code == 200, resp.text
    return [(row["type"], row["text"].strip()) for row in resp.json()["rows"] if row["type"] != "same"]


def test_diff_shows_only_what_changes_in_meaning(client, ha):
    """Claude writes keys in another order and quotes differently; neither is a change."""
    ha.stored["automation"]["1"] = CURRENT
    draft = """
        id: "1"
        alias: "Hall light"   # a comment
        triggers:
          - trigger: time
            at: "{at}"
        conditions: []
        actions:
          - action: light.turn_on
            target: {{entity_id: light.hall}}
            data:
              brightness_pct: 60
        mode: single
    """
    assert changes(client, draft.format(at="07:00:00")) == []
    assert changes(client, draft.format(at="06:30:00")) == [
        ("removed", "at: 07:00:00"), ("added", "at: 06:30:00")]


def test_diff_numbers_the_lines_of_both_sides():
    rows = versions.compare({"alias": "A", "mode": "single"}, {"alias": "A", "max": 2, "mode": "queued"})
    assert [(r["type"], r["old"], r["new"]) for r in rows] == [
        ("same", 1, 1), ("removed", 2, None), ("added", None, 2), ("added", None, 3)]


def test_diff_of_a_long_automation_stays_small():
    steps = [{"action": "light.turn_on", "target": {"entity_id": f"light.l{n}"}} for n in range(150)]
    rows = versions.compare({"actions": steps}, {"actions": steps[:75] + [{"delay": 5}] + steps[75:]})
    assert [r["text"] for r in rows if r["type"] != "same"] == ["- delay: 5"]


def test_diff_keeps_a_long_template_on_one_line(client, ha):
    ha.stored["automation"]["1"] = {"alias": "word " * 40 + "end"}
    assert len(changes(client, f"alias: {'word ' * 41}end")) == 2


def test_diff_of_an_entry_deleted_meanwhile_is_all_new(client, ha):
    assert changes(client, "alias: Back again") == [("added", "alias: Back again")]


def test_diff_explains_what_it_cannot_compare(client, ha):
    ha.stored["automation"]["1"] = CURRENT
    body = {"kind": "automation", "id": "1"}
    assert "syntax error" in client.post("/api/diff", json={**body, "yaml": "a: [1"}).json()["error"]
    assert client.post("/api/diff", json={**body, "yaml": "- 1"}).status_code == 422
    ha.broken = True
    assert client.post("/api/diff", json={**body, "yaml": "alias: X"}).status_code == 502
