"""Pruebas unitarias / simuladas (sin telefono ni sessionid real)."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sam import http_liga, semillas, ranking


class TestSemillas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.http = self.root / "output" / "http"
        self.http.mkdir(parents=True)
        self.patches = [
            mock.patch.object(semillas, "HTTP_DIR", self.http),
            mock.patch.object(semillas, "OBSERVADOS", self.http / "observados.jsonl"),
            mock.patch.object(http_liga, "ROOT", self.root),
            mock.patch.object(http_liga, "HTTP_DIR", self.http),
            mock.patch.object(http_liga, "KNOWN_FILE", self.http / "conocidos.json"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_observe_writes_jsonl_and_conocidos(self):
        ok = semillas.observe("C2", username="creador_x", fuente="telefono", visible="Nombre")
        self.assertTrue(ok)
        lines = (self.http / "observados.jsonl").read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)
        row = json.loads(lines[0])
        self.assertEqual(row["username"], "creador_x")
        self.assertEqual(row["liga"], "C2")
        self.assertEqual(row["fuente"], "telefono")
        self.assertIn("visto", row)
        known = http_liga.load_known()
        self.assertEqual(known.get("creador_x"), "C2")

    def test_visible_name_is_not_used_as_username(self):
        ok = semillas.observe("B3", visible="Nombre Visible", fuente="telefono")
        self.assertTrue(ok)
        row = json.loads((self.http / "observados.jsonl").read_text(encoding="utf-8").strip())
        self.assertEqual(row["visible"], "Nombre Visible")
        self.assertNotIn("username", row)
        self.assertEqual(semillas.load_observados(), {})
        self.assertNotIn("Nombre Visible", http_liga.load_known())
        self.assertFalse((self.http / "conocidos.json").exists())

    def test_observe_rejects_bad_liga(self):
        self.assertFalse(semillas.observe("Z9", username="u"))
        self.assertFalse((self.http / "observados.jsonl").exists())

    def test_load_observados_last_wins(self):
        semillas.observe("B1", username="u1")
        semillas.observe("C3", username="u1")
        self.assertEqual(semillas.load_observados()["u1"], "C3")


class TestParseFeedAndLives(unittest.TestCase):
    def test_parse_feed_nested(self):
        raw = {
            "status_code": 0,
            "extra": {"max_time": 12345},
            "data": [
                {"data": {"id_str": "111", "owner": {"id_str": "222", "display_id": "host_a"}}},
                {"data": {"id_str": "111", "owner": {"id_str": "222", "unique_id": "dup"}}},
                {"data": {"id_str": "333", "owner_user_id": 444, "owner": {"uniqueId": "host_b"}}},
            ],
        }
        rooms = http_liga.parse_feed(raw)
        self.assertEqual(len(rooms), 2)
        self.assertEqual(rooms[0]["room_id"], "111")
        self.assertEqual(rooms[0]["anchor_id"], "222")
        self.assertEqual(rooms[0]["username"], "host_a")
        self.assertEqual(rooms[1]["username"], "host_b")

    def test_lives_in_rows(self):
        rows = [
            {"username": "a", "user_id": "1", "room_id": "10"},
            {"username": "b", "user_id": "2", "room_id": ""},
            {"username": "c", "user_id": "3", "room_id": "10"},
            {"username": "d", "user_id": "4", "room_id": "20"},
        ]
        lives = http_liga.lives_in_rows(rows)
        self.assertEqual([x["room_id"] for x in lives], ["10", "20"])

    def test_parse_owner_rank(self):
        raw = {
            "data": {
                "rank_view": {
                    "owner_rank": {"class_label": {"tip_text": "C1"}},
                    "ranks": [
                        {"rank": 1, "score_description": "10K", "room_id_str": "99",
                         "rank_user": {"display_id": "top1", "nickname": "T1", "id_str": "7"}},
                    ],
                }
            }
        }
        liga, rows = http_liga.parse(raw)
        self.assertEqual(liga, "C1")
        self.assertEqual(rows[0]["username"], "top1")
        self.assertEqual(rows[0]["room_id"], "99")


class TestExtractSimulated(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.http = self.root / "output" / "http"
        self.http.mkdir(parents=True)
        self.patches = [
            mock.patch.object(http_liga, "ROOT", self.root),
            mock.patch.object(http_liga, "HTTP_DIR", self.http),
            mock.patch.object(http_liga, "KNOWN_FILE", self.http / "conocidos.json"),
            mock.patch.object(semillas, "HTTP_DIR", self.http),
            mock.patch.object(semillas, "OBSERVADOS", self.http / "observados.jsonl"),
            mock.patch.object(http_liga, "_pause", lambda *a, **k: None),
            mock.patch.object(time, "sleep", lambda *a, **k: None),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def _rows(self, liga_users, live_room=None, live_user=None, live_id=None):
        rows = []
        for i, u in enumerate(liga_users, 1):
            rows.append({
                "puesto": i, "nombre_visible": u, "username": u, "puntos": "1",
                "user_id": str(1000 + i),
                "room_id": live_room if (live_user and u == live_user) else "",
            })
            if live_user and u == live_user and live_id:
                rows[-1]["user_id"] = live_id
        return rows

    def test_cold_start_uses_feed_then_board(self):
        """Sin conocidos: pide feed y clasifica la sala."""
        cfg = {**http_liga.DEFAULTS, "http_max_grupos_por_liga": 1, "http_max_feed": 1,
               "http_max_ranklist": 5, "http_delay_ranklist_sec": 0, "http_delay_feed_sec": 0}
        make_rows = self._rows

        def fake_feed(self):
            self.feeds += 1
            return [{"room_id": "R1", "anchor_id": "A1", "username": "feed_host"}]

        def fake_board(self, room_id, anchor_id):
            self.ranklists += 1
            return "C1", make_rows(["feed_host", "otro1", "otro2"])

        with mock.patch.object(http_liga.Client, "feed_lives", fake_feed), \
             mock.patch.object(http_liga.Client, "board", fake_board), \
             mock.patch.object(http_liga.Client, "lookup", lambda *a, **k: None):
            groups, client = http_liga.extract(["C1"], cfg, session="fake_session_token_xxxx")
        self.assertIn("C1", groups)
        self.assertEqual(client.feeds, 1)
        self.assertEqual(client.ranklists, 1)
        self.assertGreaterEqual(len(http_liga.load_known()), 3)

    def test_chains_room_id_without_lookup(self):
        """Tras un ranking, las salas con room_id se piden sin lookup."""
        cfg = {**http_liga.DEFAULTS, "http_max_grupos_por_liga": 2, "http_max_feed": 0,
               "http_max_ranklist": 10, "http_delay_ranklist_sec": 0, "http_delay_lookup_sec": 0}
        http_liga.save_known({"seed_a": "C1"})
        boards = []

        def fake_lookup(self, user):
            self.lookups += 1
            if user == "seed_a":
                return "R1", "A1"
            return None

        def fake_board(self, room_id, anchor_id):
            self.ranklists += 1
            boards.append(room_id)
            if room_id == "R1":
                # grupo C1 + apunta a otra sala en vivo
                rows = [
                    {"puesto": 1, "nombre_visible": "a", "username": "seed_a", "puntos": "1",
                     "user_id": "A1", "room_id": ""},
                    {"puesto": 2, "nombre_visible": "b", "username": "live_b", "puntos": "1",
                     "user_id": "A2", "room_id": "R2"},
                ]
                return "C1", rows
            rows = [
                {"puesto": 1, "nombre_visible": "x", "username": "other_group", "puntos": "1",
                 "user_id": "A2", "room_id": ""},
                {"puesto": 2, "nombre_visible": "y", "username": "y2", "puntos": "1",
                 "user_id": "A9", "room_id": ""},
            ]
            return "C1", rows

        with mock.patch.object(http_liga.Client, "lookup", fake_lookup), \
             mock.patch.object(http_liga.Client, "board", fake_board), \
             mock.patch.object(http_liga.Client, "feed_lives", lambda self: (_ for _ in ()).throw(
                 http_liga.CapReached("feed"))):
            groups, client = http_liga.extract(["C1"], cfg, session="fake_session_token_xxxx")
        self.assertEqual(boards, ["R1", "R2"])
        self.assertEqual(client.lookups, 1)  # solo el seed; R2 fue encadenado
        self.assertEqual(len(groups["C1"]), 2)

    def test_other_league_chain_waits_until_wanted_seeds_tried(self):
        """No pide rankings de otra liga mientras queden conocidos de la liga pedida."""
        cfg = {**http_liga.DEFAULTS, "http_max_grupos_por_liga": 1, "http_max_feed": 0,
               "http_max_ranklist": 2, "http_max_lookups": 80,
               "http_delay_ranklist_sec": 0, "http_delay_lookup_sec": 0}
        known = {f"c1_off_{i}": "C1" for i in range(45)}
        known["b2_live"] = "B2"
        http_liga.save_known(known)
        lookups = []
        boards = []

        def fake_lookup(self, user):
            self.lookups += 1
            lookups.append(user)
            if user == "b2_live":
                return "RB2", "AB2"
            return None

        def fake_board(self, room_id, anchor_id):
            self.ranklists += 1
            boards.append((room_id, len(lookups)))
            rows = [
                {"puesto": 1, "nombre_visible": "b", "username": "b2_live", "puntos": "1",
                 "user_id": "AB2", "room_id": ""},
                {"puesto": 2, "nombre_visible": "x", "username": "b2_chain", "puntos": "1",
                 "user_id": "AX", "room_id": "RB2b"},
            ]
            if room_id == "RB2b":
                rows = [{"puesto": 1, "nombre_visible": "x", "username": "b2_chain", "puntos": "1",
                         "user_id": "AX", "room_id": ""}]
            return "B2", rows

        with mock.patch.object(http_liga.Client, "lookup", fake_lookup), \
             mock.patch.object(http_liga.Client, "board", fake_board), \
             mock.patch.object(http_liga.random, "shuffle", lambda seq: None):
            groups, client = http_liga.extract(["C1"], cfg, session="fake_session_token_xxxx")
        self.assertNotIn("C1", groups)
        c1_lookups = [u for u in lookups if u.startswith("c1_off_")]
        self.assertEqual(len(c1_lookups), 45)
        self.assertIn("b2_live", lookups)
        # Ningun ranking antes de haber mirado los 45 conocidos de C1.
        self.assertTrue(boards)
        self.assertGreaterEqual(boards[0][1], 45)
        self.assertEqual(boards[0][0], "RB2")
        # Con tope 2 no se pueden gastar los dos rankings en la cadena B2
        # antes de terminar los lookups de C1.
        self.assertLessEqual(client.ranklists, 2)


class TestSeedReadWithoutTaps(unittest.TestCase):
    def _live_root(self, host_text, extra_at=None):
        import xml.etree.ElementTree as ET
        root = ET.Element("hierarchy")
        ET.SubElement(root, "node", {
            "resource-id": "com.zhiliaoapp.musically:id/user_name",
            "text": host_text,
            "bounds": "[40,90][420,170]",
            "package": "com.zhiliaoapp.musically",
        })
        if extra_at:
            ET.SubElement(root, "node", {
                "text": extra_at,
                "bounds": "[40,180][300,230]",
                "package": "com.zhiliaoapp.musically",
            })
        return root

    def test_reads_at_only_when_already_visible(self):
        visible, username = ranking._host_visible_and_at(self._live_root("Nick", "@host_real"))
        self.assertEqual(visible, "Nick")
        self.assertEqual(username, "host_real")
        visible, username = ranking._host_visible_and_at(self._live_root("Nick"))
        self.assertEqual(visible, "Nick")
        self.assertIsNone(username)

    def test_record_does_not_tap_or_dump(self):
        calls = {"tree": 0, "click": 0, "press": 0}

        def boom_tree(*a, **k):
            calls["tree"] += 1
            raise AssertionError("no debe volcar la pantalla otra vez")

        saved = []
        root = self._live_root("SoloNombre")
        with mock.patch.object(ranking, "_tree", boom_tree), \
             mock.patch.object(ranking, "_username_from_live", side_effect=AssertionError("no tocar")), \
             mock.patch("sam.semillas.observe", side_effect=lambda *a, **k: saved.append(k) or True):
            ranking._record_seen_league(root, "D2")
        self.assertEqual(calls["tree"], 0)
        self.assertEqual(saved[0].get("username"), None)
        self.assertEqual(saved[0].get("visible"), "SoloNombre")


class TestPollHelpers(unittest.TestCase):
    def test_poll_returns_as_soon_as_true(self):
        hits = {"n": 0}

        def pred():
            hits["n"] += 1
            return hits["n"] >= 2

        with mock.patch.object(ranking, "sleep", lambda *a, **k: None):
            t0 = time.perf_counter()
            ok = ranking._poll(pred, timeout=5.0, interval=0.01)
            elapsed = time.perf_counter() - t0
        self.assertTrue(ok)
        self.assertLess(elapsed, 0.5)
        self.assertEqual(hits["n"], 2)

    def test_ensure_in_live_polls_instead_of_fixed_5s(self):
        class FakeD:
            def __init__(self):
                self.n = 0

            def app_current(self):
                self.n += 1
                # Tras el click (n crece), entra al LIVE en el 2.o sondeo del poll
                if self.n >= 3:
                    return {"activity": "com.zhiliaoapp.musically.LivePlayActivity"}
                return {"activity": "com.ss.android.ugc.aweme.main.MainActivity"}

            def click(self, *a):
                pass

            def press(self, *a):
                pass

        sleeps = []
        with mock.patch.object(ranking, "sleep", lambda s, jitter=True: sleeps.append(s)), \
             mock.patch.object(ranking, "_tree", side_effect=Exception("no tree")), \
             mock.patch.object(ranking, "_set_screen", lambda d: None):
            ok = ranking.ensure_in_live(FakeD(), tries=2)
        self.assertTrue(ok)
        # No debe haber un sleep fijo de 5.0 como antes (el fallo era 4 x 5 s).
        self.assertTrue(all(s < 5.0 for s in sleeps))
        self.assertNotIn(5.0, sleeps)


class TestCleanSession(unittest.TestCase):
    def test_never_echoes_secret_helpers(self):
        v = http_liga.clean_session("sessionid=AbCdEfGhIjKlMnOpQrStUvWxYz012345;")
        self.assertTrue(v)
        self.assertNotIn("sessionid=", v)


if __name__ == "__main__":
    unittest.main()
