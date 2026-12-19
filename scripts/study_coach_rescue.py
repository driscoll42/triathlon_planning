"""Paired offline EXP-016. Accept only the exact locally captured EXP-012 records."""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import pickle

from triplan.control.coach_rescue import score_season, summarize
from triplan.library.candidates import build_default_candidate_library
from triplan.perf.season_validation import build_profile

FROZEN = {
    "current-70.3": "3404ae504792c33e587427181e33bd98345eb62c9d7e8c25780185b3ffd0aaf4",
    "current-ironman": "8419c9429612aac9177c0d5b9788ed4e06937db09ca47964c628105551aa8d9f",
    "current-olympic": "3e6db72df278f81973f999ea4b61efa970ccd6c3c078ed3d17e33f6a66f92025",
    "current-sprint": "dcde48c1803a1c9bdc67e56758402dd31792cfff86363ff196ade1364c1138df",
    "reference-70.3": "b3676eb0c9c69e5680d4b0406c56f0bf91762287d695e58f0d064a03c0136df0",
    "reference-ironman": "0580ff41c45c5bb4b5b86ffd72a0302f3dfce68dbed5376f3681b5687c57ea77",
    "reference-olympic": "cd33be53e3fe9ebb0a4f38b14c8e4981bfabf204684977ca1fdedf810f3ff616",
    "reference-sprint": "a32f14c0eed89ba69d4e8521f45c154d58b461282e0ea7219f6b6fac3cdaac67",
}
ARMS = ("full_or_drop", "penalty", "forward")


def score(name):
    data = (Path("data/coach/exp012") / (name + ".pickle")).read_bytes()
    if sha256(data).hexdigest() != FROZEN[name]:
        raise ValueError("Unrecognized EXP-012 snapshot")
    records = pickle.loads(data)
    profile = build_profile(*name.split("-"))
    return score_season(records, profile, build_default_candidate_library(), 3.5, 5, arms=ARMS)


if __name__ == "__main__":
    with ProcessPoolExecutor(max_workers=8) as pool:
        seasons = list(pool.map(score, FROZEN))
    print(json.dumps(summarize(seasons, 3.5, 5, arms=ARMS), indent=2))
