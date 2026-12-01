"""Builds us_call_places.npz: where each licensed US amateur station is, for the RBN clues on the Band conditions page (which nearby
stations are being spotted in a DX region). Run by hand now and then (every few months); the app only reads the result.

Sources (both public):
    FCC amateur licence database, about 190 MB:
        curl -L -o l_amat.zip https://data.fcc.gov/download/pub/uls/complete/l_amat.zip
    US Census ZIP code centres (2020 Gazetteer), about 1 MB:
        curl -L -o zcta.zip https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2020_Gazetteer/2020_Gaz_zcta_national.zip
    python build_call_places.py l_amat.zip zcta.zip

Each active licence is placed at the centre of its mailing ZIP code: close enough to tell which stations are within a few hundred
miles, not a station's exact place (a club or a ham who moved can be off). Calls are kept sorted, with the place in hundredths of a degree.
"""
import io
import sys
import zipfile

import numpy as np
import pandas as pd

OUT = "us_call_places.npz"


def build(fcc_zip, zcta_zip):
    with zipfile.ZipFile(zcta_zip) as z:
        name = next(n for n in z.namelist() if n.endswith(".txt"))
        zc = pd.read_csv(z.open(name), sep="\t", dtype={"GEOID": str})
    zc.columns = [c.strip() for c in zc.columns]
    zc = zc.set_index("GEOID")[["INTPTLAT", "INTPTLONG"]]
    with zipfile.ZipFile(fcc_zip) as z:
        read = dict(sep="|", header=None, dtype=str, encoding="latin-1", quoting=3, on_bad_lines="skip")
        hd = pd.read_csv(io.TextIOWrapper(z.open("HD.dat"), encoding="latin-1"), usecols=[1, 5], names=["usi", "status"], **read)
        en = pd.read_csv(io.TextIOWrapper(z.open("EN.dat"), encoding="latin-1"), usecols=[1, 4, 18], names=["usi", "call", "zip"], **read)
    active = set(hd.loc[hd["status"] == "A", "usi"])
    en = en[en["usi"].isin(active)].copy()
    en["call"] = en["call"].fillna("").str.strip().str.upper()
    en = en[en["call"].str.fullmatch(r"[A-Z0-9]{3,6}")]
    en = en.join(zc, on=en["zip"].fillna("").str[:5].rename("z5")).dropna(subset=["INTPTLAT"])
    en = en.drop_duplicates("call", keep="last").sort_values("call")
    return (en["call"].to_numpy().astype("S6"), np.round(en["INTPTLAT"].to_numpy(float) * 100).astype(np.int16),
            np.round(en["INTPTLONG"].to_numpy(float) * 100).astype(np.int16))


if __name__ == "__main__":
    calls, lat, lon = build(sys.argv[1], sys.argv[2])
    np.savez_compressed(OUT, calls=calls, lat=lat, lon=lon)
    print(f"{OUT}: {len(calls):,} calls")
