"""Pokemon lookup, fuzzy matching, auto-EV builder, Speed calc & PokéAPI fallback."""

import difflib
import math
import httpx

from app.db import Database
from app.types_chart import best_multiplier, get_defensive_profile

POKEAPI_BASE = "https://pokeapi.co/api/v2/pokemon/"


ALL_TYPES = [
    "Normal", "Fire", "Water", "Electric", "Grass", "Ice",
    "Fighting", "Poison", "Ground", "Flying", "Psychic", "Bug",
    "Rock", "Ghost", "Dragon", "Dark", "Steel", "Fairy",
]

ARCEUS_PLATE_MAP = {
    "Normal": ("Extreme Killer Sweeper", "252 Atk / 4 SpD / 252 Spe", "Jolly (+Spe, -SpA)", "Silk Scarf / Life Orb"),
    "Fire": ("Calm Mind Fire Sweeper", "252 HP / 4 Def / 252 Spe", "Timid (+Spe, -Atk)", "Flame Plate"),
    "Water": ("Defensive Utility Support", "252 HP / 240 Def / 16 Spe", "Bold (+Def, -Atk)", "Splash Plate"),
    "Electric": ("Calm Mind Sweeper", "252 SpA / 4 SpD / 252 Spe", "Timid (+Spe, -Atk)", "Zap Plate"),
    "Grass": ("Calm Mind Tank", "252 HP / 160 Def / 96 Spe", "Bold (+Def, -Atk)", "Meadow Plate"),
    "Ice": ("Calm Mind Sweeper", "252 SpA / 4 SpD / 252 Spe", "Timid (+Spe, -Atk)", "Icicle Plate"),
    "Fighting": ("Bulky Utility Wall", "252 HP / 200 Def / 56 Spe", "Bold (+Def, -Atk)", "Fist Plate"),
    "Poison": ("Defensive Fairy Check", "252 HP / 240 SpD / 16 Spe", "Calm (+SpD, -Atk)", "Toxic Plate"),
    "Ground": ("Dragon Dance / Bulky Sweeper", "252 Atk / 4 Def / 252 Spe", "Jolly (+Spe, -SpA)", "Earth Plate"),
    "Flying": ("Calm Mind Sweeper", "252 HP / 4 SpA / 252 Spe", "Timid (+Spe, -Atk)", "Sky Plate"),
    "Psychic": ("Calm Mind Breaker", "252 HP / 4 Def / 252 Spe", "Timid (+Spe, -Atk)", "Mind Plate"),
    "Bug": ("Calm Mind Sweeper", "252 SpA / 4 SpD / 252 Spe", "Timid (+Spe, -Atk)", "Insect Plate"),
    "Rock": ("Physical Utility Check", "252 HP / 200 Def / 56 Spe", "Bold (+Def, -Atk)", "Stone Plate"),
    "Ghost": ("Calm Mind Spinblocker", "252 HP / 4 Def / 252 Spe", "Timid (+Spe, -Atk)", "Spooky Plate"),
    "Dragon": ("Defensive Utility Support", "252 HP / 200 Def / 56 Spe", "Bold (+Def, -Atk)", "Draco Plate"),
    "Dark": ("Calm Mind Sweeper", "252 HP / 4 SpD / 252 Spe", "Timid (+Spe, -Atk)", "Dread Plate"),
    "Steel": ("Calm Mind Tank", "252 HP / 240 SpD / 16 Spe", "Timid (+Spe, -Atk)", "Iron Plate"),
    "Fairy": ("Calm Mind Support", "252 HP / 200 Def / 56 Spe", "Bold (+Def, -Atk)", "Pixie Plate"),
}

