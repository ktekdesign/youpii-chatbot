import json
from pathlib import Path

import pytest

from youpii.plan import Brief, SitePlan

EXAMPLES = Path(__file__).resolve().parent.parent / "exemples"


@pytest.fixture
def plan() -> SitePlan:
    return SitePlan.model_validate_json((EXAMPLES / "plan_ong.json").read_text(encoding="utf-8"))


@pytest.fixture
def plan_dict() -> dict:
    return json.loads((EXAMPLES / "plan_ong.json").read_text(encoding="utf-8"))


@pytest.fixture
def brief() -> Brief:
    return Brief.model_validate_json((EXAMPLES / "brief_ong.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def no_cloudflare_purge(monkeypatch):
    """Jamais d'appel réel à Cloudflare pour vider le cache pendant les tests."""
    from youpii import provision

    purged = []
    monkeypatch.setattr(provision, "purge_site", lambda site, cfg, cf=None: purged.append(site.domain))
    return purged
