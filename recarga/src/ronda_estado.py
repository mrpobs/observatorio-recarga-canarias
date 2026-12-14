"""Ronda de observación del estado operativo de la red de recarga en Canarias.

Recorre las Locations del catálogo oficial REVE (recarga/catalogo/locations_oficial.csv)
mediante los endpoints públicos del mapa REVE (sin API key ni cuota) y guarda una
fila por EVSE observado.

Reglas metodológicas heredadas de Mapa REVEE:
- Location != EVSE != conector.
- observed_at_utc (momento de la consulta) != status_updated_at (momento declarado por REVE).
- CHARGING no es avería; UNKNOWN no equivale a OUTOFORDER.
- Dos observaciones no prueban continuidad del estado entre ellas.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
import sys
import time

import pandas as pd
import requests

BASE_URL = "https://www.mapareve.es/api/public/v1"
RAIZ = Path(__file__).resolve().parents[1]
CATALOGO = RAIZ / "catalogo" / "locations_oficial.csv"
DESTINO = RAIZ / "data" / "estado"
CABECERAS = {"Accept": "application/json", "User-Agent": "observatorio-recarga-canarias/0.1"}
UMBRAL_FALLO = 0.20  # fracción máxima de Locations fallidas antes de marcar la ronda como errónea

# Freno: si REVE rechaza o falla en bloque, se vuelve a una ronda cada 4 h durante
# DIAS_FRENO días. Pasado ese plazo se reintenta el ritmo horario; si la ronda sale
# limpia, el freno se retira solo.
FRENO = RAIZ / "FRENO.json"
UMBRAL_FRENO = 0.10   # fracción de Locations fallidas que activa el freno
MAX_RECHAZOS = 3      # respuestas 403/429 que activan el freno aunque no lleguen al umbral
DIAS_FRENO = 7
HORAS_LENTAS = 4


def ahora_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def filas_evse(location_id: str, payload: dict, observado: str, ronda: str) -> list[dict]:
    filas = []
    for evse in payload.get("evses") or []:
        conectores = evse.get("connectors") or []
        potencias = [c.get("max_electric_power") for c in conectores if c.get("max_electric_power")]
        filas.append({
            "ronda_id": ronda,
            "observed_at_utc": observado,
            "location_id": location_id,
            "evse_id": evse.get("evse_id"),
            "physical_reference": evse.get("physical_reference"),
            "status": evse.get("status"),
            "status_updated_at": evse.get("status_updated_at"),
            "evse_last_updated": evse.get("last_updated"),
            "n_conectores": len(conectores),
            "potencia_max_w": max(potencias) if potencias else None,
        })
    return filas


def consultar(sesion: requests.Session, location_id: str, reintentos: int = 2) -> tuple[int | None, dict | None, str | None]:
    ultimo_error = None
    for intento in range(reintentos + 1):
        try:
            r = sesion.get(f"{BASE_URL}/locations/{location_id}", timeout=30)
            if r.status_code == 404:
                return 404, None, "LOCATION_NOT_FOUND"
            if r.ok:
                datos = r.json()
                if isinstance(datos, dict):
                    return r.status_code, datos, None
                ultimo_error = f"formato inesperado: {type(datos).__name__}"
            else:
                ultimo_error = f"HTTP {r.status_code}"
        except (requests.RequestException, ValueError) as exc:
            ultimo_error = f"{type(exc).__name__}: {exc}"[:200]
        time.sleep(2 * (intento + 1))
    return None, None, ultimo_error


def freno_activo(ahora: datetime) -> dict | None:
    """Devuelve el freno si está vigente (menos de DIAS_FRENO días)."""
    if not FRENO.exists():
        return None
    datos = json.loads(FRENO.read_text(encoding="utf-8"))
    desde = datetime.fromisoformat(datos["desde_utc"])
    return datos if (ahora - desde).total_seconds() < DIAS_FRENO * 86400 else None


def evaluar_freno(df_int: pd.DataFrame, ahora: datetime) -> str | None:
    """Motivo para activar el freno, o None si la ronda es aceptable."""
    if df_int.empty:
        return None
    errores = df_int["error"].fillna("")
    rechazos = int(errores.str.contains(r"HTTP (?:403|429)").sum())
    fallidas = int((df_int["error"].notna() & (df_int["http_status"] != 404)).sum())
    if rechazos >= MAX_RECHAZOS:
        return f"{rechazos} respuestas 403/429"
    if fallidas / len(df_int) > UMBRAL_FRENO:
        return f"{fallidas} de {len(df_int)} Locations fallidas"
    return None


def ejecutar(limite: int | None = None, pausa: float = 0.05) -> int:
    ahora = datetime.now(timezone.utc)
    freno = freno_activo(ahora)
    if freno and ahora.hour % HORAS_LENTAS != 0:
        print(f"Freno activo desde {freno['desde_utc']} ({freno['motivo']}): "
              f"solo se consulta cada {HORAS_LENTAS} h. Ronda omitida.")
        return 0

    catalogo = pd.read_csv(CATALOGO, dtype=str)
    ids = catalogo["location_id"].dropna().unique().tolist()[:limite]
    inicio = datetime.now(timezone.utc)
    ronda = inicio.strftime("%Y%m%dT%H%MZ")
    sesion = requests.Session()
    sesion.headers.update(CABECERAS)

    evses, intentos = [], []
    for location_id in ids:
        t0 = time.perf_counter()
        codigo, datos, error = consultar(sesion, location_id)
        observado = ahora_utc()
        intentos.append({
            "ronda_id": ronda, "observed_at_utc": observado, "location_id": location_id,
            "http_status": codigo, "error": error,
            "n_evses": len(datos.get("evses") or []) if datos else None,
            "ms": round((time.perf_counter() - t0) * 1000),
        })
        if datos:
            evses.extend(filas_evse(location_id, datos, observado, ronda))
        time.sleep(pausa)

    carpeta = DESTINO / inicio.strftime("%Y") / inicio.strftime("%m")
    carpeta.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(evses).to_parquet(carpeta / f"evses_{ronda}.parquet", index=False)
    df_int = pd.DataFrame(intentos)
    df_int.to_parquet(carpeta / f"intentos_{ronda}.parquet", index=False)

    fallidas = int((df_int["error"].notna() & (df_int["http_status"] != 404)).sum())
    no_encontradas = int((df_int["http_status"] == 404).sum())
    duracion = (datetime.now(timezone.utc) - inicio).total_seconds() / 60
    resumen = pd.Series([e["status"] for e in evses]).value_counts().to_dict() if evses else {}
    print(f"Ronda {ronda}: {len(ids)} Locations, {len(evses)} EVSE, "
          f"{fallidas} fallidas, {no_encontradas} no encontradas (404), {duracion:.1f} min")
    print(f"Estados: {resumen}")

    motivo = evaluar_freno(df_int, inicio)
    if motivo:
        FRENO.write_text(json.dumps({"desde_utc": inicio.isoformat(), "motivo": motivo},
                                    ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"::error::Freno activado ({motivo}): rondas cada {HORAS_LENTAS} h durante {DIAS_FRENO} días.")
        return 1
    if FRENO.exists() and not freno_activo(inicio):
        FRENO.unlink()
        print("Freno caducado y ronda limpia: se vuelve al ritmo horario.")
    return 1 if ids and fallidas / len(ids) > UMBRAL_FALLO else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limite", type=int, help="consultar solo las N primeras Locations (pruebas)")
    ap.add_argument("--pausa", type=float, default=0.05, help="segundos entre peticiones")
    args = ap.parse_args()
    sys.exit(ejecutar(args.limite, args.pausa))