FORM_REGISTRY: dict[str, list[tuple[str, str]]] = {
    "arceus": [(t, f"arceus-{t.lower()}") for t in ALL_TYPES],
    "charizard": [("Base", "charizard"), ("Mega X", "charizard-mega-x"), ("Mega Y", "charizard-mega-y")],
    "mewtwo": [("Base", "mewtwo"), ("Mega X", "mewtwo-mega-x"), ("Mega Y", "mewtwo-mega-y")],
    "rayquaza": [("Base", "rayquaza"), ("Mega", "rayquaza-mega")],
    "garchomp": [("Base", "garchomp"), ("Mega", "garchomp-mega")],
    "lucario": [("Base", "lucario"), ("Mega", "lucario-mega")],
    "blaziken": [("Base", "blaziken"), ("Mega", "blaziken-mega")],
    "gengar": [("Base", "gengar"), ("Mega", "gengar-mega")],
    "kyogre": [("Base", "kyogre"), ("Primal", "kyogre-primal")],
    "groudon": [("Base", "groudon"), ("Primal", "groudon-primal")],
    "giratina": [("Altered", "giratina-altered"), ("Origin", "giratina-origin")],
    "necrozma": [("Base", "necrozma"), ("Dusk Mane", "necrozma-dusk"), ("Dawn Wings", "necrozma-dawn"), ("Ultra", "necrozma-ultra")],
    "calyrex": [("Base", "calyrex"), ("Ice Rider", "calyrex-ice"), ("Shadow Rider", "calyrex-shadow")],
    "zacian": [("Hero", "zacian"), ("Crowned", "zacian-crowned")],
    "zamazenta": [("Hero", "zamazenta"), ("Crowned", "zamazenta-crowned")],
    "landorus": [("Incarnate", "landorus-incarnate"), ("Therian", "landorus-therian")],
    "ninetales": [("Kanto", "ninetales"), ("Alolan", "ninetales-alola")],
    "moltres": [("Kanto", "moltres"), ("Galarian", "moltres-galar")],
    "zapdos": [("Kanto", "zapdos"), ("Galarian", "zapdos-galar")],
    "articuno": [("Kanto", "articuno"), ("Galarian", "articuno-galar")],
    "zoroark": [("Unova", "zoroark"), ("Hisuian", "zoroark-hisui")],
    "slowking": [("Johto", "slowking"), ("Galarian", "slowking-galar")],
}


def get_available_forms(mon_name: str) -> list[tuple[str, str]]:
    base = mon_name.strip().lower().split("-")[0].split()[0]
    return FORM_REGISTRY.get(base, [])


def resolve_arceus_form(query: str) -> dict | None:
    q = query.strip().lower().replace("-", " ")
    if not q.startswith("arceus"):
        return None
    parts = q.split()
    t_name = "Normal"
    if len(parts) >= 2:
        cand = parts[1].capitalize()
        if cand in ARCEUS_PLATE_MAP:
            t_name = cand
        else:
            return None
    role, ev_spread, nature, plate = ARCEUS_PLATE_MAP[t_name]
    return {
        "dex": 493,
        "name": f"Arceus-{t_name}" if t_name != "Normal" else "Arceus",
        "types": [t_name],
        "stats": {"hp": 120, "atk": 120, "def": 120, "spa": 120, "spd": 120, "spe": 120},
        "ev_spread": ev_spread,
        "nature": nature,
        "role": role,
        "moveset": [],
        "aliases": [f"arceus {t_name.lower()}", f"arceus-{t_name.lower()}"],
        "plate": plate,
        "source": "form_registry",
    }


def normalize_form_slug(query: str) -> str:
    tokens = query.strip().lower().replace("_", " ").replace("-", " ").split()
    if not tokens:
        return ""
    if tokens[0] == "mega" and len(tokens) >= 2:
        # "mega charizard x" -> "charizard-mega-x"
        mon = tokens[1]
        suffix = f"-{tokens[2]}" if len(tokens) >= 3 and tokens[2] in ("x", "y") else ""
        return f"{mon}-mega{suffix}"
    if tokens[0] in ("alolan", "alola") and len(tokens) >= 2:
        return f"{tokens[1]}-alola"
    if tokens[0] in ("galarian", "galar") and len(tokens) >= 2:
        return f"{tokens[1]}-galar"
    if tokens[0] in ("hisuian", "hisui") and len(tokens) >= 2:
        return f"{tokens[1]}-hisui"
    if tokens[0] in ("paldean", "paldea") and len(tokens) >= 2:
        return f"{tokens[1]}-paldea-combat-breed" if tokens[1] == "tauros" else f"{tokens[1]}-paldea"
    if tokens[0] == "primal" and len(tokens) >= 2:
        return f"{tokens[1]}-primal"
    if tokens[0] == "ultra" and len(tokens) >= 2:
        return f"{tokens[1]}-ultra"
    if len(tokens) >= 2 and tokens[1] == "t" and tokens[0] in ("landorus", "thundurus", "tornadus", "enamorus"):
        return f"{tokens[0]}-therian"
    return "-".join(tokens)


