from __future__ import annotations

import unittest
from unittest.mock import patch

from apps.api.bati_api.services.container_service import (
    _bind_mount_args,
    _validate_host_bind_mapping,
)
from apps.api.bati_api.routes.tbex import docker_test


class ContainerServiceTests(unittest.TestCase):
    def test_bind_mount_uses_structured_docker_mount_syntax(self) -> None:
        self.assertEqual(
            _bind_mount_args(r"C:\Users\maria\BATI-data", "/home/test/project-workspace"),
            [
                "--mount",
                r"type=bind,source=C:\Users\maria\BATI-data,target=/home/test/project-workspace",
            ],
        )

    def test_docker_socket_mode_rejects_container_only_bind_sources(self) -> None:
        with patch("os.path.exists", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "only visible inside"):
                _validate_host_bind_mapping("/bati-projects", label="Projects bind source")

            with self.assertRaisesRegex(RuntimeError, "only visible inside"):
                _validate_host_bind_mapping("/host-workspace/data", label="Workspace bind source")

    def test_host_bind_sources_are_allowed_outside_docker(self) -> None:
        with patch("os.path.exists", return_value=False):
            _validate_host_bind_mapping("/bati-projects", label="Projects bind source")

    def test_docker_test_route_reports_available_docker(self) -> None:
        with patch("apps.api.bati_api.routes.tbex.ensure_docker_available") as ensure_docker:
            response = docker_test()

        ensure_docker.assert_called_once_with()
        self.assertEqual(response.status_code, 200)
        self.assertIn("Docker is available", response.body.decode())

    def test_docker_test_route_reports_docker_errors(self) -> None:
        with patch(
            "apps.api.bati_api.routes.tbex.ensure_docker_available",
            side_effect=RuntimeError("socket unavailable"),
        ):
            response = docker_test()

        self.assertEqual(response.status_code, 500)
        self.assertIn("socket unavailable", response.body.decode())


if __name__ == "__main__":
    unittest.main()
