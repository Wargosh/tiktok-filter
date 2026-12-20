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

from sam import http_liga, semillas, ranking, export, device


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
        self.assertTrue((self.http / "conocidos.json").exists())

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

    def test_non_prio_pool_over_40_is_not_truncated(self):
        """Si prio=False y hay >40 conocidos, no corta tras el primer lote de 40."""
        cfg = {**http_liga.DEFAULTS, "http_max_grupos_por_liga": 1, "http_max_feed": 0,
               "http_max_ranklist": 5, "http_max_lookups": 80,
               "http_delay_ranklist_sec": 0, "http_delay_lookup_sec": 0}
        known = {f"b1_{i:02d}": "B1" for i in range(55)}
        http_liga.save_known(known)
        lookups = []

        def fake_lookup(self, user):
            self.lookups += 1
            lookups.append(user)
            if user == "b1_50":
                return "RC1", "AC1"
            return None

        make_rows = self._rows

        def fake_board(self, room_id, anchor_id):
            self.ranklists += 1
            return "C1", make_rows(["b1_50", "c1_peer"])

        with mock.patch.object(http_liga.Client, "lookup", fake_lookup), \
             mock.patch.object(http_liga.Client, "board", fake_board), \
             mock.patch.object(http_liga.random, "shuffle", lambda seq: None):
            groups, client = http_liga.extract(["C1"], cfg, session="fake_session_token_xxxx")
        self.assertIn("C1", groups)
        self.assertIn("b1_50", lookups)
        self.assertEqual(client.lookups, 51)
        self.assertEqual(client.ranklists, 1)

    def test_queue_dedup_unknown_priority_and_host_not_repeated(self):
        """Deduplica live_queue, prioriza sala desconocida sobre otra liga y no repite room_id."""
        cfg = {**http_liga.DEFAULTS, "http_max_grupos_por_liga": 1, "http_max_feed": 2,
               "http_max_ranklist": 10, "http_max_lookups": 20,
               "http_delay_ranklist_sec": 0, "http_delay_lookup_sec": 0,
               "http_delay_feed_sec": 0}
        http_liga.save_known({"other_b2": "B2"})
        board_calls = []

        def fake_lookup(self, user):
            self.lookups += 1
            if user == "other_b2":
                # Devuelve la misma sala que luego se ve en el feed/ranking
                return "RB2", "AB2"
            return None

        make_rows = self._rows

        def fake_board(self, room_id, anchor_id):
            self.ranklists += 1
            board_calls.append(room_id)
            if room_id == "RB2":
                # Host other_b2 fuera del top 99; apunta a sala B2 conocida y sala desconocida
                return "B2", [
                    {"puesto": 1, "nombre_visible": "b", "username": "b2_peer", "puntos": "1",
                     "user_id": "AB2P", "room_id": "RB2_KNOWN"},
                    {"puesto": 2, "nombre_visible": "b2", "username": "b2_peer", "puntos": "1",
                     "user_id": "AB2P", "room_id": "RB2_KNOWN"},
                ]
            if room_id == "R_UNK":
                return "C1", make_rows(["mystery_host", "c1_u2"])
            return "B2", make_rows(["b2_peer", "b2_x"])

        def fake_feed(self):
            self.feeds += 1
            # Incluye una sala duplicada y una desconocida
            return [
                {"room_id": "RB2_KNOWN", "anchor_id": "AB2P", "username": "b2_peer"},
                {"room_id": "R_UNK", "anchor_id": "AM", "username": "mystery_host"},
                {"room_id": "R_UNK", "anchor_id": "AM", "username": "mystery_host"},
            ]

        with mock.patch.object(http_liga.Client, "lookup", fake_lookup), \
             mock.patch.object(http_liga.Client, "board", fake_board), \
             mock.patch.object(http_liga.Client, "feed_lives", fake_feed), \
             mock.patch.object(http_liga.random, "shuffle", lambda seq: None):
            groups, _ = http_liga.extract(["C1"], cfg, session="fake_session_token_xxxx")
        self.assertIn("C1", groups)
        # No debe repetir ninguna sala
        self.assertEqual(len(board_calls), len(set(board_calls)))
        # En conocidos.json el anfitrion fuera del top 99 tambien queda en su liga
        known = http_liga.load_known()
        self.assertEqual(known.get("other_b2"), "B2")
        self.assertEqual(known.get("mystery_host"), "C1")

    def test_unknown_room_preferred_over_other_league_in_queue(self):
        """En drain_live_queue(False), sala sin liga conocida va antes que sala de otra liga."""
        cfg = {**http_liga.DEFAULTS, "http_max_grupos_por_liga": 1, "http_max_feed": 1,
               "http_max_ranklist": 5, "http_delay_ranklist_sec": 0, "http_delay_feed_sec": 0}
        http_liga.save_known({"b2_host": "B2"})
        order = []

        def fake_feed(self):
            self.feeds += 1
            return [
                {"room_id": "R_B2", "anchor_id": "AB2", "username": "b2_host"},
                {"room_id": "R_UNK", "anchor_id": "AU", "username": "unk_host"},
            ]

        make_rows = self._rows

        def fake_board(self, room_id, anchor_id):
            self.ranklists += 1
            order.append(room_id)
            if room_id == "R_UNK":
                return "C1", make_rows(["unk_host", "c1_2"])
            return "B2", make_rows(["b2_host", "b2_2"])

        with mock.patch.object(http_liga.Client, "lookup", lambda *a, **k: None), \
             mock.patch.object(http_liga.Client, "feed_lives", fake_feed), \
             mock.patch.object(http_liga.Client, "board", fake_board):
            groups, _ = http_liga.extract(["C1"], cfg, session="fake_session_token_xxxx")
        self.assertIn("C1", groups)
        self.assertEqual(order[0], "R_UNK")

    def test_feed_empty_page_one_does_not_retry_immediately(self):
        """Si webcast/feed devuelve 0 salas en pagina 1, marca _feed_dead y no reintenta."""
        cfg = {**http_liga.DEFAULTS, "http_max_grupos_por_liga": 1, "http_max_feed": 3,
               "http_max_ranklist": 5, "http_delay_feed_sec": 0}
        calls = {"n": 0}

        def fake_get(url, cookie=None):
            calls["n"] += 1
            return {"status_code": 0, "data": []}

        with mock.patch.object(http_liga, "_get", fake_get):
            groups, client = http_liga.extract(["C1"], cfg, session="fake_session_token_xxxx")
        self.assertEqual(groups, {})
        self.assertEqual(calls["n"], 1)
        self.assertEqual(client.feeds, 1)
        self.assertTrue(client._feed_dead)

    def test_export_save_updates_conocidos(self):
        """export.save() sincroniza los @ extraidos por el telefono hacia conocidos.json."""
        class FakeSheet:
            title = ""

            def append(self, row):
                pass

        class FakeWB:
            def __init__(self):
                self.active = FakeSheet()

            def save(self, path):
                Path(path).write_bytes(b"fake-xlsx")

        fake_openpyxl = type(sys)("openpyxl")
        fake_openpyxl.Workbook = FakeWB
        http_liga.save_known({"migrado": "B3", "queda": "B3"})
        rows = [
            {"puesto": "1", "nombre_visible": "M", "username": "migrado", "puntos": "10K"},
            {"puesto": "2", "nombre_visible": "N", "username": "nuevo_c2", "puntos": "9K"},
        ]
        with mock.patch.object(export, "ROOT", self.root), \
             mock.patch.dict(sys.modules, {"openpyxl": fake_openpyxl}):
            export.save(rows, "C2")
        known = http_liga.load_known()
        self.assertEqual(known.get("migrado"), "C2")
        self.assertEqual(known.get("nuevo_c2"), "C2")
        self.assertEqual(known.get("queda"), "B3")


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

    def test_host_at_ignores_other_app_notification(self):
        """No captura @usuario proveniente de notificaciones de otra app."""
        import xml.etree.ElementTree as ET
        root = ET.Element("hierarchy")
        ET.SubElement(root, "node", {
            "resource-id": "com.zhiliaoapp.musically:id/user_name",
            "text": "HostTikTok",
            "bounds": "[40,90][420,170]",
            "package": "com.zhiliaoapp.musically",
        })
        ET.SubElement(root, "node", {
            "text": "@alerta_whatsapp",
            "bounds": "[40,180][400,240]",
            "package": "com.whatsapp",
        })
        visible, username = ranking._host_visible_and_at(root)
        self.assertEqual(visible, "HostTikTok")
        self.assertIsNone(username)