def explain_ev_build(mon: dict) -> str:
    if mon.get("plate"):
        return f"Arceus-{mon['types'][0]} plate build: {mon['plate']}."
    s = mon["stats"]
    hp, atk, df, spa, spd, spe = s["hp"], s["atk"], s["def"], s["spa"], s["spd"], s["spe"]
    phys_bulk = hp + df
    spec_bulk = hp + spd
    best_off = max(atk, spa)
    if spe <= 55 and best_off >= 100:
        return f"Low Spe ({spe}) + high offense ({best_off}): skips Speed EVs for HP bulk & power."
    if phys_bulk >= 190 and best_off < 100 and df >= spd:
        return f"High physical bulk (HP {hp} / Def {df}): built to tank physical hits."
    if spec_bulk >= 190 and best_off < 100 and spd > df:
        return f"High special bulk (HP {hp} / SpD {spd}): built to soak special attacks."
    if abs(atk - spa) <= 15 and best_off >= 100 and spe >= 95:
        return f"Balanced Atk/SpA ({atk}/{spa}) + fast Spe ({spe}): works as a mixed threat."
    if spe >= 90 and best_off >= 85:
        stat_name = "Atk" if atk >= spa else "SpA"
        return f"Fast Spe ({spe}) + strong {stat_name} ({best_off}): maximizes outspeeding & KO power."
    if best_off >= 95:
        stat_name = "Atk" if atk >= spa else "SpA"
        return f"Mid/low Spe ({spe}) + high {stat_name} ({best_off}): invests in HP bulk to trade hits."
    return f"Balanced stats: invests in HP and primary defense for reliable longevity."


def derive_ev_build(stats: dict[str, int]) -> tuple[str, str, str]:
    hp, atk, df, spa, spd, spe = stats["hp"], stats["atk"], stats["def"], stats["spa"], stats["spd"], stats["spe"]
    phys_bulk = hp + df
    spec_bulk = hp + spd
    best_off = max(atk, spa)
    off_gap = abs(atk - spa)

    # 1. Defensive Walls (high bulk, modest offense)
    if max(phys_bulk, spec_bulk) >= 190 and best_off < 100:
        if df >= spd:
            return "252 HP / 252 Def / 4 SpD", "Bold (+Def, -Atk)" if spa >= atk else "Impish (+Def, -SpA)", "Physical Wall"
        return "252 HP / 4 Def / 252 SpD", "Calm (+SpD, -Atk)" if spa >= atk else "Careful (+SpD, -SpA)", "Special Wall"

    # 2. Trick Room Breakers (very slow + heavy offense)
    if spe <= 55 and best_off >= 100:
        if atk >= spa:
            return "252 HP / 252 Atk / 4 SpD", "Brave (+Atk, -Spe)", "Trick Room Breaker"
        return "252 HP / 252 SpA / 4 SpD", "Quiet (+SpA, -Spe)", "Trick Room Breaker"

    # 3. Mixed Fast Attackers
    if off_gap <= 15 and best_off >= 100 and spe >= 95:
        return "4 Atk / 252 SpA / 252 Spe", "Naive (+Spe, -SpD)", "Mixed Attacker"

    # 4. Fast Sweepers
    if spe >= 90 and atk >= spa and atk >= 85:
        return "252 Atk / 4 SpD / 252 Spe", "Jolly (+Spe, -SpA)", "Fast Physical Sweeper"
    if spe >= 90 and spa > atk and spa >= 85:
        return "252 SpA / 4 SpD / 252 Spe", "Timid (+Spe, -Atk)", "Fast Special Sweeper"

    # 5. Bulky Attackers / Pivots (mid speed + strong offense)
    if atk >= spa and atk >= 95:
        return "252 HP / 252 Atk / 4 SpD", "Adamant (+Atk, -SpA)", "Bulky Physical Breaker"
    if spa > atk and spa >= 95:
        return "252 HP / 252 SpA / 4 SpD", "Modest (+SpA, -Atk)", "Bulky Special Breaker"

    # 6. Default Defensive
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


NATURE_MODS: dict[str, tuple[str | None, str | None]] = {
    "lonely": ("atk", "def"), "adamant": ("atk", "spa"), "naughty": ("atk", "spd"), "brave": ("atk", "spe"),
    "bold": ("def", "atk"), "impish": ("def", "spa"), "lax": ("def", "spd"), "relaxed": ("def", "spe"),
    "modest": ("spa", "atk"), "mild": ("spa", "def"), "rash": ("spa", "spd"), "quiet": ("spa", "spe"),
    "calm": ("spd", "atk"), "gentle": ("spd", "def"), "careful": ("spd", "spa"), "sassy": ("spd", "spe"),
    "timid": ("spe", "atk"), "hasty": ("spe", "def"), "jolly": ("spe", "spa"), "naive": ("spe", "spd"),
}


