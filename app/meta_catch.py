"""Curated meta catching guide by region for @Pokeveebot players.

Recommends only high-value, battle-relevant Pokémon per region and highlights
important pre-evolution moves to keep before evolving.
"""

REGION_ORDER: list[str] = [
    "kanto",
    "johto",
    "hoenn",
    "sinnoh",
    "unova",
    "kalos",
    "alola",
    "galar",
    "paldea",
]

REGION_LABELS: dict[str, str] = {
    "kanto": "Kanto",
    "johto": "Johto",
    "hoenn": "Hoenn",
    "sinnoh": "Sinnoh",
    "unova": "Unova",
    "kalos": "Kalos",
    "alola": "Alola",
    "galar": "Galar",
    "paldea": "Paldea",
}

REGION_META_CATCH: dict[str, list[dict[str, str | None]]] = {
    "kanto": [
        {
            "name": "Gyarados",
            "tier": "S",
            "role": "Setup Sweeper",
            "pre_evo_move": "None (evolve Magikarp at Lv.20+)",
            "note": "Dragon Dance + Waterfall/Crunch sweeps unprepared teams.",
        },
        {
            "name": "Dragonite",
            "tier": "S",
            "role": "Dragon Dance Sweeper",
            "pre_evo_move": "Dragon Dance (Dragonair Lv.55/61) · Extreme Speed if available",
            "note": "Huge Attack + bulk; great late-game cleaner.",
        },
        {
            "name": "Gengar",
            "tier": "S",
            "role": "Fast Special Attacker",
            "pre_evo_move": "Shadow Ball / Sludge Bomb (via TM/Haunter)",
            "note": "Top speed tier + Ghost/Poison coverage.",
        },
        {
            "name": "Alakazam",
            "tier": "A",
            "role": "Fast Special Sweeper",
            "pre_evo_move": "Psychic (Kadabra Lv.40) · Recover",
            "note": "Blistering Speed & SpA; hits hard with Focus Blast/Shadow Ball.",
        },
        {
            "name": "Snorlax",
            "tier": "A",
            "role": "Special Tank / Breaker",
            "pre_evo_move": "Body Slam (Munchlax/Snorlax) · Belly Drum",
            "note": "Massive HP/SpD sponges special hits and retaliates with Earthquake.",
        },
        {
            "name": "Zapdos",
            "tier": "S",
            "role": "Bulky Special Pivot",
            "pre_evo_move": "None (Legendary)",
            "note": "Great Electric/Flying typing with Thunderbolt, Roost & Heat Wave.",
        },
    ],
    "johto": [
        {
            "name": "Tyranitar",
            "tier": "S",
            "role": "All-around Breaker",
            "pre_evo_move": "Stone Edge / Crunch (Pupitar/Tyranitar)",
            "note": "Elite BST, destroys Psychic/Ghost/Flying leads.",
        },
        {
            "name": "Scizor",
            "tier": "S",
            "role": "Priority Sweeper / Pivot",
            "pre_evo_move": "Swords Dance (Scyther Lv.36-50) · Bug Bite",
            "note": "Bullet Punch + Swords Dance + great defensive typing (1x weakness to Fire).",
        },
        {
            "name": "Blissey",
            "tier": "A",
            "role": "Special Wall",
            "pre_evo_move": "Soft-Boiled / Seismic Toss (Chansey)",
            "note": "Shuts down pure special attackers with massive HP & SpD.",
        },
        {
            "name": "Umbreon",
            "tier": "A",
            "role": "Mixed Wall",
            "pre_evo_move": "Baton Pass / Wish (Eevee) · Foul Play",
            "note": "Very bulky Dark-type; great stall & support.",
        },
        {
            "name": "Heracross",
            "tier": "A",
            "role": "Physical Wallbreaker",
            "pre_evo_move": "Close Combat / Megahorn",
            "note": "Strong STAB combo that punishes Dark, Rock & Steel.",
        },
        {
            "name": "Raikou",
            "tier": "A",
            "role": "Fast Special Sweeper",
            "pre_evo_move": "None (Legendary)",
            "note": "Fast Electric with Calm Mind + Thunderbolt.",
        },
    ],
    "hoenn": [
        {
            "name": "Metagross",
            "tier": "S",
            "role": "Bulky Physical Attacker",
            "pre_evo_move": "Meteor Mash (Metang Lv.44) · Agility (Metang)",
            "note": "Steel/Psychic tank with massive Attack and Defense.",
        },
        {
            "name": "Salamence",
            "tier": "S",
            "role": "Setup / Mixed Sweeper",
            "pre_evo_move": "Dragon Dance (Bagon/Shelgon) · Crunch",
            "note": "High Speed + Attack; threatens most non-Fairy teams.",
        },
        {
            "name": "Swampert",
            "tier": "S",
            "role": "Bulky Tank / Breaker",
            "pre_evo_move": "Earthquake (Marshtomp Lv.52) · Waterfall",
            "note": "Only weak to Grass; strong Earthquake/Ice Beam coverage.",
        },
        {
            "name": "Gardevoir",
            "tier": "A",
            "role": "Special Attacker",
            "pre_evo_move": "Moonblast (Kirlia Lv.53/58) · Calm Mind",
            "note": "Great Dragon/Fighting check with Psychic + Moonblast.",
        },
        {
            "name": "Breloom",
            "tier": "A",
            "role": "Status / Physical Breaker",
            "pre_evo_move": "Spore (Shroomish Lv.40!) — MUST learn before evolving!",
            "note": "Spore is Shroomish-only; losing it drops Breloom's value heavily.",
        },
        {
            "name": "Blaziken",
            "tier": "S",
            "role": "Fast Physical/Mixed Sweeper",
            "pre_evo_move": "Flare Blitz / Close Combat / Swords Dance",
            "note": "Explosive offensive typing that breaks Steel and Ice cores.",
        },
    ],
    "sinnoh": [
        {
            "name": "Garchomp",
            "tier": "S",
            "role": "Premier Sweeper",
            "pre_evo_move": "Outrage / Earthquake (Gabite)",
            "note": "Meta-defining Speed (102), Attack (130), and Ground/Dragon STAB.",
        },
        {
            "name": "Lucario",
            "tier": "S",
            "role": "Physical or Special Sweeper",
            "pre_evo_move": "Nasty Plot (Riolu Lv.47) · Swords Dance",
            "note": "Flexible Close Combat / Aura Sphere + Extreme Speed/Flash Cannon.",
        },
        {
            "name": "Togekiss",
            "tier": "S",
            "role": "Bulky Special Sweeper",
            "pre_evo_move": "Nasty Plot / Air Slash (Togetic)",
            "note": "Great Fairy/Flying typing; destroys Dragons & Fighting types.",
        },
        {
            "name": "Infernape",
            "tier": "A",
            "role": "Fast Mixed Attacker",
            "pre_evo_move": "Nasty Plot (Chimchar Lv.23!) · Flare Blitz / Close Combat",
            "note": "Fast wallbreaker; keep Nasty Plot on Chimchar for special sets.",
        },
        {
            "name": "Weavile",
            "tier": "A",
            "role": "Revenge Killer",
            "pre_evo_move": "Ice Shard (Sneasel) · Knock Off",
            "note": "Base 125 Speed destroys Garchomp, Dragonite & Ghost/Psychics.",
        },
        {
            "name": "Rotom-Wash",
            "tier": "A",
            "role": "Bulky Pivot",
            "pre_evo_move": "Hydro Pump (Wash form) · Volt Switch / Will-O-Wisp",
            "note": "Only 1 weakness (Grass); great defensive utility.",
        },
    ],
    "unova": [
        {
            "name": "Volcarona",
            "tier": "S",
            "role": "Quiver Dance Sweeper",
            "pre_evo_move": "Quiver Dance (Larvesta/Volcarona) · Fiery Dance / Bug Buzz",
            "note": "One Quiver Dance often wins the entire battle.",
        },
        {
            "name": "Hydreigon",
            "tier": "S",
            "role": "Special Wallbreaker",
            "pre_evo_move": "Dark Pulse / Draco Meteor (Zweilous/Hydreigon)",
            "note": "High BST & great coverage with Flash Cannon/Flamethrower.",
        },
        {
            "name": "Excadrill",
            "tier": "S",
            "role": "Physical Sweeper / Spinner",
            "pre_evo_move": "Earthquake / Swords Dance (Drilbur Lv.33-41)",
            "note": "Crushes Electric, Steel, Rock & Fairy with Iron Head + EQ.",
        },
        {
            "name": "Ferrothorn",
            "tier": "S",
            "role": "Physical Wall",
            "pre_evo_move": "Power Whip / Gyro Ball / Leech Seed",
            "note": "Elite resistances; walls Dragons, Waters & Fairies.",
        },
        {
            "name": "Haxorus",
            "tier": "A",
            "role": "Raw Physical Breaker",
            "pre_evo_move": "Dragon Dance / Outrage (Fraxure)",
            "note": "Base 147 Attack melts defensive cores after one boost.",
        },
        {
            "name": "Chandelure",
            "tier": "A",
            "role": "Special Nuke",
            "pre_evo_move": "Shadow Ball / Energy Ball (Lampent Lv.53/55)",
            "note": "Base 145 SpA; huge Fire/Ghost damage.",
        },
    ],
    "kalos": [
        {
            "name": "Greninja",
            "tier": "S",
            "role": "Fast Sweeper",
            "pre_evo_move": "Hydro Pump / Ice Beam / Dark Pulse",
            "note": "Base 122 Speed; hits nearly everything super effectively.",
        },
        {
            "name": "Aegislash",
            "tier": "S",
            "role": "Stance Tank / Sweeper",
            "pre_evo_move": "Shadow Ball / Swords Dance (Doublade)",
            "note": "Top-tier Ghost/Steel typing with King's Shield mind games.",
        },
        {
            "name": "Sylveon",
            "tier": "A",
            "role": "Special Wall / Attacker",
            "pre_evo_move": "Wish / Baton Pass (Eevee) · Moonblast",
            "note": "Reliable Dragon check with strong SpA & SpD.",
        },
        {
            "name": "Talonflame",
            "tier": "A",
            "role": "Fast Priority Attacker",
            "pre_evo_move": "Brave Bird / Flare Blitz (Fletchinder)",
            "note": "Base 126 Speed pressures Fighting, Grass & Bug types.",
        },
        {
            "name": "Goodra",
            "tier": "A",
            "role": "Special Tank",
            "pre_evo_move": "Draco Meteor / Flamethrower / Sludge Bomb",
            "note": "Base 150 SpD absorbs special nukes easily.",
        },
    ],
    "alola": [
        {
            "name": "Mimikyu",
            "tier": "S",
            "role": "Setup Sweeper / Check",
            "pre_evo_move": "Swords Dance / Play Rough / Shadow Sneak",
            "note": "Ghost/Fairy typing + priority makes it a top clutch pick.",
        },
        {
            "name": "Toxapex",
            "tier": "S",
            "role": "Defensive Wall",
            "pre_evo_move": "Recover / Toxic / Scald",
            "note": "Hardest physical/mixed wall to break without super-effective hits.",
        },
        {
            "name": "Kommo-o",
            "tier": "A",
            "role": "All-around Sweeper",
            "pre_evo_move": "Dragon Dance / Close Combat / Clanging Scales",
            "note": "Great stats across the board; threatens Steel/Dark/Dragon.",
        },
        {
            "name": "Golisopod",
            "tier": "A",
            "role": "Bulky Priority Breaker",
            "pre_evo_move": "First Impression / Liquidation / Sucker Punch",
            "note": "Huge physical bulk and turn-1 priority nuke.",
        },
        {
            "name": "Primarina",
            "tier": "A",
            "role": "Special Attacker / Tank",
            "pre_evo_move": "Moonblast / Sparkling Aria / Calm Mind",
            "note": "Water/Fairy is one of the best dual typings in the game.",
        },
    ],
    "galar": [
        {
            "name": "Dragapult",
            "tier": "S",
            "role": "Fastest Meta Sweeper",
            "pre_evo_move": "Dragon Dance / Dragon Darts / Shadow Ball",
            "note": "Base 142 Speed outruns almost the entire unboosted meta.",
        },
        {
            "name": "Corviknight",
            "tier": "S",
            "role": "Physical Wall",
            "pre_evo_move": "Roost / Iron Head / Body Press",
            "note": "Steel/Flying typing walls Ground, Fairy, Grass & Dragon.",
        },
        {
            "name": "Cinderace",
            "tier": "S",
            "role": "Fast Physical Attacker",
            "pre_evo_move": "Pyro Ball / High Jump Kick / U-turn",
            "note": "Base 119 Speed + huge burst damage.",
        },
        {
            "name": "Urshifu",
            "tier": "S",
            "role": "Wallbreaker",
            "pre_evo_move": "Close Combat / Wicked Blow or Surging Strikes",
            "note": "Bypasses passive defense boosts with guaranteed crits.",
        },
        {
            "name": "Grimmsnarl",
            "tier": "A",
            "role": "Support / Bulky Attacker",
            "pre_evo_move": "Spirit Break / Sucker Punch / Bulk Up",
            "note": "Dark/Fairy utility that shuts down Dragons & Psychics.",
        },
    ],
    "paldea": [
        {
            "name": "Kingambit",
            "tier": "S",
            "role": "Late-Game Sweeper",
            "pre_evo_move": "Swords Dance / Sucker Punch / Kowtow Cleave (Bisharp)",
            "note": "Elite Dark/Steel typing; cleans up endgame battles.",
        },
        {
            "name": "Gholdengo",
            "tier": "S",
            "role": "Special Sweeper",
            "pre_evo_move": "Make It Rain / Shadow Ball / Nasty Plot",
            "note": "Steel/Ghost has tons of resistances and huge SpA.",
        },
        {
            "name": "Baxcalibur",
            "tier": "S",
            "role": "Dragon Dance Breaker",
            "pre_evo_move": "Dragon Dance / Glaive Rush / Icicle Crash",
            "note": "Massive Attack (145) + Dragon/Ice STAB combo.",
        },
        {
            "name": "Annihilape",
            "tier": "S",
            "role": "Bulky Setup Attacker",
            "pre_evo_move": "Rage Fist (Primeape — use 20x to evolve!) · Bulk Up",
            "note": "Ghost/Fighting typing with insane Bulk Up scaling.",
        },
        {
            "name": "Meowscarada",
            "tier": "A",
            "role": "Fast Attacker",
            "pre_evo_move": "Flower Trick / Knock Off / U-turn",
            "note": "Base 123 Speed with guaranteed-crit Flower Trick.",
        },
    ],
}


def resolve_region_key(raw: str | None) -> str | None:
    if not raw:
        return None
    q = raw.strip().lower()
    if q in REGION_META_CATCH:
        return q
    for key, label in REGION_LABELS.items():
        if q == label.lower() or key.startswith(q):
            return key
    return None


def render_region_catch(region_key: str) -> str:
    label = REGION_LABELS.get(region_key, region_key.title())
    entries = REGION_META_CATCH.get(region_key, [])
    lines = [
        f"<b>{label} — Top Meta Catches</b>",
        "<i>Tap a Pokémon button below for full build &amp; moveset.</i>\n",
    ]
    for i, e in enumerate(entries, 1):
        pre = e.get("pre_evo_move") or ""
        vital = f" — <b>Pre-Evo:</b> {pre}" if pre and not pre.lower().startswith("none") else ""
        lines.append(f"<b>{i}. [{e['tier']}] {e['name']}</b> · {e['role']}{vital}\n")
    return "\n".join(lines).rstrip()
