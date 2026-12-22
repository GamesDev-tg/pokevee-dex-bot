"""Pokemon lookup, fuzzy matching, auto-EV builder, Speed calc & PokéAPI fallback."""

import difflib
import math
import httpx

from app.db import Database
from app.types_chart import best_multiplier, get_defensive_profile

POKEAPI_BASE = "https://pokeapi.co/api/v2/pokemon/"


def derive_ev_build(stats: dict[str, int]) -> tuple[str, str, str]:
    hp, atk, df, spa, spd, spe = stats["hp"], stats["atk"], stats["def"], stats["spa"], stats["spd"], stats["spe"]
    if spe >= 90 and atk >= spa and atk >= 85:
        return "252 Atk / 4 SpD / 252 Spe", "Jolly (+Spe, -SpA)", "Fast Physical Sweeper"
    if spe >= 90 and spa > atk and spa >= 85:
        return "252 SpA / 4 SpD / 252 Spe", "Timid (+Spe, -Atk)", "Fast Special Sweeper"
    if atk >= spa and atk >= 100:
        return "252 HP / 252 Atk / 4 SpD", "Adamant (+Atk, -SpA)", "Bulky Physical Breaker"
    if spa > atk and spa >= 100:
        return "252 HP / 252 SpA / 4 SpD", "Modest (+SpA, -Atk)", "Bulky Special Breaker"
    if df >= spd:
        return "252 HP / 252 Def / 4 SpD", "Bold (+Def, -Atk)" if spa >= atk else "Impish (+Def, -SpA)", "Physical Wall"
    return "252 HP / 4 Def / 252 SpD", "Calm (+SpD, -Atk)" if spa >= atk else "Careful (+SpD, -SpA)", "Special Wall"


def derive_ev_variants(mon: dict) -> list[dict[str, str]]:
    """Return 3-4 distinct EV spread & Nature presets tailored to a Pokémon's base stats."""
    s = mon["stats"]
    atk, df, spa, spd, spe = s["atk"], s["def"], s["spa"], s["spd"], s["spe"]
    variants: list[dict[str, str]] = [
        {
            "label": "Default",
            "role": mon["role"],
            "ev_spread": mon["ev_spread"],
            "nature": mon["nature"],
        }
    ]

    candidates: list[dict[str, str]] = []
    if atk >= spa:
        candidates.extend([
            {"label": "Max Atk", "role": "Wallbreaker", "ev_spread": "252 HP / 252 Atk / 4 SpD", "nature": "Adamant (+Atk, -SpA)"},
            {"label": "Fast Atk", "role": "Fast Physical", "ev_spread": "252 Atk / 4 SpD / 252 Spe", "nature": "Jolly (+Spe, -SpA)"},
        ])
        if spa >= 75:
            candidates.append(
                {"label": "Mixed", "role": "Mixed Attacker", "ev_spread": "128 Atk / 128 SpA / 252 Spe", "nature": "Naive (+Spe, -SpD)"}
            )
    else:
        candidates.extend([
            {"label": "Max SpA", "role": "Special Breaker", "ev_spread": "252 HP / 252 SpA / 4 SpD", "nature": "Modest (+SpA, -Atk)"},
            {"label": "Fast SpA", "role": "Fast Special", "ev_spread": "252 SpA / 4 SpD / 252 Spe", "nature": "Timid (+Spe, -Atk)"},
        ])
        if atk >= 75:
            candidates.append(
                {"label": "Mixed", "role": "Mixed Attacker", "ev_spread": "128 Atk / 128 SpA / 252 Spe", "nature": "Hasty (+Spe, -Def)"}
            )

    if df >= spd:
        candidates.append(
            {"label": "Phys Tank", "role": "Physical Wall", "ev_spread": "252 HP / 252 Def / 4 SpD", "nature": "Impish (+Def, -SpA)" if atk >= spa else "Bold (+Def, -Atk)"}
        )
    else:
        candidates.append(
            {"label": "SpD Tank", "role": "Special Wall", "ev_spread": "252 HP / 4 Def / 252 SpD", "nature": "Careful (+SpD, -SpA)" if atk >= spa else "Calm (+SpD, -Atk)"}
        )

    if spe <= 60:
        candidates.append(
            {"label": "Trick Room", "role": "Trick Room", "ev_spread": "252 HP / 252 Atk / 4 Def" if atk >= spa else "252 HP / 252 SpA / 4 Def", "nature": "Brave (+Atk, -Spe)" if atk >= spa else "Quiet (+SpA, -Spe)"}
        )

    seen = {(variants[0]["ev_spread"], variants[0]["nature"])}
    for c in candidates:
        key = (c["ev_spread"], c["nature"])
        if key not in seen:
            seen.add(key)
            variants.append(c)
        if len(variants) >= 4:
            break
    return variants