def parse_ev_spread(ev_spread: str) -> dict[str, int]:
    evs = {"hp": 0, "atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0}
    for part in ev_spread.split("/"):
        tokens = part.strip().split()
        if len(tokens) == 2 and tokens[0].isdigit():
            val = int(tokens[0])
            stat = tokens[1].lower()
            if stat in evs:
                evs[stat] = min(252, val)
    return evs


def calc_final_stats(stats: dict[str, int], ev_spread: str, nature: str, level: int = 100) -> dict[str, int]:
    evs = parse_ev_spread(ev_spread)
    nat_name = nature.strip().split()[0].lower() if nature else ""
    inc, dec = NATURE_MODS.get(nat_name, (None, None))
    out: dict[str, int] = {}
    for k in ("hp", "atk", "def", "spa", "spd", "spe"):
        mult = 1.1 if k == inc else (0.9 if k == dec else 1.0)
        out[k] = calc_stat(stats[k], level, iv=31, ev=evs[k], nature_mult=mult, is_hp=(k == "hp"))
    return out


def ev_priority_line(ev_spread: str) -> str:
    evs = parse_ev_spread(ev_spread)
    labels = {"hp": "HP", "atk": "Atk", "def": "Def", "spa": "SpA", "spd": "SpD", "spe": "Spe"}
    ordered = sorted([(v, labels[k]) for k, v in evs.items() if v > 0], reverse=True)
    return " -> ".join(f"{v} {lbl}" for v, lbl in ordered) if ordered else "None"


def speed_tiers(base_spe: int, level: int = 100) -> dict[str, int]:
    neutral_0 = calc_stat(base_spe, level, iv=31, ev=0, nature_mult=1.0)
    neutral_252 = calc_stat(base_spe, level, iv=31, ev=252, nature_mult=1.0)
    pos_252 = calc_stat(base_spe, level, iv=31, ev=252, nature_mult=1.1)
    return {
        "neutral_0": neutral_0,
        "neutral_252": neutral_252,
        "pos_252": pos_252,
    }


def make_stat_bar(value: int, max_ref: int = 150, width: int = 10) -> str:
    filled = max(1, min(width, round((value / max_ref) * width)))
    return "█" * filled + "░" * (width - filled)


def stat_stars(value: int) -> str:
    if value >= 120:
        return "★★★★★"
    if value >= 95:
        return "★★★★☆"
    if value >= 75:
        return "★★★☆☆"
    if value >= 55:
        return "★★☆☆☆"
    return "★☆☆☆☆"


def iv_recommendation(mon: dict) -> str:
    role = mon.get("role", "").lower()
    s = mon["stats"]
    if "trick room" in role:
        return "31 HP / 31 Atk/SpA / 31 Def / 31 SpD / 0 Spe"
    if s["atk"] >= s["spa"] + 25:
        return "31 HP / 31 Atk / 31 Def / 31 SpD / 31 Spe (SpA optional)"
    if s["spa"] >= s["atk"] + 25:
        return "31 HP / 31 Def / 31 SpA / 31 SpD / 31 Spe (Atk optional)"
    return "31 All (Mixed/Balanced)"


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
        # 1. Exact/fuzzy check for 18 Arceus plate forms
        arceus = resolve_arceus_form(query)
        if arceus:
            return arceus

        # 2. If query asks for a specific alternate form (mega/alola/galar/hisui/primal/origin/etc.),
        #    resolve via normalized PokéAPI slug before fuzzy-matching base names.
        q_low = query.strip().lower()
        form_hints = ("mega", "alola", "galar", "hisui", "paldea", "primal", "ultra", "origin", "crowned", "therian", "ice", "shadow", "dusk", "dawn", "-")
        is_explicit_form = any(h in q_low for h in form_hints)

        if not is_explicit_form:
            local = self.find_local(query)
            if local:
                return local

        slug = normalize_form_slug(query)
        # Check cache for exact slug first
        cached_exact = self.find_local(slug)
        if cached_exact and cached_exact["name"].lower().replace(" ", "-") == slug:
            return cached_exact

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{POKEAPI_BASE}{slug}")
                if resp.status_code != 200:
                    # Fallback to local fuzzy match if form slug wasn't found
                    return self.find_local(query)
                raw = resp.json()
        except Exception:
            return self.find_local(query)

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
