#!/usr/bin/env python3
"""Good Neighbours cap is a config preference. Default is uncapped.

Handles and names here are fictional.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import good_neighbours as gn
import good_neighbours_page as gn_page
import x_neighbours as xn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def people(count, start=1):
    rows = []
    for index in range(start, start + count):
        rows.append({
            "id": str(8000 + index),
            "username": f"neighbour{index}",
            "name": f"Neighbour {index}",
            "added": "2026-11-01",
        })
    return rows


def write_list(path, rows):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"version": 1, "neighbours": rows}, fh)
        fh.write("\n")


def write_config(path, cap):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"good_neighbours_cap": cap}, fh)
        fh.write("\n")


class UncappedStoreTest(unittest.TestCase):
    def test_good_neighbours_loads_and_saves_twenty_one(self):
        folder = tempfile.mkdtemp(prefix="xn-gn-uncapped-")
        path = os.path.join(folder, "good_neighbours.json")
        rows = people(21)
        write_list(path, rows)
        loaded = gn.load(path)
        self.assertEqual(len(loaded), 21)
        self.assertEqual(loaded[-1]["username"], "neighbour21")
        gn.save(path, loaded)
        with open(path, encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(len(saved["neighbours"]), 21)
        self.assertEqual(saved["neighbours"][-1]["username"], "neighbour21")

    def test_x_neighbours_loads_twenty_one_by_default(self):
        folder = tempfile.mkdtemp(prefix="xn-load-uncapped-")
        path = os.path.join(folder, "good_neighbours.json")
        write_list(path, people(21))
        loaded = xn.load_good_neighbours(path)
        self.assertEqual(len(loaded), 21)
        self.assertEqual(loaded[-1]["username"], "neighbour21")
        self.assertIsNone(xn.DEFAULTS["good_neighbours_cap"])

    def test_add_accepts_a_twenty_first_person_when_uncapped(self):
        folder = tempfile.mkdtemp(prefix="xn-gn-add-")
        path = os.path.join(folder, "good_neighbours.json")
        write_list(path, people(20))
        result = subprocess.run(
            [sys.executable, os.path.join(ROOT, "good_neighbours.py"),
             "--file", path, "add", "neighbour21", "--id", "8021",
             "--name", "Neighbour 21"],
            cwd=ROOT, check=False, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["neighbours"]), 21)
        self.assertEqual(len(gn.load(path)), 21)


class ConfiguredCapTest(unittest.TestCase):
    def test_good_neighbours_enforces_cap_five(self):
        folder = tempfile.mkdtemp(prefix="xn-gn-cap5-")
        path = os.path.join(folder, "good_neighbours.json")
        write_list(path, people(8))
        loaded = gn.load(path, cap=5)
        self.assertEqual(len(loaded), 5)
        self.assertEqual([row["username"] for row in loaded],
                         [f"neighbour{i}" for i in range(1, 6)])
        gn.save(path, people(8), cap=5)
        with open(path, encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(len(saved["neighbours"]), 5)

        write_list(path, people(5))
        result = subprocess.run(
            [sys.executable, os.path.join(ROOT, "good_neighbours.py"),
             "--file", path, "--cap", "5", "add", "neighbour6",
             "--id", "8006", "--name", "Neighbour 6"],
            cwd=ROOT, check=False, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertFalse(payload["ok"])
        self.assertIn("5", payload["error"])
        self.assertEqual(len(gn.load(path, cap=5)), 5)

    def test_config_cap_five_and_cli_override(self):
        folder = tempfile.mkdtemp(prefix="xn-gn-config-")
        path = os.path.join(folder, "good_neighbours.json")
        config = os.path.join(folder, "config.json")
        write_list(path, people(8))
        write_config(config, 5)
        listed = subprocess.run(
            [sys.executable, os.path.join(ROOT, "good_neighbours.py"),
             "--file", path, "--config", config, "list"],
            cwd=ROOT, check=True, capture_output=True, text=True,
        )
        payload = json.loads(listed.stdout)
        self.assertEqual(len(payload["neighbours"]), 5)

        override = subprocess.run(
            [sys.executable, os.path.join(ROOT, "good_neighbours.py"),
             "--file", path, "--config", config, "--cap", "0", "list"],
            cwd=ROOT, check=True, capture_output=True, text=True,
        )
        self.assertEqual(len(json.loads(override.stdout)["neighbours"]), 8)

    def test_x_neighbours_enforces_cap_five(self):
        folder = tempfile.mkdtemp(prefix="xn-load-cap5-")
        path = os.path.join(folder, "good_neighbours.json")
        write_list(path, people(8))
        loaded = xn.load_good_neighbours(path, cap=5)
        self.assertEqual(len(loaded), 5)
        self.assertEqual(loaded[-1]["username"], "neighbour5")

    def test_x_neighbours_config_and_cli_cap_five(self):
        folder = tempfile.mkdtemp(prefix="xn-run-cap5-")
        path = os.path.join(folder, "good_neighbours.json")
        config = os.path.join(folder, "config.json")
        out = os.path.join(folder, "out")
        write_list(path, people(8))
        with open(config, "w", encoding="utf-8") as fh:
            json.dump({
                "handle": "fewcreator",
                "user_id": "800001",
                "good_neighbours_cap": 5,
            }, fh)
        cmd = [
            sys.executable, os.path.join(ROOT, "x_neighbours.py"),
            "--config", config,
            "--data", os.path.join(ROOT, "examples", "few"),
            "--good-neighbours", path,
            "--out", out,
            "--now", "2026-11-04T18:00:00Z",
            "--windows", "day",
            "--no-picture",
        ]
        result = subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True, text=True)
        canvas = json.loads(result.stdout)["day"]["good_neighbours_page"]["page_canvas"]
        with open(canvas, encoding="utf-8") as fh:
            source = fh.read()
        self.assertIn("https://x.com/neighbour5", source)
        self.assertNotIn("https://x.com/neighbour6", source)

        out_cli = os.path.join(folder, "out-cli")
        cli = subprocess.run(
            cmd + ["--good-neighbours-cap", "0", "--out", out_cli],
            cwd=ROOT, check=True, capture_output=True, text=True,
        )
        canvas = json.loads(cli.stdout)["day"]["good_neighbours_page"]["page_canvas"]
        with open(canvas, encoding="utf-8") as fh:
            source = fh.read()
        self.assertIn("https://x.com/neighbour8", source)

    def test_negative_cap_is_rejected(self):
        with self.assertRaises(ValueError):
            gn.resolve_cap(-1)
        with self.assertRaises(ValueError):
            xn.resolve_good_neighbours_cap(-3)


class PageModelTest(unittest.TestCase):
    def test_build_model_lists_twenty_one_neighbours(self):
        neighbours = people(21)
        model = gn_page.build_model(neighbours, [])
        listed = model["sections"][1]["items"]
        self.assertEqual(len(listed), 21)
        blob = json.dumps(model)
        self.assertIn("Neighbour 21 (@neighbour21)", blob)
        self.assertIn("https://x.com/neighbour21", blob)
        self.assertIn("21 people", model["summary"])
        source = gn_page.render_canvas(model)
        self.assertIn("https://x.com/neighbour21", source)
        self.assertIn("Neighbour 1 (@neighbour1)", source)

    def test_page_cli_lists_twenty_one_neighbours(self):
        folder = tempfile.mkdtemp(prefix="xn-gn-page-21-")
        path = os.path.join(folder, "good_neighbours.json")
        out = os.path.join(folder, "out")
        write_list(path, people(21))
        result = subprocess.run(
            [sys.executable, os.path.join(ROOT, "good_neighbours_page.py"),
             "--data", os.path.join(ROOT, "examples", "few"),
             "--user-id", "800001", "--good-neighbours", path, "--out", out],
            cwd=ROOT, check=True, capture_output=True, text=True,
        )
        payload = json.loads(result.stdout)
        self.assertTrue(payload["send"])
        with open(payload["page_canvas"], encoding="utf-8") as fh:
            source = fh.read()
        self.assertIn("https://x.com/neighbour21", source)
        self.assertIn("21 people", source)


if __name__ == "__main__":
    unittest.main()
