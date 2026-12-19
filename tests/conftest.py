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


@pytest.fixture(autouse=True)
def quiet_alerts(monkeypatch):
    """Alertes : jamais de Telegram ni de Sentry réels, et pas d'anti-rafale entre deux tests."""
    from youpii import alertes, config

    monkeypatch.setattr(config, "TELEGRAM_TOKEN", "")
    monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "")
    monkeypatch.setattr(config, "SENTRY_DSN", "")
    alertes._last.clear()


@pytest.fixture(autouse=True)
def empty_secrets_dir(tmp_path_factory, monkeypatch):
    """Jamais de vrais secrets de la machine (/run/secrets) pendant les tests."""
    monkeypatch.setenv("YOUPII_SECRETS_DIR", str(tmp_path_factory.mktemp("secrets")))


@pytest.fixture(autouse=True)
def isolated_budget(monkeypatch, tmp_path):
    """Dépenses d'IA dans un fichier de test ; ancien parcours (compte proposé) par défaut."""
    from youpii import config

    monkeypatch.setenv("YOUPII_BUDGET_FICHIER", str(tmp_path / "budget.json"))
    monkeypatch.setattr(config, "VERIFICATION_AVANT_CHAT", False)


@pytest.fixture(autouse=True)
def stub_unix_user_exists(monkeypatch):
    """Fixtures ISPConfig utilisent des system_user fictifs (webN) absents de l'hôte CI.

    Les tests négatifs ``system_user`` nonexistent monkeypatchent explicitement.
    """
    from youpii import principals_sync

    monkeypatch.setattr(principals_sync, "unix_user_exists", lambda _name: True)
