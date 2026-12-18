from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

_CLEAN_RE = re.compile(r"[\s\-_，。！？!?【】\[\]()（）:：]+")
_LOOKUP_PREFIX_RE = re.compile(r"^(查一下|查下|看看|发一下|发下|色卡|找一下|查询)\s*")
_LOOKUP_SUFFIX_RE = re.compile(r"\s*(色卡|图片|图|价格|多少钱|参数|板材)$")


@dataclass(frozen=True)
class CatalogItem:
    """Structured product/swatch catalog item served in O(1) on the fast path."""

    code: str
    name: str
    aliases: tuple[str, ...]
    category: str
    unit_price_cny: float
    eco_grade: str
    lead_days: int
    image_url: str
    notes: str


def _norm_token(text: str) -> str:
    return _CLEAN_RE.sub("", text.strip().lower())


class FastPathCatalog:
    """Sub-millisecond O(1) exact-token swatch & SKU router eliminating LLM latency on visual lookups."""

    def __init__(self, items: list[CatalogItem]) -> None:
        self.items = list(items)
        self._index: dict[str, CatalogItem] = {}
        for item in self.items:
            keys = [item.code, item.name, *item.aliases]
            for raw in keys:
                norm = _norm_token(raw)
                if norm:
                    self._index[norm] = item

    @classmethod
    def from_csv(cls, csv_path: Path | str) -> FastPathCatalog:
        path = Path(csv_path)
        if not path.exists():
            return cls([])
        items: list[CatalogItem] = []
        with path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                aliases = tuple(
                    a.strip() for a in str(row.get("aliases") or "").split("|") if a.strip()
                )
                items.append(
                    CatalogItem(
                        code=str(row.get("code") or "").strip(),
                        name=str(row.get("name") or "").strip(),
                        aliases=aliases,
                        category=str(row.get("category") or "").strip(),
                        unit_price_cny=float(row.get("unit_price_cny") or 0.0),
                        eco_grade=str(row.get("eco_grade") or "").strip(),
                        lead_days=int(row.get("lead_days") or 0),
                        image_url=str(row.get("image_url") or "").strip(),
                        notes=str(row.get("notes") or "").strip(),
                    )
                )
        return cls(items)

    def match_exact(self, query: str) -> CatalogItem | None:
        """Match exact swatch code/name/alias (including lightweight '发一下云雾灰色卡' wrappers)."""
        raw = query.strip()
        if not raw or len(raw) > 40:
            return None

        direct = self._index.get(_norm_token(raw))
        if direct is not None:
            return direct

        stripped = _LOOKUP_PREFIX_RE.sub("", raw)
        stripped = _LOOKUP_SUFFIX_RE.sub("", stripped).strip()
        if stripped and stripped != raw:
            return self._index.get(_norm_token(stripped))
        return None
