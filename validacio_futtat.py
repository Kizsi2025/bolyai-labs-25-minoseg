"""Az ágens viselkedésének validálása (25. blokk).

    python validacio_futtat.py                       # forgatott modellel – ugyanez fut a CI-ben, kulcs nélkül
    python validacio_futtat.py --elo --ismetles 5    # a valódi modellel (.env), esetenként ötször – NEM a CI-ben

Élő módban csak az elo: true esetek futnak, a lepesek nélkül: a modell maga dönt. Mivel nem determinisztikus,
esetenként átmenési arányt kapsz.
Élő módban minden futás valódi API-hívás: figyelj a keretre.
"""
import argparse
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from app import api  # noqa: E402
from app.adatbazis import Adatbazis  # noqa: E402
from app.validacio import betolt, eset_futtat, osszegzes, osszes  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--elo", action="store_true", help="a valódi modellel (a .env beállításaival)")
    p.add_argument("--ismetles", type=int, default=3, help="élő módban ennyiszer fut minden eset (alapból 3)")
    p.add_argument("--fajl", default=str(ROOT / "validacio.yaml"))
    a = p.parse_args()
    adat = betolt(a.fajl)
    if not a.elo:
        print(f"Validáció: {Path(a.fajl).name} · forgatott modell\n")
        e = osszes(api, Adatbazis, adat)
        print(osszegzes(e))
        sys.exit(0 if all(x.ok for x in e) else 1)
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    for f in (api.get_llm,):
        if hasattr(f, "cache_clear"):
            f.cache_clear()
    print(f"Validáció: {Path(a.fajl).name} · ÉLŐ modell · {a.ismetles} ismétlés\n")
    arany = defaultdict(list)
    for eset in adat.get("esetek") or []:
        if eset.get("elo") is not True or any("hiba" in l for l in eset.get("lepesek") or []):
            continue                         # élőben csak az elo: true esetek: ahol az elvárás a modell lépéseitől függetlenül igaz
        for _ in range(a.ismetles):
            r = eset_futtat(api, Adatbazis, adat, eset, elo=True)
            arany[(r.kategoria, r.nev)].append(r)
    for (kat, nev), lista in arany.items():
        jo = sum(r.ok for r in lista)
        print(f"{'✓' if jo == len(lista) else '~' if jo else '✗'} [{kat:<7}] {nev:<44} {jo}/{len(lista)}")
        for h in sorted({h for r in lista for h in r.hibak}):
            print(f"    → {h}")


if __name__ == "__main__":
    main()
