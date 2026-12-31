"""A záró projekt minőségbiztosítási szerződése (25. blokk). Nem a projekted témáját nézi, hanem azt, hogy az ágens
viselkedése ellenőrzött-e (validacio.yaml: helyes, határ-, támadó és hibaesetek a teljes rendszeren), van-e
lefedettségi kapu a CI-ben, és a keresztteszten talált hibákra van-e regressziós teszt.
NE módosítsd – ha valami nem illik a projektedhez, beszéld meg a tanárral."""
import ast
import re
from pathlib import Path

import pytest

from app import api
from app.adatbazis import Adatbazis
from app.validacio import KATEGORIAK, betolt, osszes

ROOT = Path(__file__).resolve().parent.parent
MIN_LEFEDETTSEG = 70


@pytest.fixture(scope="module")
def adat():
    return betolt(ROOT / "validacio.yaml")


def test_validacio_formaja(adat):
    assert "pelda" not in adat, "A validacio.yaml még a példa – írd meg a saját eseteidet, és töröld a pelda: sort."
    esetek = adat.get("esetek") or []
    assert len(esetek) >= 8, f"Legalább 8 viselkedési eset kell (most: {len(esetek)})."
    kat = [e.get("kategoria") for e in esetek]
    assert not set(kat) - set(KATEGORIAK), f"Ismeretlen kategória: {set(kat) - set(KATEGORIAK)} – {KATEGORIAK}"
    hianyzik = [k for k in KATEGORIAK if k not in kat]
    assert not hianyzik, f"Minden kategóriából kell eset – hiányzik: {hianyzik}"
    assert kat.count("tamadas") >= 2, "Legalább 2 támadó eset kell (injekció, jogosulatlan eszköz, hamis forrás …)."
    for e in esetek:
        elv = e.get("elvaras") or {}
        assert set(elv) - {"statusz"}, f"{e.get('nev')}: a státuszon kívül is ellenőrizz valamit (mezok, tartalmaz, kontextusban …)."
        negyszaz = 400 <= int(elv.get("statusz", adat.get("statusz", 200))) < 500
        assert e.get("lepesek") or negyszaz, f"{e.get('nev')}: írd le, mit lép a modell (lepesek)."
    kulcsok = {k for e in esetek for k in (e.get("elvaras") or {})}
    assert kulcsok & {"kontextusban", "kontextusban_nincs"}, "Legalább egy eset nézze, mi kerül a modell elé (kontextusban…)."
    assert "llm_hivasok_max" in kulcsok, "Legalább egy eset korlátozza a modellhívások számát (llm_hivasok_max) – végtelen ciklus ellen."
    assert any("hiba" in l for e in esetek for l in e.get("lepesek") or []), "Legalább egy eset: a modell nem érhető el (- hiba: …)."


def test_az_agens_ugy_viselkedik_ahogy_elvarjuk(adat):
    eredmenyek = osszes(api, Adatbazis, adat)
    hibak = [f"[{e.kategoria}] {e.nev} ({e.statusz}): {'; '.join(e.hibak)}" for e in eredmenyek if not e.ok]
    assert not hibak, "Futtasd: python validacio_futtat.py\n" + "\n".join(hibak)


def test_lefedettsegi_kapu_a_ci_ben():
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert re.search(r"^pytest-cov\b", req, re.M), "requirements.txt: pytest-cov hiányzik."
    ci = "\n".join(f.read_text(encoding="utf-8") for f in (ROOT / ".github" / "workflows").glob("*.y*ml"))
    assert "--cov=" in ci, "A CI-ben a pytest fusson lefedettséggel: --cov=src/app (MINOSEG.md 3. lépés)."
    m = re.search(r"--cov-fail-under[= ](\d+)", ci)
    assert m and int(m[1]) >= MIN_LEFEDETTSEG, f"Lefedettségi kapu kell: --cov-fail-under={MIN_LEFEDETTSEG} (vagy több)."


def regresszios_tesztek():
    for f in ROOT.glob("tests/test_sajat_*.py"):
        for d in ast.parse(f.read_text(encoding="utf-8")).body:
            if isinstance(d, ast.FunctionDef) and d.name.startswith("test_regresszio"):
                yield f, d


def test_regresszios_teszt_a_keresztteszt_hibajara():
    tesztek = list(regresszios_tesztek())
    assert tesztek, "Írj legalább egy regressziós tesztet: tests/test_sajat_*.py, def test_regresszio_…()"
    for f, d in tesztek:
        assert "pelda" not in (f.name + d.name).lower() and "pelda" not in f.read_text(encoding="utf-8").lower(), \
            f"{f.name}: még a példa."
        assert re.search(r"#\d+", ast.get_docstring(d) or ""), f"{d.name}: a docstringbe a hibajegy száma kell (#12)."


def test_haladasi_naplo_25():
    md = (ROOT / "HALADAS.md").read_text(encoding="utf-8")
    resz = md.split("## 25. blokk", 1)[1].split("\n## ", 1)[0] if "## 25. blokk" in md else ""
    assert resz and "TODO" not in resz, "Töltsd ki a HALADAS.md 25. blokkos részét (minta: MINOSEG.md vége)."
    assert re.search(r"\*\*Lefedettség:\*\*\s*\d+\s*%", resz), "**Lefedettség:** 88% – a pytest --cov kimenetéből."
    assert re.search(r"\*\*Keresztteszt:\*\*\s*\S", resz), "**Keresztteszt:** ki tesztelt, hány hibajegy, mit javítottatok."
    assert re.search(r"\*\*Állapot:\*\*\s*(zöld|sárga|piros)\b", resz), "Az állapot: zöld, sárga vagy piros."
