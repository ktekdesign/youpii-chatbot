"""Garde chaque version du plan d'un site, pour pouvoir revenir en arrière."""

from __future__ import annotations

from pathlib import Path

from .plan import SitePlan


class VersionStore:
    def __init__(self, root: str | Path, site_id: str):
        self.dir = Path(root) / site_id
        self.dir.mkdir(parents=True, exist_ok=True)

    def _files(self) -> list[Path]:
        return sorted(self.dir.glob("v*.json"), key=lambda p: int(p.stem[1:]))

    def save(self, plan: SitePlan) -> int:
        files = self._files()
        number = int(files[-1].stem[1:]) + 1 if files else 1
        (self.dir / f"v{number}.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
        return number

    def latest(self) -> tuple[int, SitePlan] | None:
        files = self._files()
        if not files:
            return None
        return int(files[-1].stem[1:]), SitePlan.model_validate_json(files[-1].read_text(encoding="utf-8"))

    def load(self, number: int) -> SitePlan:
        return SitePlan.model_validate_json((self.dir / f"v{number}.json").read_text(encoding="utf-8"))

    def rollback(self) -> tuple[int, SitePlan]:
        """Republie la version précédente comme nouvelle version (l'historique est conservé)."""
        files = self._files()
        if len(files) < 2:
            raise ValueError("aucune version précédente")
        previous = SitePlan.model_validate_json(files[-2].read_text(encoding="utf-8"))
        return self.save(previous), previous
