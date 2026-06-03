from __future__ import annotations

import unittest

from apps.api.bati_api.services.container_service import _bind_mount_args


class ContainerServiceTests(unittest.TestCase):
    def test_bind_mount_uses_structured_docker_mount_syntax(self) -> None:
        self.assertEqual(
            _bind_mount_args(r"C:\Users\maria\BATI-data", "/home/test/project-workspace"),
            [
                "--mount",
                r"type=bind,source=C:\Users\maria\BATI-data,target=/home/test/project-workspace",
            ],
        )


if __name__ == "__main__":
    unittest.main()
