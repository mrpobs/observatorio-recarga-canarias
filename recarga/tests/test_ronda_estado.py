from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import ronda_estado as re_


class TestFilasEvse(unittest.TestCase):
    def test_una_fila_por_evse_y_potencia_maxima(self):
        payload = {"evses": [
            {"evse_id": "ES*A*1", "status": "CHARGING", "status_updated_at": "t1",
             "connectors": [{"max_electric_power": 22000}, {"max_electric_power": 50000}]},
            {"evse_id": "ES*A*2", "status": "OUTOFORDER", "connectors": []},
        ]}
        filas = re_.filas_evse("loc1", payload, "obs", "r1")
        self.assertEqual(len(filas), 2)
        self.assertEqual(filas[0]["potencia_max_w"], 50000)
        self.assertIsNone(filas[1]["potencia_max_w"])
        self.assertEqual({f["location_id"] for f in filas}, {"loc1"})

    def test_sin_evses(self):
        self.assertEqual(re_.filas_evse("loc", {"evses": None}, "o", "r"), [])


class TestConsultar(unittest.TestCase):
    def test_404_no_reintenta(self):
        sesion = MagicMock()
        sesion.get.return_value = MagicMock(status_code=404, ok=False)
        self.assertEqual(re_.consultar(sesion, "x"), (404, None, "LOCATION_NOT_FOUND"))
        self.assertEqual(sesion.get.call_count, 1)

    def test_ok(self):
        sesion = MagicMock()
        sesion.get.return_value = MagicMock(status_code=200, ok=True, json=lambda: {"evses": []})
        self.assertEqual(re_.consultar(sesion, "x"), (200, {"evses": []}, None))


if __name__ == "__main__":
    unittest.main()
