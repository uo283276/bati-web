from __future__ import annotations

import unittest
import unittest.mock
from unittest.mock import patch

from apps.api.bati_api.infrastructure.docker_containers import (
    BATI_WORKDIR,
    _mount_args,
    get_bati_container_name,
)
from apps.api.bati_api.routes.system import docker_test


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
        from apps.api.bati_api.infrastructure import docker_containers as cs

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

    def test_container_match_uses_mount_fingerprint_not_reported_sources(self) -> None:
        from apps.api.bati_api.infrastructure import docker_containers as cs

        expected = {"/home/test/project-workspace": ("bind", "/Users/ana/data")}
        labels = {
            cs.REVISION_LABEL: cs.BATI_CONTAINER_REVISION,
            cs.MOUNTS_LABEL: cs._mounts_fingerprint(expected),
        }
        info = {
            "Config": {"WorkingDir": BATI_WORKDIR, "Labels": labels, "Image": cs.get_settings().bati_image},
            # Docker Desktop may report a different spelling of the same source.
            "Mounts": [{"Type": "bind", "Source": "/host_mnt/Users/ana/data",
                        "Destination": "/home/test/project-workspace"}],
        }
        with patch.object(cs, "_inspect_container", return_value=info), \
             patch.object(cs, "_expected_mounts", return_value=expected):
            self.assertTrue(cs._container_matches_config("c", "/Users/ana/data"))

        changed = {"/home/test/project-workspace": ("bind", "/Users/ana/other")}
        with patch.object(cs, "_inspect_container", return_value=info), \
             patch.object(cs, "_expected_mounts", return_value=changed):
            self.assertFalse(cs._container_matches_config("c", "/Users/ana/other"))

    def test_mount_args_use_structured_docker_mount_syntax(self) -> None:
        self.assertEqual(
            _mount_args(("bind", r"C:\Users\maria\BATI-data"), "/home/test/project-workspace"),
            [
                "--mount",
                r"type=bind,source=C:\Users\maria\BATI-data,target=/home/test/project-workspace",
            ],
        )
        self.assertEqual(
            _mount_args(("volume", "bati_bati-projects"), "/home/test/bati-projects"),
            ["--mount", "type=volume,source=bati_bati-projects,target=/home/test/bati-projects"],
        )

    def test_bati_user_setting(self) -> None:
        from apps.api.bati_api.infrastructure import docker_containers as cs
        import tempfile, os

        cs._daemon_maps_file_ownership.cache_clear()
        with tempfile.TemporaryDirectory() as folder:
            st = os.stat(folder)
            owner = f"{st.st_uid}:{st.st_gid}"
            cases = [
                ("1000:1000", False, "1000:1000"),
                ("root", False, None),
                ("auto", True, None),  # Docker Desktop maps ownership itself
                ("auto", False, owner if st.st_uid else None),
            ]
            for value, desktop, expected in cases:
                with self.subTest(value=value, desktop=desktop), \
                     patch.dict(os.environ, {"BATI_USER": value}), \
                     patch.object(cs, "_daemon_maps_file_ownership", return_value=desktop):
                    self.assertEqual(cs.get_bati_user(folder), expected)
                    self.assertEqual(cs.bati_exec_user_args(folder), ["--user", expected] if expected else [])

            with patch.dict(os.environ, {"BATI_USER": "maria"}), self.assertRaises(RuntimeError):
                cs.get_bati_user(folder)

    def test_new_container_hands_workdir_to_bati_user(self) -> None:
        from apps.api.bati_api.infrastructure import docker_containers as cs

        calls: list[list[str]] = []

        def fake_docker(args, **_kwargs):
            calls.append(args)
            return unittest.mock.Mock(returncode=0, stdout="", stderr="")

        with patch.object(cs, "_container_exists", return_value=False), \
             patch.object(cs, "_container_running", return_value=False), \
             patch.object(cs, "ensure_docker_available"), \
             patch.object(cs, "get_bati_user", return_value="1000:1001"), \
             patch.object(cs, "_run_docker_cmd", side_effect=fake_docker), \
             patch("os.makedirs"):
            cs.ensure_bati_container("/tmp/bati-ws")

        run_cmd = next(c for c in calls if c and c[0] == "run")
        self.assertIn(f"{cs.USER_LABEL}=1000:1001", run_cmd)
        self.assertIn("chown 1000:1001 /home/test/workspace", run_cmd[-1])

    def test_docker_test_route_reports_available_docker(self) -> None:
        with patch("apps.api.bati_api.services.system_checks.ensure_docker_available") as ensure_docker:
            response = docker_test()

        ensure_docker.assert_called_once_with()
        self.assertEqual(response.status_code, 200)
        self.assertIn("Docker is available", response.body.decode())

    def test_docker_test_route_reports_docker_errors(self) -> None:
        with patch(
            "apps.api.bati_api.services.system_checks.ensure_docker_available",
            side_effect=RuntimeError("socket unavailable"),
        ):
            response = docker_test()

        self.assertEqual(response.status_code, 500)
        self.assertIn("socket unavailable", response.body.decode())



class ContainerConcurrencyTests(unittest.TestCase):
    def test_same_container_is_prepared_by_one_thread_at_a_time(self) -> None:
        import threading
        import time
        from apps.api.bati_api.infrastructure import docker_containers

        inside = {"now": 0, "max": 0}
        lock = threading.Lock()

        def slow(name, workspace_root, external_mounts):
            with lock:
                inside["now"] += 1
                inside["max"] = max(inside["max"], inside["now"])
            time.sleep(0.05)
            with lock:
                inside["now"] -= 1
            return name

        with patch.object(docker_containers, "_ensure_bati_container", side_effect=slow), \
             patch.object(docker_containers, "get_bati_container_name", return_value="bati-web-session-x"):
            threads = [threading.Thread(target=docker_containers.ensure_bati_container, args=("/ws",))
                       for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(inside["max"], 1)


if __name__ == "__main__":
    unittest.main()
