from fastapi.testclient import TestClient

from trybedesk import db
from trybedesk.planners import ScriptedPlanner
from trybedesk.seed import seed_ledger
from trybedesk.server import create_app


def test_dashboard_is_served_at_root(settings):
    c = db.connect(settings.db_path)
    seed_ledger(c)
    c.close()
    client = TestClient(create_app(settings, ScriptedPlanner()))
    r = client.get("/")
    assert r.status_code == 200
    assert "TrybeDesk" in r.text and "Stop agent" in r.text
    assert "text/html" in r.headers["content-type"]
