"""Consolida las rondas de estado de recarga en ficheros mensuales guardados en
releases de GitHub (una release por mes: recarga-estado-AAAAMM), para no
engordar el repositorio con miles de ficheros pequeños.

Uso (raíz del repo, con GH_TOKEN y GITHUB_REPOSITORY):
  python scripts/recarga_release.py consolidar   # rondas locales -> release del mes
  python scripts/recarga_release.py bajar AAAAMM # release -> recarga/data/mensual/

Sustitución segura: el fichero combinado se sube con nombre temporal, después
se borra el anterior y se renombra el nuevo. Si algo falla, el anterior sigue ahí.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
ESTADO = RAIZ / "recarga" / "data" / "estado"
MENSUAL = RAIZ / "recarga" / "data" / "mensual"
# Meses ya consolidados en el repositorio anterior: se
# incorporan solo cuando la release del mes aún no existe en este repositorio.
SEMILLA = RAIZ / "recarga" / "data" / "semilla"
REPO = os.environ.get("GITHUB_REPOSITORY", "mrpobs/observatorio-recarga-canarias")
PATRON = re.compile(r"^(evses|intentos)_(\d{8})T\d{4}Z\.parquet$")
CLAVES = {"evses": ["ronda_id", "location_id", "evse_id"], "intentos": ["ronda_id", "location_id"]}


def gh(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}: {r.stderr.strip()}")
    return r


def release(tag: str) -> dict | None:
    r = gh("api", f"repos/{REPO}/releases/tags/{tag}", check=False)
    return json.loads(r.stdout) if r.returncode == 0 else None


def asegurar_release(tag: str, periodo: str) -> dict:
    datos = release(tag)
    if datos is None:
        gh("release", "create", tag, "-R", REPO, "--title", f"Recarga · estado {periodo}",
           "--notes", "Observaciones del estado operativo de la red de recarga (mapa público REVE). "
           "Un fichero por tipo, acumulado durante el mes.", "--latest=false")
        datos = release(tag)
    return datos


def sustituir_asset(tag: str, datos: dict, ruta: Path) -> None:
    nombre = ruta.name
    temporal = ruta.with_name(f"nuevo_{nombre}")
    ruta.replace(temporal)
    gh("release", "upload", tag, str(temporal), "-R", REPO, "--clobber")
    for asset in datos["assets"]:
        if asset["name"] == nombre:
            gh("api", "-X", "DELETE", f"repos/{REPO}/releases/assets/{asset['id']}")
    nuevo = next(a for a in release(tag)["assets"] if a["name"] == temporal.name)
    gh("api", "-X", "PATCH", f"repos/{REPO}/releases/assets/{nuevo['id']}", "-f", f"name={nombre}")


def consolidar() -> None:
    grupos: dict[tuple[str, str], list[Path]] = {}
    for f in sorted(ESTADO.rglob("*.parquet")):
        if m := PATRON.match(f.name):
            grupos.setdefault((m[1], m[2][:6]), []).append(f)
    if not grupos:
        print("No hay rondas locales que consolidar.")
        return
    for (tipo, periodo), ficheros in sorted(grupos.items()):
        tag = f"recarga-estado-{periodo}"
        datos = asegurar_release(tag, periodo)
        nombre = f"{tipo}_{periodo}.parquet"
        with tempfile.TemporaryDirectory() as tmp:
            partes = []
            if any(a["name"] == nombre for a in datos["assets"]):
                gh("release", "download", tag, "-R", REPO, "-p", nombre, "-D", tmp)
                partes.append(pd.read_parquet(Path(tmp) / nombre))
            elif (SEMILLA / nombre).exists():
                partes.append(pd.read_parquet(SEMILLA / nombre))
            partes += [pd.read_parquet(f) for f in ficheros]
            antes = len(partes[0]) if len(partes) > len(ficheros) else 0
            total = pd.concat(partes, ignore_index=True).drop_duplicates(CLAVES[tipo], keep="last")
            salida = Path(tmp) / nombre
            total.to_parquet(salida, index=False)
            sustituir_asset(tag, datos, salida)
            datos = release(tag)
        for f in ficheros:
            f.unlink()
        print(f"{tag}/{nombre}: {antes} -> {len(total)} filas ({len(ficheros)} rondas nuevas)")


def bajar(periodo: str) -> None:
    MENSUAL.mkdir(parents=True, exist_ok=True)
    gh("release", "download", f"recarga-estado-{periodo}", "-R", REPO, "-D", str(MENSUAL), "--clobber")
    print(f"Descargado en {MENSUAL}")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "consolidar":
        consolidar()
    elif len(sys.argv) == 3 and sys.argv[1] == "bajar":
        bajar(sys.argv[2])
    else:
        sys.exit(__doc__)
