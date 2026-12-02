from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.api.bati_api.services.file_browser_service import list_directory
from apps.api.bati_api.infrastructure.host_mounts import browse_roots
from apps.api.bati_api.infrastructure.paths import (
    bind_mount_spec,
    to_container_accessible_path,
    to_user_visible_path,
)

INSPECT = "apps.api.bati_api.infrastructure.host_mounts._inspect_self_mounts"
IN_DOCKER = "apps.api.bati_api.infrastructure.paths.running_in_docker"

BASE_ENV = {
    "WORKSPACE_DIR": "/data",
    "PROJECTS_DIR": "/bati-projects",
    "PROJECTS_HOST_DIR": "",
    "HOST_MOUNT_DIR": "",
    "HOST_ROOT_DIR": "/",
    "DATA_1": "",
    "DATA_2": "",
    "DATA_3": "",
    "DATA_4": "",
    "DATA_5": "",
}


def _bind(destination: str, source: str) -> dict:
    return {"Type": "bind", "Source": source, "Destination": destination}


def _volume(destination: str, name: str) -> dict:
    return {
        "Type": "volume",
        "Name": name,
        "Source": f"/var/lib/docker/volumes/{name}/_data",
        "Destination": destination,
    }


SOCKET = _bind("/var/run/docker.sock", "/var/run/docker.sock")


class MacOrLinuxDataRootsTests(unittest.TestCase):
    def setUp(self) -> None:
        env = {**BASE_ENV, "DATA_1": "/Users/ana/BATI-data", "DATA_2": "/Volumes/Genomes"}
        mounts = (
            SOCKET,
            _volume("/bati-projects", "bati_bati-projects"),
            _bind("/data/1", "/Users/ana/BATI-data"),
            _bind("/data/2", "/Volumes/Genomes"),
            _volume("/data/3", "bati_bati-unused-3"),
        )
        self.patches = [patch.dict(os.environ, env), patch(INSPECT, return_value=mounts)]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()

    def test_host_paths_map_to_their_data_slot(self) -> None:
        self.assertEqual(to_container_accessible_path("/Volumes/Genomes/huso.fna"), "/data/2/huso.fna")
        self.assertEqual(to_container_accessible_path("/Users/ana/BATI-data/prots"), "/data/1/prots")
        self.assertEqual(to_container_accessible_path("/data/1/prots"), "/data/1/prots")
        self.assertEqual(to_user_visible_path("/data/2/huso.fna"), "/Volumes/Genomes/huso.fna")

    def test_bind_sources_and_named_volumes(self) -> None:
        self.assertEqual(bind_mount_spec("/Volumes/Genomes/huso.fna"), ("bind", "/Volumes/Genomes/huso.fna"))
        self.assertEqual(bind_mount_spec("/data/1/prots"), ("bind", "/Users/ana/BATI-data/prots"))
        self.assertEqual(bind_mount_spec("/bati-projects"), ("volume", "bati_bati-projects"))
        with self.assertRaises(RuntimeError):
            bind_mount_spec("/bati-projects/demo")

    def test_unshared_paths_are_rejected_in_docker(self) -> None:
        with patch(IN_DOCKER, return_value=True):
            with self.assertRaisesRegex(RuntimeError, "DATA_1..DATA_5"):
                bind_mount_spec("/Users/bob/elsewhere/genome.fa")

    def test_browse_roots_are_the_used_data_folders(self) -> None:
        self.assertEqual([m.container_path for m in browse_roots()], ["/data/1", "/data/2"])


class WindowsDataRootsTests(unittest.TestCase):
    def setUp(self) -> None:
        env = {**BASE_ENV, "DATA_1": r"C:\Users\ana\BATI-data", "DATA_2": r"D:\genomes"}
        mounts = (
            SOCKET,
            _bind("/data/1", "/run/desktop/mnt/host/c/Users/ana/BATI-data"),
            _bind("/data/2", "/run/desktop/mnt/host/d/genomes"),
        )
        self.patches = [patch.dict(os.environ, env), patch(INSPECT, return_value=mounts)]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()

    def test_windows_paths_on_several_drives(self) -> None:
        self.assertEqual(to_container_accessible_path(r"D:\genomes\huso.fna"), "/data/2/huso.fna")
        self.assertEqual(to_container_accessible_path(r"d:\Genomes\huso.fna"), "/data/2/huso.fna")
        self.assertEqual(to_user_visible_path("/data/1/prots"), r"C:\Users\ana\BATI-data\prots")

    def test_bind_source_uses_the_daemon_spelling(self) -> None:
        self.assertEqual(
            bind_mount_spec(r"D:\genomes\sub\huso.fna"),
            ("bind", "/run/desktop/mnt/host/d/genomes/sub/huso.fna"),
        )


class HandAddedMountTests(unittest.TestCase):
    def test_bind_without_data_variable_is_still_usable(self) -> None:
        mounts = (_bind("/data/genomas", "/run/desktop/mnt/host/e/genomas"),)
        with patch.dict(os.environ, BASE_ENV), patch(INSPECT, return_value=mounts):
            self.assertEqual(to_user_visible_path("/data/genomas/x.fa"), r"E:\genomas\x.fa")
            self.assertEqual(to_container_accessible_path(r"E:\genomas\x.fa"), "/data/genomas/x.fa")


class MultiRootFileBrowserTests(unittest.TestCase):
    def test_browser_lists_shared_folders_then_enters_them(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "one"
            second = Path(tmp) / "two"
            (first / "prots").mkdir(parents=True)
            second.mkdir()
            mounts = (_bind(str(first), "/Users/ana/one"), _bind(str(second), "/Volumes/two"))
            with patch.dict(os.environ, BASE_ENV), patch(INSPECT, return_value=mounts):
                top = list_directory(None)
                self.assertEqual(top["current_path"], "")
                self.assertIsNone(top["parent_path"])
                self.assertEqual([i["path"] for i in top["items"]], ["/Users/ana/one", "/Volumes/two"])

                inside = list_directory("/Users/ana/one")
                self.assertEqual(inside["parent_path"], "")
                self.assertEqual(inside["items"][0]["path"], "/Users/ana/one/prots")

                deeper = list_directory("/Users/ana/one/prots")
                self.assertEqual(deeper["parent_path"], "/Users/ana/one")


if __name__ == "__main__":
    unittest.main()
