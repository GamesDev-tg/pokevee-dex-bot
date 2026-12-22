"""Strict 3-state @Pokeveebot battle message & move/pokemon parser."""

import re
from dataclasses import dataclass, field


CHALLENGE_RE = re.compile(r"has challenged .+ to a battle", re.IGNORECASE)
NOT_READY_RE = re.compile(r"is not ready", re.IGNORECASE)
BATTLE_BEGINS_RE = re.compile(r"battle begins", re.IGNORECASE)
CURRENT_TURN_RE = re.compile(r"current turn\s*:", re.IGNORECASE)
DEFEATED_RE = re.compile(r"^(?P<winner>.+?)\s+has defeated\s+(?P<loser>.+?)\.", re.IGNORECASE | re.MULTILINE)
PRIZE_RE = re.compile(r"Prize:\s*(?P<prize>\d+)", re.IGNORECASE)

# Example: "Dragonite [Dragon / Flying]\nLv. 100 • HP 378/378"
POKE_BLOCK_RE = re.compile(
    r"(?:Opponent's\s+)?(?P<name>[A-Za-z0-9' .-]+?)\s*\[(?P<types>[A-Za-z /]+)\]\s*\n"
    r"Lv\.\s*(?P<level>\d+)\s*[•·]\s*HP\s*(?P<hp>\d+)/(?P<max_hp>\d+)"
)

# Example: "Slam [Normal]\nPower: 80, Accuracy: 75"
MOVE_BLOCK_RE = re.compile(
    r"^(?P<name>[A-Za-z0-9' .-]+?)\s*\[(?P<mtype>[A-Za-z]+)\]\s*\n"
    r"Power:\s*(?P<power>\d+|—|-|N/A),\s*Accuracy:\s*(?P<acc>\d+|—|-|∞|N/A)",
    re.MULTILINE,
)


@dataclass
class ParsedMessage:
    state: str = "other"  # "challenge", "battle_start", "battle_end", "other"
    winner: str | None = None
    loser: str | None = None
    prize: int = 0
    pokemon_seen: list[dict] = field(default_factory=list)
    moves_seen: list[dict] = field(default_factory=list)


def parse_pokevee_message(text: str) -> ParsedMessage:
    if not text or not text.strip():
        return ParsedMessage()

    result = ParsedMessage()

    # 1. Challenge Lobby -> IGNORE (never pin)
    if CHALLENGE_RE.search(text) or NOT_READY_RE.search(text):
        result.state = "challenge"
        return result

    # 2. Battle Ended -> UNPIN & log winner/loser/prize
    defeat_match = DEFEATED_RE.search(text)
    if defeat_match:
        result.state = "battle_end"
        result.winner = defeat_match.group("winner").strip()
        result.loser = defeat_match.group("loser").strip()
        prize_match = PRIZE_RE.search(text)
        if prize_match:
            result.prize = int(prize_match.group("prize"))
        return result

    # 3. Active Battle (Start or Mid-Battle) -> PIN silently & parse Pokemon/moves
    if CURRENT_TURN_RE.search(text) and (BATTLE_BEGINS_RE.search(text) or POKE_BLOCK_RE.search(text)):
        result.state = "battle_start"

    for m in POKE_BLOCK_RE.finditer(text):
        types = [t.strip().capitalize() for t in m.group("types").split("/") if t.strip()]
        result.pokemon_seen.append(
            {
                "name": m.group("name").strip(),
                "types": types,
                "level": int(m.group("level")),
                "max_hp": int(m.group("max_hp")),
            }
        )

    for m in MOVE_BLOCK_RE.finditer(text):
        p_raw = m.group("power")
        a_raw = m.group("acc")
        result.moves_seen.append(
            {
                "name": m.group("name").strip(),
                "type": m.group("mtype").strip().capitalize(),
                "power": int(p_raw) if p_raw.isdigit() else None,
                "accuracy": int(a_raw) if a_raw.isdigit() else None,
            }
        )

    return result
