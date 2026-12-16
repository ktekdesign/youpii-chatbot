import pytest

from youpii.versions import VersionStore


def test_save_and_rollback(tmp_path, plan):
    store = VersionStore(tmp_path, "ong")
    assert store.save(plan) == 1
    edited = plan.model_copy(deep=True)
    edited.nom = "Nouveau nom"
    assert store.save(edited) == 2
    assert store.latest()[1].nom == "Nouveau nom"
    number, restored = store.rollback()
    assert number == 3 and restored.nom == plan.nom
    assert store.load(2).nom == "Nouveau nom"


def test_rollback_needs_two_versions(tmp_path, plan):
    store = VersionStore(tmp_path, "ong")
    store.save(plan)
    with pytest.raises(ValueError):
        store.rollback()
