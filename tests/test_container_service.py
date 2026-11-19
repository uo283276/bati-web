from __future__ import annotations

import unittest
import unittest.mock
from unittest.mock import patch

from apps.api.bati_api.services.container_service import (
    BATI_WORKDIR,
    _bind_mount_args,
    _validate_host_bind_mapping,
    get_bati_container_name,
)
from apps.api.bati_api.routes.tbex import docker_test


class ContainerServiceTests(unittest.TestCase):
    def test_container_name_depends_on_external_mounts(self) -> None:
        root = "/tmp/bati-ws"
        plain = get_bati_container_name(root)
        with_mount = get_bati_container_name(root, {"projects/p/genome_ab12cd34": "/data/genome"})
        other_mount = get_bati_container_name(root, {"projects/q/genome_ef56ab78": "/data/other"})

        self.assertEqual(plain, get_bati_container_name(root, {}))
        self.assertNotEqual(plain, with_mount)
        self.assertNotEqual(with_mount, other_mount)

    def test_new_container_sets_expected_workdir(self) -> None:
        from apps.api.bati_api.services import container_service as cs

        calls: list[list[str]] = []

        def fake_docker(args, **_kwargs):
            calls.append(args)
            return unittest.mock.Mock(returncode=0, stdout="", stderr="")

        with patch.object(cs, "_container_exists", return_value=False), \
             patch.object(cs, "_container_running", return_value=False), \
             patch.object(cs, "ensure_docker_available"), \
             patch.object(cs, "_run_docker_cmd", side_effect=fake_docker), \
             patch("os.makedirs"):
            cs.ensure_bati_container("/tmp/bati-ws")

        run_cmd = next(c for c in calls if c and c[0] == "run")
        self.assertIn("-w", run_cmd)
        self.assertEqual(run_cmd[run_cmd.index("-w") + 1], BATI_WORKDIR)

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