class TestRankingTabAndFindLeague(unittest.TestCase):
    def _sheet_root(self, selected):
        import xml.etree.ElementTree as ET
        root = ET.Element("hierarchy")
        ET.SubElement(root, "node", {
            "text": "League D5",
            "selected": "true" if selected else "false",
            "bounds": "[300,1000][600,1100]",
            "package": "com.zhiliaoapp.musically",
        })
        rv = ET.SubElement(root, "node", {
            "class": "androidx.recyclerview.widget.RecyclerView",
            "scrollable": "true",
            "bounds": "[0,1150][1080,2300]",
            "package": "com.zhiliaoapp.musically",
        })
        row = ET.SubElement(rv, "node", {"bounds": "[0,1200][1080,1350]", "package": "com.zhiliaoapp.musically"})
        ET.SubElement(row, "node", {"text": "1", "bounds": "[20,1220][80,1300]", "package": "com.zhiliaoapp.musically"})
        ET.SubElement(row, "node", {"resource-id": "com.zhiliaoapp.musically:id/user_name", "text": "DailyUser" if not selected else "LeagueUser", "bounds": "[200,1220][600,1300]", "package": "com.zhiliaoapp.musically"})
        return root

    def test_select_league_tab_skips_if_selected_and_waits_if_unselected(self):
        clicks = []
        sleeps = []

        class FakeD:
            def __init__(self):
                self.step = 0

            def click(self, x, y):
                clicks.append((x, y))

        d = FakeD()
        selected_root = self._sheet_root(selected=True)
        with mock.patch.object(ranking, "sleep", lambda s, jitter=True: sleeps.append(s)):
            ok = ranking.select_league_tab(d, root=selected_root)
        self.assertTrue(ok)
        self.assertEqual(clicks, [])

        trees = [self._sheet_root(selected=False), self._sheet_root(selected=True)]
        idx = {"i": 0}

        def fake_tree(_d):
            r = trees[min(idx["i"], len(trees) - 1)]
            idx["i"] += 1
            return r

        with mock.patch.object(ranking, "_tree", fake_tree), \
             mock.patch.object(ranking, "sleep", lambda s, jitter=True: sleeps.append(s)):
            ok = ranking.select_league_tab(d, root=trees[0])
        self.assertTrue(ok)
        self.assertEqual(len(clicks), 1)
        self.assertTrue(any(s > 0 for s in sleeps))

    def test_find_league_dumps_once_per_skipped_live(self):
        import xml.etree.ElementTree as ET
        live_root = ET.Element("hierarchy")
        ET.SubElement(live_root, "node", {
            "resource-id": "com.zhiliaoapp.musically:id/user_name",
            "text": "HostB2",
            "bounds": "[40,90][400,170]",
            "package": "com.zhiliaoapp.musically",
        })
        ET.SubElement(live_root, "node", {
            "resource-id": "com.zhiliaoapp.musically:id/tv_ranking_entrance_text",
            "text": "League B2 No. 5",
            "bounds": "[40,190][360,260]",
            "package": "com.zhiliaoapp.musically",
        })
        next_root = ET.Element("hierarchy")
        ET.SubElement(next_root, "node", {
            "resource-id": "com.zhiliaoapp.musically:id/user_name",
            "text": "HostOther",
            "bounds": "[40,90][400,170]",
            "package": "com.zhiliaoapp.musically",
        })

        state = {"n": 0, "swiped": False, "pre_swipe_dumps": 0}

        def fake_tree(_d):
            state["n"] += 1
            return next_root if state["swiped"] else live_root

        class FakeD:
            def window_size(self):
                return (1080, 2400)

            def app_current(self):
                return {"activity": "com.zhiliaoapp.musically.LivePlayActivity"}

            def swipe(self, *a, **k):
                state["pre_swipe_dumps"] = state["n"]
                state["swiped"] = True

            def press(self, *a):
                pass

        with mock.patch.object(ranking, "_tree", fake_tree), \
             mock.patch.object(ranking, "_record_seen_league", lambda *a, **k: None), \
             mock.patch.object(ranking, "_wait_new_live", lambda *a, **k: None), \
             mock.patch.object(ranking, "sleep", lambda *a, **k: None):
            res = ranking.find_league(FakeD(), "C1", max_lives=1)
        self.assertIsNone(res)
        self.assertEqual(state["pre_swipe_dumps"], 1)
        self.assertEqual(state["n"], 2)

    def test_collapse_live_drawer_taps_up_button(self):
        import xml.etree.ElementTree as ET
        drawer_root = ET.Element("hierarchy")
        ET.SubElement(drawer_root, "node", {
            "resource-id": "com.zhiliaoapp.musically:id/tv_empty_desc",
            "text": "LIVE streams of creators you follow will appear here",
            "bounds": "[73,345][1007,397]",
            "package": "com.zhiliaoapp.musically",
        })
        ET.SubElement(drawer_root, "node", {
            "text": "Discover",
            "bounds": "[320,122][512,185]",
            "package": "com.zhiliaoapp.musically",
        })
        ET.SubElement(drawer_root, "node", {
            "text": "Hangout",
            "bounds": "[573,122][754,185]",
            "package": "com.zhiliaoapp.musically",
        })
        ET.SubElement(drawer_root, "node", {
            "content-desc": "Up",
            "bounds": "[520,604][559,643]",
            "package": "com.zhiliaoapp.musically",
        })

        revealed_root = ET.Element("hierarchy")
        ET.SubElement(revealed_root, "node", {
            "resource-id": "com.zhiliaoapp.musically:id/user_name",
            "text": "HostReal",
            "bounds": "[40,90][400,170]",
            "package": "com.zhiliaoapp.musically",
        })

        clicks = []

        class FakeD:
            def click(self, x, y):
                clicks.append((x, y))

            def swipe(self, *a, **k):
                raise AssertionError("debe tocar Up antes de deslizar")

        with mock.patch.object(ranking, "_tree", return_value=revealed_root), \
             mock.patch.object(ranking, "sleep", lambda *a, **k: None):
            ok = ranking._collapse_live_drawer(FakeD(), root=drawer_root)
        self.assertTrue(ok)
        self.assertEqual(clicks, [(539, 623)])

        # Si ya se ve el anfitrion, no debe tocar nada
        clicks.clear()
        self.assertFalse(ranking._collapse_live_drawer(FakeD(), root=revealed_root))
        self.assertEqual(clicks, [])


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


