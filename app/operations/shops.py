"""Ligação fixa e inventada da demo: o Java só tem id e categoria, o catálogo tem nome e bairro."""

from uuid import UUID

from app.operations.contract import UNITS

RESTAURANT = "00000000-0000-0000-0000-000000000003"
MARKET = "00000000-0000-0000-0000-000000000005"
SHOPS = {RESTAURANT: "unit-013", MARKET: "unit-043"}
CATALOG = {
    java: next(mid for mid, unit in UNITS.items() if unit["unitCode"] == code)
    for java, code in SHOPS.items()
}


def shop_name(java_merchant: UUID) -> str | None:
    """Nome inventado, para mostrar sempre com rótulo."""
    shop = catalog_shop(java_merchant)
    return str(UNITS[shop]["name"]) if shop else None


def catalog_shop(java_merchant: UUID) -> str | None:
    return CATALOG.get(str(java_merchant))
