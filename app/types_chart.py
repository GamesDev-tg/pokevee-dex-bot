"""Complete 18-type Pokémon effectiveness chart (Gen 6+)."""

ALL_TYPES = [
    "Normal", "Fire", "Water", "Electric", "Grass", "Ice",
    "Fighting", "Poison", "Ground", "Flying", "Psychic", "Bug",
    "Rock", "Ghost", "Dragon", "Dark", "Steel", "Fairy",
]

# ATTACK_CHART[attacking_type][defending_type] = multiplier (default 1.0)
ATTACK_CHART: dict[str, dict[str, float]] = {
    "Normal": {"Rock": 0.5, "Ghost": 0.0, "Steel": 0.5},
    "Fire": {"Fire": 0.5, "Water": 0.5, "Grass": 2.0, "Ice": 2.0, "Bug": 2.0, "Rock": 0.5, "Dragon": 0.5, "Steel": 2.0},
    "Water": {"Fire": 2.0, "Water": 0.5, "Grass": 0.5, "Ground": 2.0, "Rock": 2.0, "Dragon": 0.5},
    "Electric": {"Water": 2.0, "Electric": 0.5, "Grass": 0.5, "Ground": 0.0, "Flying": 2.0, "Dragon": 0.5},
    "Grass": {"Fire": 0.5, "Water": 2.0, "Grass": 0.5, "Poison": 0.5, "Ground": 2.0, "Flying": 0.5, "Bug": 0.5, "Rock": 2.0, "Dragon": 0.5, "Steel": 0.5},
    "Ice": {"Fire": 0.5, "Water": 0.5, "Grass": 2.0, "Ice": 0.5, "Ground": 2.0, "Flying": 2.0, "Dragon": 2.0, "Steel": 0.5},
    "Fighting": {"Normal": 2.0, "Ice": 2.0, "Poison": 0.5, "Flying": 0.5, "Psychic": 0.5, "Bug": 0.5, "Rock": 2.0, "Ghost": 0.0, "Dark": 2.0, "Steel": 2.0, "Fairy": 0.5},
    "Poison": {"Grass": 2.0, "Poison": 0.5, "Ground": 0.5, "Rock": 0.5, "Ghost": 0.5, "Steel": 0.0, "Fairy": 2.0},
    "Ground": {"Fire": 2.0, "Electric": 2.0, "Grass": 0.5, "Poison": 2.0, "Flying": 0.0, "Bug": 0.5, "Rock": 2.0, "Steel": 2.0},
    "Flying": {"Electric": 0.5, "Grass": 2.0, "Fighting": 2.0, "Bug": 2.0, "Rock": 0.5, "Steel": 0.5},
    "Psychic": {"Fighting": 2.0, "Poison": 2.0, "Psychic": 0.5, "Dark": 0.0, "Steel": 0.5},
    "Bug": {"Fire": 0.5, "Grass": 2.0, "Fighting": 0.5, "Poison": 0.5, "Flying": 0.5, "Psychic": 2.0, "Ghost": 0.5, "Dark": 2.0, "Steel": 0.5, "Fairy": 0.5},
    "Rock": {"Fire": 2.0, "Ice": 2.0, "Fighting": 0.5, "Ground": 0.5, "Flying": 2.0, "Bug": 2.0, "Steel": 0.5},
    "Ghost": {"Normal": 0.0, "Psychic": 2.0, "Ghost": 2.0, "Dark": 0.5},
    "Dragon": {"Dragon": 2.0, "Steel": 0.5, "Fairy": 0.0},
    "Dark": {"Fighting": 0.5, "Psychic": 2.0, "Ghost": 2.0, "Dark": 0.5, "Fairy": 0.5},
    "Steel": {"Fire": 0.5, "Water": 0.5, "Electric": 0.5, "Ice": 2.0, "Rock": 2.0, "Steel": 0.5, "Fairy": 2.0},
    "Fairy": {"Fire": 0.5, "Fighting": 2.0, "Poison": 0.5, "Dragon": 2.0, "Dark": 2.0, "Steel": 0.5},
}

TYPE_EMOJI = {
    "Normal": "⚪", "Fire": "🔥", "Water": "💧", "Electric": "⚡", "Grass": "🌿", "Ice": "❄️",
    "Fighting": "🥊", "Poison": "☠️", "Ground": "🌍", "Flying": "🕊️", "Psychic": "🔮", "Bug": "🐛",
    "Rock": "🪨", "Ghost": "👻", "Dragon": "🐉", "Dark": "🌙", "Steel": "⚙️", "Fairy": "✨",
}

# Reliable representative move examples by attacking type (for counter-type hints)
COUNTER_MOVE_HINTS = {
    "Normal": "Body Slam / Return",
    "Fire": "Flamethrower / Flare Blitz",
    "Water": "Surf / Hydro Pump",
    "Electric": "Thunderbolt / Wild Charge",
    "Grass": "Energy Ball / Leaf Blade",
    "Ice": "Ice Beam / Ice Punch",
    "Fighting": "Close Combat / Aura Sphere",
    "Poison": "Sludge Bomb / Gunk Shot",
    "Ground": "Earthquake / Earth Power",
    "Flying": "Hurricane / Brave Bird",
    "Psychic": "Psychic / Psyshock",
    "Bug": "U-turn / Bug Buzz",
    "Rock": "Stone Edge / Rock Slide",
    "Ghost": "Shadow Ball / Shadow Claw",
    "Dragon": "Draco Meteor / Dragon Claw",
    "Dark": "Knock Off / Dark Pulse",
    "Steel": "Flash Cannon / Iron Head",
    "Fairy": "Moonblast / Play Rough",
}


def normalize_type(name: str) -> str | None:
    key = name.strip().capitalize()
    return key if key in ATTACK_CHART else None


def get_defensive_profile(def_types: list[str]) -> dict[str, list[str]]:
    quad_weak, weak, resist, quad_resist, immune = [], [], [], [], []
    clean_types = [t.capitalize() for t in def_types if t.capitalize() in ATTACK_CHART]

    for atk_type in ALL_TYPES:
        mult = 1.0
        for dt in clean_types:
            mult *= ATTACK_CHART[atk_type].get(dt, 1.0)
        if mult == 0.0:
            immune.append(atk_type)
        elif mult >= 4.0:
            quad_weak.append(atk_type)
        elif mult >= 2.0:
            weak.append(atk_type)
        elif mult <= 0.25:
            quad_resist.append(atk_type)
        elif mult <= 0.5:
            resist.append(atk_type)

    return {
        "quad_weak": quad_weak,
        "weak": weak,
        "resist": resist,
        "quad_resist": quad_resist,
        "immune": immune,
    }


def best_multiplier(atk_types: list[str], def_types: list[str]) -> float:
    best = 0.0
    for at in atk_types:
        at_c = at.capitalize()
        if at_c not in ATTACK_CHART:
            continue
        mult = 1.0
        for dt in def_types:
            mult *= ATTACK_CHART[at_c].get(dt.capitalize(), 1.0)
        if mult > best:
            best = mult
    return best
