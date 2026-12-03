"""Team-name resolution between what users/frontends send and what the data uses.

football-data.co.uk uses short names ("Man United", "Nott'm Forest",
"Ath Madrid"); fans and other feeds use long ones. Resolution is
deterministic: exact -> normalised -> alias table. No fuzzy auto-matching
(it would happily turn "Man United" into "Man City"); close matches are only
returned as suggestions in the 404 response.
"""

from __future__ import annotations

import difflib
import re
import unicodedata

from goalforecast.config import SOCCER_LEAGUES
from goalforecast.data.nfl import TEAM_NAMES as NFL_TEAM_NAMES

SOCCER_ALIASES: dict[str, list[str]] = {
    # Premier League (football-data name -> other spellings)
    "Man United": ["manchester united", "man utd", "manchester utd"],
    "Man City": ["manchester city"],
    "Tottenham": ["tottenham hotspur", "spurs"],
    "Newcastle": ["newcastle united"],
    "West Ham": ["west ham united"],
    "Wolves": ["wolverhampton wanderers", "wolverhampton"],
    "Brighton": ["brighton hove albion", "brighton and hove albion"],
    "Nott'm Forest": ["nottingham forest", "nottm forest", "notts forest"],
    "Leeds": ["leeds united"],
    "Leicester": ["leicester city"],
    "Sheffield United": ["sheffield utd"],
    "West Brom": ["west bromwich albion", "west bromwich"],
    "Norwich": ["norwich city"],
    "Ipswich": ["ipswich town"],
    "Luton": ["luton town"],
    "Bournemouth": ["afc bournemouth"],
    "Coventry": ["coventry city"],
    "Cardiff": ["cardiff city"],
    "Swansea": ["swansea city"],
    "Stoke": ["stoke city"],
    "Hull": ["hull city"],
    "Huddersfield": ["huddersfield town"],
    # La Liga
    "Ath Madrid": ["atletico madrid", "atletico", "club atletico de madrid"],
    "Ath Bilbao": ["athletic club", "athletic bilbao", "athletic"],
    "Betis": ["real betis"],
    "Sociedad": ["real sociedad"],
    "Celta": ["celta vigo", "rc celta"],
    "Vallecano": ["rayo vallecano", "rayo"],
    "Espanol": ["espanyol", "rcd espanyol"],
    "Alaves": ["deportivo alaves"],
    "Villarreal": ["villareal"],
    "Oviedo": ["real oviedo"],
    "La Coruna": ["deportivo la coruna", "deportivo"],
    "Valladolid": ["real valladolid"],
    "Mallorca": ["rcd mallorca"],
    "Sevilla": ["sevilla fc"],
    "Las Palmas": ["ud las palmas"],
    "Sp Gijon": ["sporting gijon"],
    "Barcelona": ["fc barcelona", "barca"],
    "Real Madrid": ["real madrid cf"],
}

_STOPWORDS = {"fc", "afc", "cf", "sc", "the", "club", "de"}


def normalise(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " ").replace("'", "")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(w for w in s.split() if w not in _STOPWORDS)


class UnknownTeam(LookupError):
    def __init__(self, name: str, suggestions: list[str]) -> None:
        super().__init__(name)
        self.name = name
        self.suggestions = suggestions


def resolve(name: str, known: list[str], aliases: dict[str, list[str]] | None = None) -> str:
    """Map ``name`` onto one of ``known`` or raise :class:`UnknownTeam`."""
    if name in known:
        return name
    lookup = {normalise(k): k for k in known}
    for canonical, alts in (aliases or {}).items():
        if canonical in known:
            for alt in alts:
                lookup.setdefault(normalise(alt), canonical)
    key = normalise(name)
    if key in lookup:
        return lookup[key]
    close = difflib.get_close_matches(key, list(lookup), n=3, cutoff=0.6)
    raise UnknownTeam(name, sorted({lookup[c] for c in close}))


def resolve_soccer(name: str, known: list[str]) -> str:
    return resolve(name, known, SOCCER_ALIASES)


def resolve_nfl(name: str) -> str:
    codes = list(NFL_TEAM_NAMES)
    if name.upper() in NFL_TEAM_NAMES:
        return name.upper()
    aliases = {code: [full, full.split()[-1]] for code, full in NFL_TEAM_NAMES.items()}
    aliases["LV"] += ["oakland raiders"]
    aliases["LAC"] += ["san diego chargers"]
    aliases["LA"] += ["st louis rams"]
    aliases["WAS"] += ["washington redskins", "washington football team", "washington"]
    return resolve(name, codes, aliases)


def resolve_league(name: str) -> str:
    key = name.strip().lower()
    for code, lg in SOCCER_LEAGUES.items():
        if key == code.lower() or key in lg.aliases or key == lg.name.lower():
            return code
    raise KeyError(name)