class TestHybridPhoneSeedsAndIsolation(unittest.TestCase):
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

    def test_priority_users_checked_first_before_random_known(self):
        cfg = {**http_liga.DEFAULTS, "http_max_grupos_por_liga": 1, "http_max_feed": 0,
               "http_max_ranklist": 5, "http_max_lookups": 10,
               "http_delay_ranklist_sec": 0, "http_delay_lookup_sec": 0}
        http_liga.save_known({f"old_c5_{i:02d}": "C5" for i in range(50)})
        lookups = []

        def fake_lookup(self, user):
            self.lookups += 1
            lookups.append(user)
            if user == "live_host_now":
                return "RC5", "AC5"
            return None

        def fake_board(self, room_id, anchor_id):
            self.ranklists += 1
            return "C5", [{"puesto": 1, "nombre_visible": "H", "username": "live_host_now",
                           "puntos": "1", "user_id": "AC5", "room_id": ""}]

        with mock.patch.object(http_liga.Client, "lookup", fake_lookup), \
             mock.patch.object(http_liga.Client, "board", fake_board):
            groups, client = http_liga.extract(
                ["C5"], cfg, session="fake_session_token_xxxx",
                priority_users={"C5": ["live_host_now"]},
            )
        self.assertIn("C5", groups)
        self.assertEqual(lookups[0], "live_host_now")
        self.assertEqual(client.lookups, 1)

    def test_collect_seeds_reads_host_and_saves_seed(self):
        import xml.etree.ElementTree as ET
        root_no_at = ET.Element("hierarchy")
        ET.SubElement(root_no_at, "node", {
            "resource-id": "com.zhiliaoapp.musically:id/user_name",
            "text": "NombreSinArroba",
            "bounds": "[40,90][400,170]",
            "package": "com.zhiliaoapp.musically",
        })
        root_with_at = ET.Element("hierarchy")
        ET.SubElement(root_with_at, "node", {
            "resource-id": "com.zhiliaoapp.musically:id/user_name",
            "text": "HostC5",
            "bounds": "[40,90][400,170]",
            "package": "com.zhiliaoapp.musically",
        })
        ET.SubElement(root_with_at, "node", {
            "text": "@host_visible_c5",
            "bounds": "[40,180][400,240]",
            "package": "com.zhiliaoapp.musically",
        })

        class FakeD:
            def window_size(self):
                return (1080, 2400)

        with mock.patch.object(ranking, "current_league", return_value="C5"), \
             mock.patch.object(ranking, "_close_sheet", return_value=True), \
             mock.patch.object(ranking, "_tree", return_value=root_no_at), \
             mock.patch.object(ranking, "_username_from_live", return_value="host_c5"):
            res = ranking.collect_seeds(FakeD(), {}, ["C5"], per_league=1)
        self.assertEqual(res, {"C5": ["host_c5"]})
        self.assertEqual(http_liga.load_known().get("host_c5"), "C5")
        self.assertEqual(semillas.load_observados().get("host_c5"), "C5")

        with mock.patch.object(ranking, "current_league", return_value="C4"), \
             mock.patch.object(ranking, "_close_sheet", return_value=True), \
             mock.patch.object(ranking, "_tree", return_value=root_with_at), \
             mock.patch.object(ranking, "_username_from_live", side_effect=AssertionError("no debe tocar")):
            res2 = ranking.collect_seeds(FakeD(), {}, ["C4"], per_league=1)
        self.assertEqual(res2, {"C4": ["host_visible_c5"]})
        self.assertEqual(http_liga.load_known().get("host_visible_c5"), "C4")

    def test_has_connected_device_parses_adb_devices(self):
        def fake_run(stdout):
            return mock.Mock(returncode=0, stdout=stdout)

        with mock.patch.object(device.subprocess, "run", return_value=fake_run(
            "List of devices attached\n883699740013\tdevice\n\n"
        )):
            self.assertTrue(device.has_connected_device())
            self.assertTrue(device.has_connected_device("883699740013"))
            self.assertFalse(device.has_connected_device("otro_serial"))

        with mock.patch.object(device.subprocess, "run", return_value=fake_run(
            "List of devices attached\n883699740013\tunauthorized\n"
        )):
            self.assertFalse(device.has_connected_device())

        with mock.patch.object(device.subprocess, "run", side_effect=FileNotFoundError()):
            self.assertFalse(device.has_connected_device())

    def test_http_hybrid_uses_phone_seeds_and_preserves_isolated_modes(self):
        import contextlib
        import main

        c5_rows = [{"puesto": 1, "nombre_visible": "H", "username": "host_c5",
                    "puntos": "10K", "user_id": "1", "room_id": ""}]
        saved = []

        @contextlib.contextmanager
        def lock_free():
            yield True

        @contextlib.contextmanager
        def lock_busy():
            yield False

        class FakeSD:
            def __init__(self, d, max_wait):
                self.d = d

            def ensure_tiktok(self):
                pass

        # (a) Hibrido automatico cuando falta C5 y el celular esta libre
        extract_calls = []

        def fake_extract_miss_then_hit(wanted, cfg, session, priority_users=None, existing_groups=None):
            extract_calls.append((list(wanted), priority_users, dict(existing_groups or {})))
            if priority_users:
                return {"C5": [c5_rows]}, None
            return {}, None

        with mock.patch.object(main, "load_config", return_value={**http_liga.DEFAULTS}), \
             mock.patch.object(http_liga, "load_session", return_value="fake_session_token_xxxx"), \
             mock.patch.object(http_liga, "extract", side_effect=fake_extract_miss_then_hit), \
             mock.patch.object(http_liga, "save_league", side_effect=lambda lg, gl, st: saved.append(lg) or (None, 1)), \
             mock.patch.object(main.device, "has_connected_device", return_value=True), \
             mock.patch.object(main.device, "connect", return_value=object()), \
             mock.patch.object(main, "SafeDevice", FakeSD), \
             mock.patch.object(main.ranking, "collect_seeds", return_value={"C5": ["host_c5"]}), \
             mock.patch.object(main, "_phone_lock", lock_free):
            main._http(["--liga", "C5"])
        self.assertEqual(len(extract_calls), 2)
        self.assertEqual(extract_calls[1], (["C5"], {"C5": ["host_c5"]}, {}))
        self.assertEqual(saved, ["C5"])

        # (b1) Aislado con --sin-cel: no llama ni a has_connected_device ni a connect
        with mock.patch.object(main, "load_config", return_value={**http_liga.DEFAULTS}), \
             mock.patch.object(http_liga, "load_session", return_value="fake_session_token_xxxx"), \
             mock.patch.object(http_liga, "extract", return_value=({}, None)), \
             mock.patch.object(main.device, "has_connected_device", side_effect=AssertionError("no ADB")), \
             mock.patch.object(main.device, "connect", side_effect=AssertionError("no cel")):
            main._http(["--liga", "C5", "--sin-cel"])

        # (b2) Aislado por config http_usar_cel_semillas=False
        with mock.patch.object(main, "load_config", return_value={**http_liga.DEFAULTS, "http_usar_cel_semillas": False}), \
             mock.patch.object(http_liga, "load_session", return_value="fake_session_token_xxxx"), \
             mock.patch.object(http_liga, "extract", return_value=({}, None)), \
             mock.patch.object(main.device, "has_connected_device", side_effect=AssertionError("no ADB")), \
             mock.patch.object(main.device, "connect", side_effect=AssertionError("no cel")):
            main._http(["--liga", "C5"])

        # (c) Aislado cuando el celular esta ocupado en otra extraccion (candado tomado)
        with mock.patch.object(main, "load_config", return_value={**http_liga.DEFAULTS}), \
             mock.patch.object(http_liga, "load_session", return_value="fake_session_token_xxxx"), \
             mock.patch.object(http_liga, "extract", return_value=({}, None)), \
             mock.patch.object(main.device, "has_connected_device", return_value=True), \
             mock.patch.object(main, "_phone_lock", lock_busy), \
             mock.patch.object(main.device, "connect", side_effect=AssertionError("no tocar cel ocupado")):
            main._http(["--liga", "C5"])

        # (d) Si HTTP ya encontro >=99 usuarios, no consulta ADB ni toca el celular
        c5_full = [{"puesto": i, "nombre_visible": f"U{i}", "username": f"c5_user_{i}",
                    "puntos": "1K", "user_id": str(i), "room_id": ""} for i in range(1, 100)]
        with mock.patch.object(main, "load_config", return_value={**http_liga.DEFAULTS}), \
             mock.patch.object(http_liga, "load_session", return_value="fake_session_token_xxxx"), \
             mock.patch.object(http_liga, "extract", return_value=({"C5": [c5_full]}, None)), \
             mock.patch.object(http_liga, "save_league", return_value=(None, 99)), \
             mock.patch.object(main.device, "has_connected_device", side_effect=AssertionError("no hace falta ADB")):
            main._http(["--liga", "C5"])

    def test_extract_reclassifies_moved_users_in_conocidos(self):
        cfg = {**http_liga.DEFAULTS, "http_max_grupos_por_liga": 1, "http_max_feed": 0,
               "http_max_ranklist": 5, "http_delay_ranklist_sec": 0, "http_delay_lookup_sec": 0}
        http_liga.save_known({"host_moved": "C5", "peer_moved": "C5", "stays_c5": "C5"})

        def fake_lookup(self, user):
            self.lookups += 1
            if user == "host_moved":
                return "RC4", "AC4"
            return None

        def fake_board(self, room_id, anchor_id):
            self.ranklists += 1
            return "C4", [
                {"puesto": 1, "nombre_visible": "H", "username": "host_moved", "puntos": "1", "user_id": "AC4", "room_id": ""},
                {"puesto": 2, "nombre_visible": "P", "username": "peer_moved", "puntos": "1", "user_id": "AP", "room_id": ""},
            ]

        with mock.patch.object(http_liga.Client, "lookup", fake_lookup), \
             mock.patch.object(http_liga.Client, "board", fake_board):
            http_liga.extract(["C5"], cfg, session="fake_session_token_xxxx")
        known = http_liga.load_known()
        self.assertEqual(known.get("host_moved"), "C4")
        self.assertEqual(known.get("peer_moved"), "C4")
        self.assertEqual(known.get("stays_c5"), "C5")
        raw = json.loads((self.http / "conocidos.json").read_text(encoding="utf-8"))
        self.assertNotIn("host_moved", raw["ligas"].get("C5", []))
        self.assertNotIn("peer_moved", raw["ligas"].get("C5", []))

    def test_extract_prunes_user_without_league_and_prevents_resurrection(self):
        cfg = {**http_liga.DEFAULTS, "http_max_grupos_por_liga": 1, "http_max_feed": 0,
               "http_max_ranklist": 5, "http_delay_ranklist_sec": 0, "http_delay_lookup_sec": 0}
        # Archivo viejo que contiene al usuario descartado
        old_txt = self.root / "output" / "ranking_C5_2026-12-01_1200.txt"
        old_txt.write_text("ex_liga\n", encoding="utf-8")
        http_liga.save_known({"ex_liga": "C5"})

        def fake_get(url, cookie=None):
            if "api-live/user/room" in url:
                return {"statusCode": 0, "data": {"user": {"status": 2, "roomId": "R1", "id": "A1"}}}
            # status_code=0 valido pero owner_rank sin liga A1-D5
            return {"status_code": 0, "data": {"rank_view": {"owner_rank": {}, "ranks": []}}}

        with mock.patch.object(http_liga, "_get", fake_get):
            http_liga.extract(["C5"], cfg, session="fake_session_token_xxxx")
        self.assertNotIn("ex_liga", http_liga.load_known())
        raw = json.loads((self.http / "conocidos.json").read_text(encoding="utf-8"))
        self.assertIn("ex_liga", raw.get("descartados", []))

        # Si mas tarde vuelve a aparecer en una liga valida, se reactiva y sale de descartados
        http_liga.update_known_users("B2", ["ex_liga"])
        self.assertEqual(http_liga.load_known().get("ex_liga"), "B2")
        raw2 = json.loads((self.http / "conocidos.json").read_text(encoding="utf-8"))
        self.assertNotIn("ex_liga", raw2.get("descartados", []))

    def test_extract_prunes_deleted_user_on_lookup_10202_but_not_on_network_error(self):
        cfg = {**http_liga.DEFAULTS, "http_max_grupos_por_liga": 1, "http_max_feed": 0,
               "http_max_ranklist": 5, "http_delay_ranklist_sec": 0, "http_delay_lookup_sec": 0}
        http_liga.save_known({"borrada": "C5", "red_caida": "C5"})

        def fake_get(url, cookie=None):
            if "borrada" in url:
                return {"statusCode": 10202, "data": {"user": {}}}
            raise OSError("timeout")

        with mock.patch.object(http_liga, "_get", fake_get):
            http_liga.extract(["C5"], cfg, session="fake_session_token_xxxx")
        known = http_liga.load_known()
        self.assertNotIn("borrada", known)
        self.assertEqual(known.get("red_caida"), "C5")

    def test_http_hybrid_completes_99_or_more_when_first_pass_is_partial(self):
        import contextlib
        import main

        group1 = [{"puesto": i, "nombre_visible": f"G1_{i}", "username": f"g1_u{i}",
                   "puntos": "1K", "user_id": f"1{i}", "room_id": ""} for i in range(1, 41)]
        group2 = [{"puesto": i, "nombre_visible": f"G2_{i}", "username": f"g2_u{i}",
                   "puntos": "2K", "user_id": f"2{i}", "room_id": ""} for i in range(1, 100)]
        saved_counts = {}
        seen_existing = []

        @contextlib.contextmanager
        def lock_free():
            yield True

        class FakeSD:
            def __init__(self, d, max_wait):
                self.d = d

            def ensure_tiktok(self):
                pass

        def fake_extract(wanted, cfg, session, priority_users=None, existing_groups=None):
            if priority_users:
                seen_existing.append(http_liga.unique_user_count((existing_groups or {}).get("C5")))
                return {"C5": [group1, group2]}, None
            return {"C5": [group1]}, None

        def fake_save_league(lg, group_list, stamp):
            n = http_liga.unique_user_count(group_list)
            saved_counts[lg] = n
            return None, n

        with mock.patch.object(main, "load_config", return_value={**http_liga.DEFAULTS}), \
             mock.patch.object(http_liga, "load_session", return_value="fake_session_token_xxxx"), \
             mock.patch.object(http_liga, "extract", side_effect=fake_extract), \
             mock.patch.object(http_liga, "save_league", side_effect=fake_save_league), \
             mock.patch.object(main.device, "has_connected_device", return_value=True), \
             mock.patch.object(main.device, "connect", return_value=object()), \
             mock.patch.object(main, "SafeDevice", FakeSD), \
             mock.patch.object(main.ranking, "collect_seeds", return_value={"C5": ["g2_u1"]}), \
             mock.patch.object(main, "_phone_lock", lock_free):
            main._http(["--liga", "C5"])
        self.assertEqual(seen_existing, [40])
        self.assertEqual(saved_counts.get("C5"), 139)


if __name__ == "__main__":
    unittest.main()
