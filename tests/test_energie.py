"""Mesures fictives de Cottens, sans réseau ni fichier de production."""
import csv
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import dashboard
import logger
import logger_solar


class Jour(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 21)


class Mesures(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "energy.csv"
        self.day = Jour.today()
        for p in (patch.multiple(dashboard, DATA_DIR=self.root, date=Jour),
                  patch.multiple(logger, DATA_DIR=self.root, CSV_FILE=self.path,
                                 _today=self.day, date=Jour)):
            p.start()
            self.addCleanup(p.stop)

    def reseau(self, lignes, veille=False):
        jour = self.day - timedelta(days=int(veille))
        path = self.root / f"energy_{jour}.csv" if veille else self.path
        with path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(logger.CSV_HEADER)
            for heure, achat, vente in lignes:
                w.writerow([f"{jour}T{heure}", 1234, 0, 230, 2,
                            achat, 0, achat, vente, 0, vente])

    def solaire(self, lignes):
        with (self.root / "solar.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(logger_solar.HEADER)
            for heure, wh in lignes:
                w.writerow([f"{self.day}T{heure}:00+01:00", wh, wh * 4])

    def test_message_mqtt(self):
        logger.write_header(self.path)
        z = dict(TS=1, Pi=420, Po=0, U1=229, U2=231, I1=1, I3=2,
                 B1=10, B2=2.5, E1=3, E2=1)
        logger.on_message(None, None, SimpleNamespace(payload=json.dumps({"z": z}).encode()))
        with self.path.open() as f:
            row, = csv.DictReader(f)
        self.assertEqual(float(row["voltage_v"]), 230)
        self.assertEqual(float(row["current_a"]), 1.5)
        self.assertEqual(float(row["energy_soutiree_totale_kwh"]), 12.5)
        self.assertEqual(float(row["energy_injectee_totale_kwh"]), 4)

    def test_message_sans_telemetrie(self):
        logger.on_message(None, None, SimpleNamespace(payload=b'{"z": {}}'))
        self.assertFalse(self.path.exists())

    def test_rotation_et_retention(self):
        logger._today = self.day - timedelta(days=1)
        self.path.write_text("archive")
        ancien = self.root / "energy_2024-01-01.csv"
        ancien.touch()
        logger.rotate()
        self.assertFalse(ancien.exists())
        self.assertEqual((self.root / "energy_2026-12-20.csv").read_text(), "archive")
        self.assertEqual(self.path.read_text().strip().split(","), logger.CSV_HEADER)

    def test_quarts_et_passage_de_minuit(self):
        self.reseau([("23:59", 10, 3)], veille=True)
        self.reseau([("00:00", 11, 3), ("00:14:59", 12, 3), ("00:15", 13, 4),
                     ("00:30", 14, 4), ("00:45", 15, 4)])
        labels, series, cards, totals, _, _ = dashboard.dashboard(1, self.day)
        self.assertEqual((len(labels), labels[-1]), (96, "23:45"))
        self.assertEqual(series["soutiree"][:5], [2, 1, 1, 1, None])
        self.assertEqual(totals, [5, 1])
        self.assertEqual(dashboard.swiss(cards[0][1]), "-1'234")

    def test_baisse_index_et_ligne_incomplete(self):
        self.reseau([("08:00", 20, 0), ("08:05", 1, 0), ("08:10", 1.2, 0)])
        with self.path.open("a") as f:
            f.write("2026-12-21T08:11:00,100")
        self.assertEqual(dashboard.dashboard(1, self.day)[3], [0.2, 0])

    def test_bilan_sans_batterie(self):
        self.reseau([("15:59", 10, 5), ("16:10", 10.1, 5.3)])
        self.solaire([("16:00", 800)])
        for days in (1, 7, 30):
            with self.subTest(days=days):
                _, series, _, _, pv, _ = dashboard.dashboard(days, self.day)
                self.assertEqual(pv["home"], 0.6)
                self.assertEqual(pv["used"], 0.5)
                self.assertEqual(pv["self_rate"], 62.5)
                self.assertEqual(pv["autonomy"], 83.3)
                self.assertEqual(pv["flow"]["home"], 2400)
                self.assertEqual(len(series["solar"]), 96 if days == 1 else days)

    def test_zero_et_lacune_solaires(self):
        self.solaire([("16:00", 56), ("16:15", 40), ("16:30", 2),
                      ("16:45", 0), ("18:45", 0)])
        _, series, _, _, pv, _ = dashboard.dashboard(1, self.day)
        self.assertEqual(series["solar"][67:76], [0] + [None] * 7 + [0])
        self.assertEqual(pv["production"], 0.098)
        self.assertIsNone(pv["home"])
        self.assertIsNone(pv["autonomy"])

    def test_injection_superieure_a_la_production(self):
        self.reseau([("15:59", 0, 0), ("16:10", 0, 1)])
        self.solaire([("16:00", 100)])
        pv = dashboard.dashboard(1, self.day)[4]
        self.assertEqual(pv["matched"], 0)
        self.assertIsNone(pv["self_rate"])

    def test_navigation_sans_mesures(self):
        client = dashboard.app.test_client()
        for period in ("day", "week", "month"):
            page = client.get("/?period=" + period)
            self.assertEqual(page.status_code, 200)
            self.assertIn("Cottens", page.get_data(as_text=True))
        page = client.get("/?period=day&end=2026-12-20")
        self.assertIn("Hier", page.get_data(as_text=True))

    @patch("logger.mqtt.Client")
    def test_demarrage_mqtt(self, client):
        logger.main()
        client.return_value.connect.assert_called_once_with(logger.BROKER, 1883, 60)
        client.return_value.loop_forever.assert_called_once()
        self.assertIs(client.return_value.on_message, logger.on_message)
        self.assertTrue(self.path.exists())
