"""Czy alt pasuje do obrazu (F9, sprint 3, osoby 3 i 4) – ewaluacja obu modeli.

Zestaw `tests/data/alt/alt_obrazy.jsonl`: 13 obrazów wyciętych ze zrzutów migawek, każdy z altem pasującym
i niepasującym (`blad`: "inny" – zupełnie inna treść, "prawie" – ten sam temat, np. wnętrze zamiast fasady).
Każdy alt jest oceniany trzema sposobami: model wizyjny pytany wprost, czy alt pasuje; model tekstowy z opisem
obrazu; model tekstowy bez opisu (ile wnosi model wizyjny). „Skan” to połączenie używane w kroku `alt`:
najpierw pytanie wprost, a gdy alt pasuje – model tekstowy z opisem.

    # wspólny serwer (docs/ai-zdalny-model.md), oba modele
    python scripts/test_alt_obraz.py --url http://100.x.y.z:11434/v1

    # tylko model wizyjny
    python scripts/test_alt_obraz.py --tylko-wizja

Wynik: wyniki/wizja/alt_obraz.csv i podsumowanie z czasem i tokenami. Ocena modelem wymaga: pip install -e ".[ai]"
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from dataclasses import replace
from pathlib import Path

from PIL import Image

from audytor.ai import ocen_alt
from audytor.ai.klient import KlientOpenAI, UstawieniaAI
from audytor.wizja import KlientOpenAIWizja, Opisywacz, UstawieniaWizji

ZESTAW = Path("tests/data/alt/alt_obrazy.jsonl")
MIGAWKI = Path("tests/data/snapshots")
WYJSCIE = Path("wyniki/wizja/alt_obraz.csv")


def obraz(przyklad: dict) -> Image.Image:
    return Image.open(MIGAWKI / przyklad["migawka"] / "screenshot.jpg").crop(przyklad["wycinek"])


def podsumuj(wiersze: list[dict], kolumna: str) -> str:
    zle = [w for w in wiersze if not w["pasuje"]]
    dobre = [w for w in wiersze if w["pasuje"]]
    zakwestionowane = [w for w in zle if w[kolumna] != "ok"]
    nazwane = [w for w in zle if w[kolumna] == "niezgodny_z_obrazem"]
    falszywe = [w for w in dobre if w[kolumna] != "ok"]
    return (f"niepasujące zakwestionowane {len(zakwestionowane)}/{len(zle)} (z właściwym powodem {len(nazwane)}), "
            f"fałszywe alarmy {len(falszywe)}/{len(dobre)}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--url", help="adres obu modeli (domyślnie AUDYTOR_AI_URL / AUDYTOR_WIZJA_URL)")
    p.add_argument("--model-wizyjny")
    p.add_argument("--model-tekstowy")
    p.add_argument("--potwierdzenia", type=int, default=2, help="jak w skanie (alt_potwierdzenia)")
    p.add_argument("--tylko-wizja", action="store_true")
    a = p.parse_args()

    uw, ut = UstawieniaWizji.ze_srodowiska(), UstawieniaAI.ze_srodowiska()
    if a.url:
        uw, ut = replace(uw, url=a.url), replace(ut, url=a.url)
    uw = replace(uw, model=a.model_wizyjny or uw.model, timeout_s=max(uw.timeout_s, 180))   # wczytanie modelu
    ut = replace(ut, model=a.model_tekstowy or ut.model)

    zestaw = [json.loads(w) for w in ZESTAW.read_text(encoding="utf-8").splitlines()]
    opisywacz = Opisywacz(KlientOpenAIWizja(uw), limit=len(zestaw))
    opisy: dict[str, str | None] = {}
    wiersze = []
    for x in zestaw:
        k = f"{x['migawka']} {x['wycinek']}"
        zgodnosc = opisywacz.pasuje(obraz(x), x["alt"])
        if k not in opisy:
            o = opisywacz.opisz(obraz(x))
            opisy[k] = o.do_promptu() if o else None
        if opisywacz.powod or zgodnosc is None:
            print(opisywacz.powod or "Model wizyjny nie odpowiedział", file=sys.stderr)
            return 1
        wiersze.append({"migawka": x["migawka"], "alt": x["alt"], "pasuje": x["pasuje"], "blad": x.get("blad", ""),
                        "opis_obrazu": opisy[k], "wprost": "ok" if zgodnosc.pasuje else "niezgodny_z_obrazem",
                        "powod": zgodnosc.powod})
    print(f"Model wizyjny ({uw.model}): {opisywacz.pomiar.to_dict()}")
    print("Pytanie wprost:   ", podsumuj(wiersze, "wprost"))
    if a.tylko_wizja:
        return 0

    klient = KlientOpenAI(ut)
    start = time.monotonic()
    for x, w in zip(zestaw, wiersze, strict=True):
        opis = w["opis_obrazu"]
        z, bez = (ocen_alt(x["alt"], x["kontekst"], klient=klient, obraz_opis=o, potwierdzenia=a.potwierdzenia)
                  for o in (opis, None))
        if z.blad_modelu or bez.blad_modelu:
            print(f"Błąd modelu: {z.uzasadnienie}", file=sys.stderr)
            return 1
        w.update(z_opisem=z.kategoria, pewnosc=z.pewnosc, uzasadnienie=z.uzasadnienie, bez_opisu=bez.kategoria,
                 skan=z.kategoria if w["wprost"] == "ok" else w["wprost"])
        print(f"{'pasuje' if x['pasuje'] else 'NIE   '} {x['alt'][:50]:<50} wprost: {w['wprost']}, "
              f"z opisem: {z.kategoria} ({z.pewnosc}), bez: {bez.kategoria}")
    WYJSCIE.parent.mkdir(parents=True, exist_ok=True)
    with open(WYJSCIE, "w", newline="", encoding="utf-8-sig") as f:
        pisz = csv.DictWriter(f, fieldnames=list(wiersze[0]))
        pisz.writeheader()
        pisz.writerows(wiersze)
    print(f"\nModel tekstowy: {ut.model}, {time.monotonic() - start:.0f} s na {2 * len(wiersze)} ocen")
    print("Z opisem obrazu:  ", podsumuj(wiersze, "z_opisem"))
    print("Bez opisu obrazu: ", podsumuj(wiersze, "bez_opisu"))
    print("Skan (połączenie):", podsumuj(wiersze, "skan"))
    print(f"Wyniki: {WYJSCIE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
