"""Guard the layer rules described in apps/api/bati_api/main.py.

routes/ → services/ → infrastructure/ → settings: a module may only import
from its own layer or the layers below it.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "apps" / "api" / "bati_api"
ORDER = ["routes", "services", "infrastructure"]  # top to bottom
FORBIDDEN = {
    "routes": set(),
    "services": {"routes"},
    "infrastructure": {"routes", "services"},
}


def _imported_layers(path: Path) -> set[str]:
    layers = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            layers.update(p for p in parts if p in ORDER)
            if node.level == 1 and not node.module.startswith(tuple(ORDER)):
                layers.add(path.parent.name)  # sibling import, same layer
    return layers


class LayerRulesTests(unittest.TestCase):
    def test_layers_only_import_downwards(self) -> None:
        violations = []
        for layer, forbidden in FORBIDDEN.items():
            for path in sorted((PACKAGE / layer).glob("*.py")):
                bad = _imported_layers(path) & forbidden
                if bad:
                    violations.append(f"{layer}/{path.name} imports {sorted(bad)}")
        self.assertEqual(violations, [])

    def test_routes_do_not_touch_infrastructure(self) -> None:
        offenders = [
            path.name
            for path in sorted((PACKAGE / "routes").glob("*.py"))
            if "infrastructure" in _imported_layers(path)
        ]
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