def calc_stat(base: int, level: int, iv: int = 31, ev: int = 0, nature_mult: float = 1.0, is_hp: bool = False) -> int:
    if is_hp:
        if base == 1:
            return 1
        return math.floor(((2 * base + iv + (ev // 4)) * level) / 100) + level + 10
    raw = math.floor(((2 * base + iv + (ev // 4)) * level) / 100) + 5
    return math.floor(raw * nature_mult)


def speed_tiers(base_spe: int, level: int = 100) -> dict[str, int]:
    neutral_0 = calc_stat(base_spe, level, iv=31, ev=0, nature_mult=1.0)
    neutral_252 = calc_stat(base_spe, level, iv=31, ev=252, nature_mult=1.0)
    pos_252 = calc_stat(base_spe, level, iv=31, ev=252, nature_mult=1.1)
    scarf_pos = math.floor(pos_252 * 1.5)
    return {
        "neutral_0": neutral_0,
        "neutral_252": neutral_252,
        "pos_252": pos_252,
        "scarf_pos": scarf_pos,
    }


def make_stat_bar(value: int, max_ref: int = 150, width: int = 10) -> str:
    filled = max(1, min(width, round((value / max_ref) * width)))
    return "█" * filled + "░" * (width - filled)


def suggest_item(role: str) -> str:
    r = role.lower()
    if "fast physical" in r:
        return "Choice Scarf / Life Orb / Focus Sash"
    if "fast special" in r:
        return "Choice Specs / Choice Scarf / Life Orb"
    if "physical wall" in r:
        return "Leftovers / Rocky Helmet / Heavy-Duty Boots"
    if "special wall" in r:
        return "Leftovers / Assault Vest / Heavy-Duty Boots"
    if "trick room" in r:
        return "Choice Band / Life Orb / Iron Ball"
    if "mixed" in r:
        return "Life Orb / Expert Belt"
    if "breaker" in r or "attacker" in r:
        return "Choice Band / Life Orb / Heavy-Duty Boots"
    return "Leftovers / Life Orb"


NATURES_CHEATSHEET = (
    "<b>Pokemon Natures Cheatsheet</b>\n\n"
    "<b>+Atk:</b> Lonely (-Def), Adamant (-SpA), Naughty (-SpD), Brave (-Spe)\n"
    "<b>+Def:</b> Bold (-Atk), Impish (-SpA), Lax (-SpD), Relaxed (-Spe)\n"
    "<b>+SpA:</b> Modest (-Atk), Mild (-Def), Rash (-SpD), Quiet (-Spe)\n"
    "<b>+SpD:</b> Calm (-Atk), Gentle (-Def), Careful (-SpA), Sassy (-Spe)\n"
    "<b>+Spe:</b> Timid (-Atk), Hasty (-Def), Jolly (-SpA), Naive (-SpD)\n"
    "<b>Neutral:</b> Hardy, Docile, Serious, Bashful, Quirky"
)


class PokedexService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def find_local(self, query: str) -> dict | None:
        q = query.strip().lower()
        if not q:
            return None

        all_mons = self.db.get_all_pokemon()
        # Exact name or alias match
        name_map: dict[str, dict] = {}
        for mon in all_mons:
            name_map[mon["name"].lower()] = mon
            for al in mon.get("aliases", []):
                name_map[al.lower()] = mon

        if q in name_map:
            return name_map[q]

        # Fuzzy typo match
        matches = difflib.get_close_matches(q, list(name_map.keys()), n=1, cutoff=0.72)
        if matches:
            return name_map[matches[0]]
        return None

    async def get_pokemon(self, query: str) -> dict | None:
        local = self.find_local(query)
        if local:
            return local

        slug = query.strip().lower().replace(" ", "-")
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{POKEAPI_BASE}{slug}")
                if resp.status_code != 200:
                    return None
                raw = resp.json()
        except Exception:
            return None

        stat_map = {s["stat"]["name"]: s["base_stat"] for s in raw.get("stats", [])}
        stats = {
            "hp": stat_map.get("hp", 50),
            "atk": stat_map.get("attack", 50),
            "def": stat_map.get("defense", 50),
            "spa": stat_map.get("special-attack", 50),
            "spd": stat_map.get("special-defense", 50),
            "spe": stat_map.get("speed", 50),
        }
        ev_spread, nature, role = derive_ev_build(stats)
        mon = {
            "dex": raw.get("id"),
            "name": raw.get("name", query).replace("-", " ").title(),
            "types": [t["type"]["name"].capitalize() for t in raw.get("types", [])],
            "stats": stats,
            "ev_spread": ev_spread,
            "nature": nature,
            "role": role,
            "moveset": [],
            "aliases": [],
        }
        self.db.upsert_pokemon(mon, source="pokeapi")
        return mon

    def search_prefix(self, query: str, limit: int = 8) -> list[dict]:
        q = query.strip().lower()
        all_mons = self.db.get_all_pokemon()
        if not q:
            return all_mons[:limit]

        exact = [m for m in all_mons if q in m["name"].lower() or any(q in a.lower() for a in m.get("aliases", []))]
        if exact:
            return exact[:limit]

        names = {m["name"].lower(): m for m in all_mons}
        fuzzy = difflib.get_close_matches(q, list(names.keys()), n=limit, cutoff=0.55)
        return [names[f] for f in fuzzy]

    def get_counters(self, target: dict, limit: int = 4) -> list[dict]:
        target_types = target["types"]
        target_spe = target["stats"]["spe"]
        candidates = []
        for mon in self.db.get_all_pokemon():
            if mon["name"].lower() == target["name"].lower():
                continue
            off_mult = best_multiplier(mon["types"], target_types)
            if off_mult < 2.0:
                continue
            def_threat = best_multiplier(target_types, mon["types"])
            outspeeds = mon["stats"]["spe"] > target_spe
            score = off_mult * 10 - def_threat * 3 + (2.5 if outspeeds else 0) + (mon["stats"]["spe"] / 100.0)
            candidates.append(
                {
                    "name": mon["name"],
                    "types": mon["types"],
                    "off_mult": off_mult,
                    "outspeeds": outspeeds,
                    "spe": mon["stats"]["spe"],
                    "score": score,
                }
            )
        candidates.sort(key=lambda x: x["score"], reverse=True)
        return candidates[:limit]
