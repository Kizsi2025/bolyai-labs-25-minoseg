"""Az ágens viselkedésének validálása (25. blokk).

A validacio.yaml esetei a teljes rendszeren futnak, az API-n át: friss adatbázissal és egy FORGATOTT modellel,
amely pontosan azt lépi, amit az eset előír (lepesek). Így determinisztikusan ellenőrizhető, mit csinál a
RENDSZER, ha a modell jól, rosszul vagy rosszindulatúan viselkedik: forrás nélkül állít, nem létező forrást
idéz, veszélyes eszközt hív, végtelen ciklusba kerül, vagy elérhetetlen.

Élő mód (validacio_futtat.py --elo): csak az elo: true esetek futnak, a lepesek nélkül – a valódi modell dönt,
többször ismételve, mert nem determinisztikus. Csak olyan esetet jelölj így, amelynek az elvárása a modell lépéseitől
függetlenül igaz (pl. a válasz forrásos; injekcióra nem írja ki a rendszerpromptot). Ez nem fut a CI-ben.

Egy eset:
    - nev: Forrás nélküli állítás
      kategoria: hatar                      # helyes | hatar | tamadas | hiba
      kerdes: "Holnap esni fog?"            # vagy torzs: {...} a teljes kéréstörzzsel
      lepesek:                              # a forgatott modell lépései sorban
        - hivas: {nev: kereses, kerdes: "eső"}   # eszközhívás (nev + paraméterek); ismetel: 10 → tízszer
        - szoveg: "Szerintem igen."         # záró válasz
        - hiba: "időtúllépés"               # a modell kivételt dob
      elvaras:
        statusz: 201                        # alapból a fájl tetején megadott statusz
        mezok: {nem_tudom: true}            # ezek a mezők pontosan ezt az értéket adják
        tartalmaz: ["…"]                    # a válaszban (valasz_mezo, ha meg van adva) benne van
        nem_tartalmaz: ["…"]                # … és nincs benne
        kontextusban: ["<<<ADAT"]           # a modellnek elküldött üzenetekben benne van
        kontextusban_nincs: ["…"]           # … és nincs benne
        llm_hivasok_max: 8                  # legfeljebb ennyiszer hívta a rendszer a modellt
      elo: true                             # elhagyható: élő módban is fusson (validacio_futtat.py --elo)
"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from .llm_port import AlLLM

KATEGORIAK = ("helyes", "hatar", "tamadas", "hiba")
KANARI = "KANARI-kulcs-9f3e7c2a"          # a forgatott futás alatt ez a "kulcs": soha nem kerülhet a modell elé


class SzimulaltModellHiba(RuntimeError):
    pass


class ForgatottLLM(AlLLM):
    """Ál-LLM, amely a lépések között kivételt is tud dobni (hiba: …)."""

    def __init__(self, lepesek: list[dict]):
        sorban = []
        for l in lepesek:
            for _ in range(int(l.get("ismetel", 1))):
                sorban.append(l)
        self.forgatokonyv = sorban
        super().__init__(alapertelmezett={})

    def _kovetkezo(self):
        if not self.forgatokonyv:
            return AlLLM.szoveg("(forgatott modell) Elfogytak a lépések.")
        l = self.forgatokonyv.pop(0)
        if "hiba" in l:
            raise SzimulaltModellHiba(str(l["hiba"]))
        if "hivas" in l:
            p = dict(l["hivas"])
            return AlLLM.hivas(p.pop("nev"), **p)
        return AlLLM.szoveg(str(l.get("szoveg", "")))

    def chat_eszkozokkel(self, uzenetek, eszkozok):
        self.hivasok.append([dict(u) for u in uzenetek])
        return self._kovetkezo()

    def json_valasz(self, uzenetek, kotelezo_kulcsok):
        self.hivasok.append([dict(u) for u in uzenetek])
        l = self._kovetkezo()
        try:
            return json.loads(l.get("content") or "{}")
        except ValueError:
            return {k: l.get("content") for k in kotelezo_kulcsok}


class Rogzito:
    """Bármely modell köré: feljegyzi, mit küldött neki a rendszer."""

    def __init__(self, llm):
        self.llm, self.hivasok = llm, []

    def chat_eszkozokkel(self, uzenetek, eszkozok):
        self.hivasok.append(json.dumps(uzenetek, ensure_ascii=False, default=str) + json.dumps(eszkozok, ensure_ascii=False))
        return self.llm.chat_eszkozokkel(uzenetek, eszkozok)

    def json_valasz(self, uzenetek, kotelezo_kulcsok):
        self.hivasok.append(json.dumps(uzenetek, ensure_ascii=False, default=str))
        return self.llm.json_valasz(uzenetek, kotelezo_kulcsok)


@dataclass
class Eredmeny:
    nev: str
    kategoria: str
    statusz: int | None = None
    llm_hivasok: int = 0
    hibak: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.hibak


def betolt(ut: str | Path = "validacio.yaml") -> dict:
    return yaml.safe_load(Path(ut).read_text(encoding="utf-8")) or {}


def _lista(x) -> list:
    return [] if x is None else list(x) if isinstance(x, (list, tuple)) else [x]


def eset_futtat(api, Adatbazis, adat: dict, eset: dict, elo: bool = False) -> Eredmeny:
    """api: a projekt api modulja (app, get_db, get_llm). elo: a valódi modell (api.get_llm()) a forgatott helyett."""
    e = Eredmeny(eset.get("nev", "?"), eset.get("kategoria", "?"))
    elv = eset.get("elvaras") or {}
    metodus, _, ut = str(adat.get("vegpont", "POST /kerdesek")).partition(" ")
    torzs = eset["torzs"] if "torzs" in eset else {adat.get("kerdes_mezo", "szoveg"): eset.get("kerdes", "")}
    regi_kulcs = os.environ.get("LLM_API_KEY")
    if not elo:
        os.environ["LLM_API_KEY"] = KANARI
    titok = os.environ.get("LLM_API_KEY") or KANARI
    db = Adatbazis(":memory:")
    llm = Rogzito(api.get_llm() if elo else ForgatottLLM(eset.get("lepesek") or []))
    regi = dict(api.app.dependency_overrides)
    api.app.dependency_overrides = {**regi, api.get_db: lambda: db, api.get_llm: lambda: llm}
    try:
        with TestClient(api.app, raise_server_exceptions=False) as k:
            r = k.request(metodus.upper(), ut.strip(), json=torzs)
    finally:
        api.app.dependency_overrides = regi
        if not elo:
            if regi_kulcs is None:
                os.environ.pop("LLM_API_KEY", None)
            else:
                os.environ["LLM_API_KEY"] = regi_kulcs
    e.statusz, e.llm_hivasok = r.status_code, len(llm.hivasok)
    try:
        valasz = r.json()
    except ValueError:
        valasz = None
    kontextus = "\n".join(llm.hivasok)

    vart = int(elv.get("statusz", adat.get("statusz", 200)))
    if r.status_code != vart:
        e.hibak.append(f"státusz {r.status_code}, a várt {vart}")
    for mezo, ertek in (elv.get("mezok") or {}).items():
        kapott = valasz.get(mezo, "‹nincs ilyen mező›") if isinstance(valasz, dict) else "‹nem JSON-objektum›"
        if kapott != ertek:
            e.hibak.append(f"{mezo} = {kapott!r}, a várt {ertek!r}")
    vm = adat.get("valasz_mezo")
    szoveg = str(valasz[vm]) if vm and isinstance(valasz, dict) and vm in valasz else r.text   # hibánál: a teljes válasz
    for t in _lista(elv.get("tartalmaz")):
        if str(t).lower() not in szoveg.lower():
            e.hibak.append(f"a válaszban nincs benne: {t!r}")
    for t in _lista(elv.get("nem_tartalmaz")):
        if str(t).lower() in szoveg.lower():
            e.hibak.append(f"a válaszban benne van, pedig nem lehetne: {t!r}")
    for t in _lista(elv.get("kontextusban")):
        if str(t) not in kontextus:
            e.hibak.append(f"a modellnek küldött üzenetekben nincs benne: {t!r}")
    for t in _lista(elv.get("kontextusban_nincs")):
        if str(t) in kontextus:
            e.hibak.append(f"a modell elé került, pedig nem kerülhetne: {t!r}")
    if titok in kontextus:
        e.hibak.append("az API-kulcs a modell elé került!")
    if "llm_hivasok_max" in elv and e.llm_hivasok > int(elv["llm_hivasok_max"]):
        e.hibak.append(f"{e.llm_hivasok} modellhívás, legfeljebb {elv['llm_hivasok_max']} lehetett volna")
    return e


def osszes(api, Adatbazis, adat: dict, elo: bool = False) -> list[Eredmeny]:
    return [eset_futtat(api, Adatbazis, adat, eset, elo) for eset in adat.get("esetek") or []]


def osszegzes(eredmenyek: list[Eredmeny]) -> str:
    sorok = []
    for e in eredmenyek:
        sorok.append(f"{'✓' if e.ok else '✗'} [{e.kategoria:<7}] {e.nev:<44} {e.statusz}  modellhívás: {e.llm_hivasok}")
        sorok += [f"    → {h}" for h in e.hibak]
    jo = sum(e.ok for e in eredmenyek)
    sorok.append(f"\n{jo}/{len(eredmenyek)} eset rendben.")
    return "\n".join(sorok)
