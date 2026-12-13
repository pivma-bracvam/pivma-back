"""Todo tipo de alert tem uma categoria de preferência (Spec 058)."""

from pivma.core.services.notifications import alerts
from pivma.core.services.notifications.preferences import CATEGORIES


def test_every_alert_kind_has_one_of_the_categories():
    """FR-012, SC-006: um tipo novo sem categoria derruba este teste."""
    kinds = {
        value
        for name, value in vars(alerts).items()
        if name.isupper()
        and isinstance(value, str)
        and not name.startswith('TARGET_')
        # Os nomes das categorias, que `alerts` importa.
        and value not in CATEGORIES
    }

    assert set(alerts.CATEGORY_BY_KIND) == kinds
    assert set(alerts.CATEGORY_BY_KIND.values()) == set(CATEGORIES)
