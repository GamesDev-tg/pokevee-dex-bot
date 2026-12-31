import asyncio
import hashlib
import html
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatType, ParseMode
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
    Message,
)

from app.config import settings
from app.db import Database, split_prize_pool, today_iso
from app.meta_catch import REGION_LABELS, REGION_META_CATCH, REGION_ORDER, render_region_catch, resolve_region_key
from app.parser import parse_pokevee_message
from app.silhouette import compute_silhouette_hash, find_best_silhouette_match
from app.pokedex import (
    NATURES_CHEATSHEET,
    PokedexService,
    calc_final_stats,
    calc_stat,
    derive_ev_variants,
    ev_priority_line,
    explain_ev_build,
    get_available_forms,
    iv_recommendation,
    make_stat_bar,
    speed_tiers,
    stat_stars,
    suggest_item,
)
from app.types_chart import COUNTER_MOVE_HINTS, TYPE_EMOJI, get_defensive_profile, normalize_type

_SMOGON_SETS: dict[str, list[dict]] = {}
try:
    from pathlib import Path as _Path
    _sp = _Path(__file__).resolve().parent.parent / "data" / "smogon_sets.json"
    if _sp.exists():
        _SMOGON_SETS = json.loads(_sp.read_text(encoding="utf-8"))
except Exception:
    _SMOGON_SETS = {}


def get_smogon_sets(name: str) -> list[dict]:
    q = name.strip().lower()
    if q in _SMOGON_SETS:
        return _SMOGON_SETS[q]
    alt = q.replace("_", " ").replace("-", " ")
    if alt in _SMOGON_SETS:
        return _SMOGON_SETS[alt]
    return []

logging.basicConfig(level=logging.INFO)
dp = Dispatcher()


_seen_users_chats_today: set[tuple[str, str, int]] = set()


@dp.message.outer_middleware()
async def _track_users_and_chats(handler, event: Message, data):
    try:
        txt = event.text or ""
        if txt.startswith("/"):
            day = today_iso()
            if event.chat and event.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
                ck = (day, "c", event.chat.id)
                if ck not in _seen_users_chats_today:
                    _seen_users_chats_today.add(ck)
                    db.record_chat(event.chat.id, event.chat.title, str(event.chat.type))
    except Exception as exc:
        logging.debug("Track user/chat skipped: %s", exc)
    return await handler(event, data)

db = Database()
db.load_seed_json()
dex = PokedexService(db)


async def send_log(bot: Bot, text: str) -> None:
    logs_chat_id = db.get_logs_chat_id()
    if not logs_chat_id:
        return
    try:
        await bot.send_message(chat_id=logs_chat_id, text=f"📝 <b>[Auto Log]</b> {text}")
    except Exception as exc:
        logging.warning("Failed to send auto log to %s: %s", logs_chat_id, exc)


async def run_backup_to_group(bot: Bot, reason: str = "Daily Auto Backup") -> tuple[bool, str]:
    backup_chat_id = db.get_backup_chat_id()
    if not backup_chat_id:
        return False, "No backup group set. Run <code>/setbackup</code> in your backup group first."
    try:
        json_path, csv_path, db_path = db.export_all_to_files()
        stamp = today_iso()
        await bot.send_document(
            chat_id=backup_chat_id,
            document=FSInputFile(str(json_path)),
            caption=f"💾 <b>{html.escape(reason)}</b> ({stamp}) — JSON Snapshot",
        )
        await bot.send_document(
            chat_id=backup_chat_id,
            document=FSInputFile(str(csv_path)),
            caption=f"📊 Battle Logs CSV ({stamp})",
        )
        if db_path:
            await bot.send_document(
                chat_id=backup_chat_id,
                document=FSInputFile(str(db_path)),
                caption=f"🗄️ SQLite DB Backup ({stamp})",
            )
        db.set_setting("last_backup_date", stamp)
        await send_log(bot, f"{html.escape(reason)} sent to backup group (<code>{backup_chat_id}</code>).")
        return True, f"Backup sent to <code>{backup_chat_id}</code>."
    except Exception as exc:
        logging.warning("Backup failed: %s", exc)
        return False, f"Backup failed: {html.escape(str(exc))}"


def format_types(types: list[str]) -> str:
    return " / ".join(f"{TYPE_EMOJI.get(t, '')} {t}" for t in types)


def render_build_card(mon: dict) -> str:
    s = mon["stats"]
    bst = sum(s.values())
    prof = get_defensive_profile(mon["types"])
    weak_parts = []
    if prof["quad_weak"]:
        weak_parts.append("4× " + ", ".join(prof["quad_weak"]))
    if prof["weak"]:
        weak_parts.append("2× " + ", ".join(prof["weak"]))
    weak_line = " · ".join(weak_parts) or "None"
    dex_str = f"#{mon['dex']:03d} " if mon.get("dex") else ""

    return (
        f"<b>{dex_str}{html.escape(mon['name'])}</b> · {format_types(mon['types'])}\n"
        f"<b>BST:</b> {bst} · <b>Role:</b> {html.escape(mon['role'])}\n\n"
        f"<b>Base Stats</b>\n"
        f"<code>HP </code> <code>{make_stat_bar(s['hp'])}</code> <b>{s['hp']}</b> {stat_stars(s['hp'])}\n"
        f"<code>Atk</code> <code>{make_stat_bar(s['atk'])}</code> <b>{s['atk']}</b> {stat_stars(s['atk'])}\n"
        f"<code>Def</code> <code>{make_stat_bar(s['def'])}</code> <b>{s['def']}</b> {stat_stars(s['def'])}\n"
        f"<code>SpA</code> <code>{make_stat_bar(s['spa'])}</code> <b>{s['spa']}</b> {stat_stars(s['spa'])}\n"
        f"<code>SpD</code> <code>{make_stat_bar(s['spd'])}</code> <b>{s['spd']}</b> {stat_stars(s['spd'])}\n"
        f"<code>Spe</code> <code>{make_stat_bar(s['spe'])}</code> <b>{s['spe']}</b> {stat_stars(s['spe'])}\n\n"
        f"<b>Recommended Build</b>\n"
        f"• <b>EVs:</b> <code>{html.escape(mon['ev_spread'])}</code>\n"
        f"• <b>Train Order:</b> <code>{html.escape(ev_priority_line(mon['ev_spread']))}</code>\n"
        f"• <b>IVs:</b> <code>{html.escape(iv_recommendation(mon))}</code>\n"
        f"• <b>Nature:</b> {html.escape(mon['nature'])}\n"
        f"• <b>Why:</b> <i>{html.escape(explain_ev_build(mon))}</i>\n\n"
        f"<b>Weaknesses:</b> {weak_line}"
    )


def render_counter_card(mon: dict) -> str:
    prof = get_defensive_profile(mon["types"])
    counters = dex.get_counters(mon, limit=4)

    lines = [f"⚔️ <b>Best Counters for {html.escape(mon['name'])}</b> ({format_types(mon['types'])})\n"]
    weak_parts = []
    if prof["quad_weak"]:
        weak_parts.append("<b>4×</b> " + ", ".join(prof["quad_weak"]))
    if prof["weak"]:
        weak_parts.append("<b>2×</b> " + ", ".join(prof["weak"]))
    lines.append("<b>Weak To:</b> " + (" · ".join(weak_parts) or "None"))
    if prof["immune"]:
        lines.append("<b>Immune To:</b> " + ", ".join(prof["immune"]))

    top_weak_types = prof["quad_weak"] + prof["weak"]
    if top_weak_types:
        lines.append("\n<b>Best Counter Move Types:</b>")
        for t in top_weak_types[:4]:
            mult = "4×" if t in prof["quad_weak"] else "2×"
            hint = COUNTER_MOVE_HINTS.get(t, t)
            lines.append(f"• {TYPE_EMOJI.get(t, '')} <b>{t} ({mult})</b> — e.g. {hint}")

    if counters:
        lines.append("\n<b>Top Counter Pokémon:</b>")
        for i, c in enumerate(counters, 1):
            mult_lbl = "4×" if c["off_mult"] >= 4 else "2×"
            spd_note = f"Outspeeds ({c['spe']} vs {mon['stats']['spe']})" if c["outspeeds"] else f"Spe {c['spe']}"
            lines.append(f"{i}. <b>{html.escape(c['name'])}</b> ({mult_lbl}) · {spd_note}")

    return "\n".join(lines)


def render_giveaway_card(g: dict) -> str:
    shares = split_prize_pool(g["total_tokens"], 3)
    return (
        f"🎉 <b>Token Giveaway Live!</b>\n\n"
        f"• <b>Total Pool:</b> {g['total_tokens']:,} Tokens\n"
        f"• <b>Value Each:</b> {g['pokedollars_each']:,} Pokedollars\n"
        f"• <b>Total Value:</b> <b>{g['total_pokedollars']:,} Pokedollars</b>\n"
        f"• <b>Participants:</b> <b>{g['entries_count']}</b>\n\n"
        f"<b>3-Winner Split (50% / 30% / 20%):</b>\n"
        f"🥇 1st: <b>{shares[0]:,}</b> tokens ({shares[0] * g['pokedollars_each']:,} Pokedollars)\n"
        f"🥈 2nd: <b>{shares[1]:,}</b> tokens ({shares[1] * g['pokedollars_each']:,} Pokedollars)\n"
        f"🥉 3rd: <b>{shares[2]:,}</b> tokens ({shares[2] * g['pokedollars_each']:,} Pokedollars)"
    )


def giveaway_keyboard(gid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎟️ Join Giveaway", callback_data=f"gjoin:{gid}")],
            [InlineKeyboardButton(text="🏆 Pick 3 Winners (Admin)", callback_data=f"gdraw:{gid}")],
        ]
    )


def pokemon_artwork_url(mon: dict) -> str | None:
    dex_num = mon.get("dex")
    if isinstance(dex_num, int) and dex_num > 0:
        return f"https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/official-artwork/{dex_num}.png"
    return None


async def send_pokemon_card(message: Message, mon: dict, text: str, reply_markup: InlineKeyboardMarkup) -> None:
    url = pokemon_artwork_url(mon)
    if url and len(text) <= 1024:
        try:
            await message.answer_photo(photo=url, caption=text, reply_markup=reply_markup)
            return
        except Exception as exc:
            logging.warning("Photo send failed for %s: %s", mon.get("name"), exc)
    await message.answer(text, reply_markup=reply_markup)


async def edit_pokemon_card(callback: CallbackQuery, mon: dict, text: str, reply_markup: InlineKeyboardMarkup) -> None:
    msg = callback.message
    if not msg:
        return
    try:
        if msg.photo and len(text) <= 1024:
            await msg.edit_caption(caption=text, reply_markup=reply_markup)
            return
        if not msg.photo:
            await msg.edit_text(text=text, reply_markup=reply_markup)
            return
    except Exception:
        pass
    await send_pokemon_card(msg, mon, text, reply_markup)


def render_speed_card(mon: dict) -> str:
    t100 = speed_tiers(mon["stats"]["spe"], 100)
    t50 = speed_tiers(mon["stats"]["spe"], 50)
    return (
        f"⚡ <b>{html.escape(mon['name'])} Speed Tiers</b> (Base: <b>{mon['stats']['spe']}</b>)\n\n"
        f"• <b>Lv.100:</b> {t100['neutral_0']} (0 EV) / {t100['neutral_252']} (252) / "
        f"{t100['pos_252']} (+Spe)\n"
        f"• <b>Lv.50:</b> {t50['neutral_0']} (0 EV) / {t50['neutral_252']} (252) / "
        f"{t50['pos_252']} (+Spe)"
    )


def render_ev_builds_card(mon: dict) -> str:
    variants = derive_ev_variants(mon)
    lines = [
        f"<b>{html.escape(mon['name'])} — EV &amp; Nature Builds</b>",
        f"{format_types(mon['types'])} · <b>BST:</b> {sum(mon['stats'].values())}\n",
    ]
    for i, v in enumerate(variants, 1):
        lines.append(
            f"<b>{i}. {html.escape(v['label'])}</b> — <i>{html.escape(v['role'])}</i>\n"
            f"   • EVs: <code>{html.escape(v['ev_spread'])}</code>\n"
            f"   • Nature: {html.escape(v['nature'])}"
        )
    return "\n".join(lines)


def ev_buttons(name: str) -> InlineKeyboardMarkup:
    key = name.lower().replace(" ", "_")
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="EV Build", callback_data=f"bld:{key}"),
                InlineKeyboardButton(text="Counters", callback_data=f"ctr:{key}"),
                InlineKeyboardButton(text="Speed Tiers", callback_data=f"spd:{key}"),
            ]
        ]
    )


def render_final_stats_card(mon: dict) -> str:
    fs100 = calc_final_stats(mon["stats"], mon["ev_spread"], mon["nature"], level=100)
    fs50 = calc_final_stats(mon["stats"], mon["ev_spread"], mon["nature"], level=50)
    labels = [("hp", "HP"), ("atk", "Atk"), ("def", "Def"), ("spa", "SpA"), ("spd", "SpD"), ("spe", "Spe")]
    lines = [
        f"<b>{html.escape(mon['name'])} — Final Stats (31 IVs)</b>",
        f"EVs: <code>{html.escape(mon['ev_spread'])}</code> · {html.escape(mon['nature'])}",
        f"Train first: <code>{html.escape(ev_priority_line(mon['ev_spread']))}</code>\n",
        "<code>Stat   Lv.50  Lv.100</code>",
    ]
    for k, lbl in labels:
        lines.append(f"<code>{lbl:<5}  {fs50[k]:>5}  {fs100[k]:>6}</code>")
    return "\n".join(lines)


def build_buttons(name: str) -> InlineKeyboardMarkup:
    key = name.lower().replace(" ", "_")
    rows = [
        [
            InlineKeyboardButton(text="Counters", callback_data=f"ctr:{key}"),
            InlineKeyboardButton(text="Speed Tiers", callback_data=f"spd:{key}"),
        ],
        [
            InlineKeyboardButton(text="Final Stats", callback_data=f"fst:{key}"),
            InlineKeyboardButton(text="More EV / Nature Builds", callback_data=f"evs:{key}"),
        ],
        [
            InlineKeyboardButton(
                text="DM Nature & EV Guide",
                url=f"https://t.me/{settings.bot_username}?start=guide_{key}",
            )
        ],
    ]
    forms = get_available_forms(name)
    if forms:
        base = name.strip().lower().split("-")[0].split()[0]
        rows.append([InlineKeyboardButton(text=f"Forms ({len(forms)})", callback_data=f"frm:{base}")])
    smg = get_smogon_sets(name)
    if smg:
        rows.append([InlineKeyboardButton(text=f"⚔️ Competitive Sets ({len(smg)})", callback_data=f"smg:{key}:0")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def render_smogon_set_card(mon: dict, sets: list[dict], idx: int) -> str:
    s = sets[idx]
    ev_str = s.get("ev_spread") or mon["ev_spread"]
    return (
        f"⚔️ <b>{html.escape(mon['name'])} — {html.escape(s['tier'])} Set ({idx + 1}/{len(sets)})</b>\n"
        f"<b>{html.escape(s['label'])}</b>\n\n"
        f"• <b>EVs:</b> <code>{html.escape(ev_str)}</code>\n"
        f"• <b>Train Order:</b> <code>{html.escape(ev_priority_line(ev_str))}</code>\n"
        f"• <b>Nature:</b> {html.escape(s.get('nature') or mon['nature'])}"
    )


def smogon_set_keyboard(key: str, idx: int, total: int) -> InlineKeyboardMarkup:
    nav = []
    if total > 1:
        prev_i = (idx - 1) % total
        next_i = (idx + 1) % total
        nav.append(InlineKeyboardButton(text="⬅️ Prev", callback_data=f"smg:{key}:{prev_i}"))
        nav.append(InlineKeyboardButton(text=f"{idx + 1}/{total}", callback_data=f"smg:{key}:{idx}"))
        nav.append(InlineKeyboardButton(text="Next ➡️", callback_data=f"smg:{key}:{next_i}"))
    rows = []
    if nav:
        rows.append(nav)
    rows.append([
        InlineKeyboardButton(text="📊 Back to Build", callback_data=f"bld:{key}"),
        InlineKeyboardButton(text="DM Nature Guide", url=f"https://t.me/{settings.bot_username}?start=guide_{key}"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def guide_nature_keyboard(mon: dict) -> InlineKeyboardMarkup:
    key = mon["name"].lower().replace(" ", "_")
    s = mon["stats"]
    if s["atk"] >= s["spa"] + 15:
        choices = ["Jolly", "Adamant", "Brave", "Impish", "Careful", "Hardy"]
    elif s["spa"] >= s["atk"] + 15:
        choices = ["Timid", "Modest", "Quiet", "Bold", "Calm", "Hardy"]
    else:
        choices = ["Hasty", "Naive", "Jolly", "Timid", "Adamant", "Modest"]
    rows = [
        [
            InlineKeyboardButton(text=choices[0], callback_data=f"nat:{key}:{choices[0]}"),
            InlineKeyboardButton(text=choices[1], callback_data=f"nat:{key}:{choices[1]}"),
            InlineKeyboardButton(text=choices[2], callback_data=f"nat:{key}:{choices[2]}"),
        ],
        [
            InlineKeyboardButton(text=choices[3], callback_data=f"nat:{key}:{choices[3]}"),
            InlineKeyboardButton(text=choices[4], callback_data=f"nat:{key}:{choices[4]}"),
            InlineKeyboardButton(text=choices[5], callback_data=f"nat:{key}:{choices[5]}"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def render_dm_nature_result(mon: dict, nature_name: str) -> str:
    fs100 = calc_final_stats(mon["stats"], mon["ev_spread"], nature_name, level=100)
    fs50 = calc_final_stats(mon["stats"], mon["ev_spread"], nature_name, level=50)
    labels = [("hp", "HP"), ("atk", "Atk"), ("def", "Def"), ("spa", "SpA"), ("spd", "SpD"), ("spe", "Spe")]
    lines = [
        f"<b>{html.escape(mon['name'])} — EV &amp; IV Guide ({html.escape(nature_name)})</b>",
        f"{format_types(mon['types'])} · <b>Role:</b> {html.escape(mon['role'])}\n",
        f"• <b>EV Spread:</b> <code>{html.escape(mon['ev_spread'])}</code>",
        f"• <b>Train Order:</b> <code>{html.escape(ev_priority_line(mon['ev_spread']))}</code>",
        f"• <b>IV Priority:</b> <code>{html.escape(iv_recommendation(mon))}</code>\n",
        "<code>Stat   Lv.50  Lv.100</code>",
    ]
    for k, lbl in labels:
        lines.append(f"<code>{lbl:<5}  {fs50[k]:>5}  {fs100[k]:>6}</code>")
    lines.append("\n<i>Tip: Focus your first 252 EVs on the stat boosted by your Nature or highest base stat.</i>")
    return "\n".join(lines)


def ev_checklist_keyboard(mon: dict, nature_name: str, mask: int = 0) -> InlineKeyboardMarkup:
    key = mon["name"].lower().replace(" ", "_")
    parts = [p.strip() for p in mon["ev_spread"].split("/") if p.strip()][:3]
    check_row = []
    for i, part in enumerate(parts):
        done = bool(mask & (1 << i))
        new_mask = mask ^ (1 << i)
        label = f"✅ {part}" if done else f"⬜ {part}"
        check_row.append(InlineKeyboardButton(text=label, callback_data=f"evc:{key}:{nature_name}:{new_mask}"))
    base_kb = guide_nature_keyboard(mon).inline_keyboard
    return InlineKeyboardMarkup(inline_keyboard=([check_row] if check_row else []) + base_kb)


def catch_regions_keyboard(active_region: str | None = None) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if active_region and active_region in REGION_META_CATCH:
        mons = REGION_META_CATCH[active_region]
        for i in range(0, len(mons), 3):
            chunk = mons[i : i + 3]
            rows.append([
                InlineKeyboardButton(
                    text=f"📊 {e['name']}",
                    callback_data=f"bld:{e['name'].lower().replace(' ', '_')}",
                )
                for e in chunk
            ])
    for i in range(0, len(REGION_ORDER), 3):
        chunk = REGION_ORDER[i : i + 3]
        rows.append(
            [InlineKeyboardButton(text=REGION_LABELS[k], callback_data=f"cat:{k}") for k in chunk]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def counter_buttons(name: str) -> InlineKeyboardMarkup:
    key = name.lower().replace(" ", "_")
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 EV Build", callback_data=f"bld:{key}"),
                InlineKeyboardButton(text="⚡ Speed Tiers", callback_data=f"spd:{key}"),
            ]
        ]
    )


def speed_buttons(name: str) -> InlineKeyboardMarkup:
    key = name.lower().replace(" ", "_")
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 EV Build", callback_data=f"bld:{key}"),
                InlineKeyboardButton(text="⚔️ Counters", callback_data=f"ctr:{key}"),
            ]
        ]
    )


async def apply_battle_state(bot: Bot, chat_id: int, msg_id: int | None, text: str) -> dict:
    parsed = parse_pokevee_message(text)
    if parsed.state == "challenge":
        return {"action": "ignored_challenge", "parsed": parsed}

    for mv in parsed.moves_seen:
        db.upsert_synced_move(mv["name"], mv["type"], mv["power"], mv["accuracy"])

    if parsed.state == "battle_start" and msg_id:
        try:
            await bot.pin_chat_message(chat_id=chat_id, message_id=msg_id, disable_notification=True)
            db.set_active_pin(chat_id, msg_id)
            await send_log(bot, f"📌 Battle pinned in chat <code>{chat_id}</code> (msg <code>{msg_id}</code>).")
            return {"action": "pinned", "parsed": parsed}
        except Exception as exc:
            if "message to pin not found" in str(exc).lower():
                await asyncio.sleep(2)
                try:
                    await bot.pin_chat_message(chat_id=chat_id, message_id=msg_id, disable_notification=True)
                    db.set_active_pin(chat_id, msg_id)
                    await send_log(bot, f"📌 Battle pinned in chat <code>{chat_id}</code> (msg <code>{msg_id}</code>).")
                    return {"action": "pinned", "parsed": parsed}
                except Exception as exc2:
                    exc = exc2
            logging.warning("Pin failed in %s: %s", chat_id, exc)
            await send_log(
                bot,
                f"⚠️ <b>Pin failed</b> in chat <code>{chat_id}</code> (msg <code>{msg_id}</code>): "
                f"<code>{html.escape(str(exc))}</code>\nMake sure the bot is Admin with <b>Pin Messages</b> enabled.",
            )
            return {"action": "pin_failed", "parsed": parsed}

    if parsed.state == "battle_end":
        winner = parsed.winner or "Unknown"
        loser = parsed.loser or "Unknown"
        db.log_battle_result(chat_id, winner, loser, parsed.prize)
        await send_log(
            bot,
            f"🏁 Battle ended in <code>{chat_id}</code>: <b>{html.escape(winner)}</b> defeated "
            f"<b>{html.escape(loser)}</b> (Prize: {parsed.prize} 💵).",
        )
        active = db.get_active_pin(chat_id, message_id=msg_id) if msg_id else db.get_active_pin(chat_id)
        if active:
            target_mid = active["message_id"]
            try:
                await bot.unpin_chat_message(chat_id=chat_id, message_id=target_mid)
            except Exception as exc:
                logging.warning("Unpin failed in %s (msg %s): %s", chat_id, target_mid, exc)
            db.clear_active_pin(chat_id, message_id=target_mid)
            return {"action": "unpinned", "parsed": parsed}
        return {"action": "battle_logged", "parsed": parsed}

    return {"action": "parsed", "parsed": parsed}


async def process_sync_batch(chat_id: int, only_today: bool) -> dict:
    rows = db.get_messages_for_sync(chat_id, only_today=only_today)
    moves_count = 0
    battles_ended = 0
    battles_started = 0
    ids: list[int] = []
    for row in rows:
        ids.append(row["id"])
        parsed = parse_pokevee_message(row["raw_text"])
        for mv in parsed.moves_seen:
            db.upsert_synced_move(mv["name"], mv["type"], mv["power"], mv["accuracy"])
            moves_count += 1
        if parsed.state == "battle_start":
            battles_started += 1
        elif parsed.state == "battle_end":
            battles_ended += 1
            if not row["synced"]:
                db.log_battle_result(chat_id, parsed.winner or "Unknown", parsed.loser or "Unknown", parsed.prize, msg_date=row["msg_date"])
    db.mark_messages_synced(ids)
    return {
        "messages": len(rows),
        "moves": moves_count,
        "battles_started": battles_started,
        "battles_ended": battles_ended,
    }


def extract_target_user_id(message: Message) -> int | None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) == 2 and parts[1].strip().isdigit():
        return int(parts[1].strip())
    if message.reply_to_message and message.reply_to_message.from_user:
        return message.reply_to_message.from_user.id
    return None


def parse_chat_id_arg(message: Message) -> int:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) == 2:
        raw = parts[1].strip()
        if raw.lstrip("-").isdigit():
            return int(raw)
    return message.chat.id


# ---- Public Commands ----
def public_help_text() -> str:
    return (
        f"<b>Pokévee Dex (@{html.escape(settings.bot_username)})</b>\n"
        f"Companion for <b>@{html.escape(settings.pokevee_bot_username)}</b>\n\n"
        "<b>Pokémon &amp; Meta</b>\n"
        "• <code>/build &lt;mon&gt;</code> · <code>/data &lt;mon&gt;</code> — <b>Full stats, EVs, IVs &amp; sets</b>\n"
        "• <code>/counter &lt;mon&gt;</code> — <b>Weaknesses &amp; counters</b>\n"
        "• <code>/catch [region]</code> — <b>Top meta catches</b>\n"
        "• <code>/move &lt;name&gt;</code> — <b>Move stats &amp; usage</b>\n"
        "• <code>/matchup &lt;p1&gt; &lt;p2&gt;</code> — <b>Speed &amp; STAB check</b>\n"
        "• <code>/compare &lt;p1&gt; &lt;p2&gt;</code> — <b>Stat compare</b>\n"
        "• <code>/speed &lt;p1&gt; &lt;p2&gt;</code> — <b>Speed tiers</b>\n"
        "• <code>/type &lt;t1&gt; [t2]</code> — <b>Type chart</b>\n"
        "• <code>/weakto &lt;type&gt;</code> · <code>/strongto &lt;type&gt;</code>\n"
        "• <code>/natures</code> — <b>Natures chart</b>\n\n"
        "<b>Reply Commands</b>\n"
        "• <code>/answer</code> — <b>Identify /guess</b> <i>(reply to photo)</i>\n"
        "• <code>/tpin [1-20m]</code> — <b>Pin battle</b> <i>(reply to battle)</i>\n"
        "• <code>/unpin</code> — <b>Unpin battle</b> <i>(reply to battle)</i>\n"
        "• <code>/feedback &lt;msg&gt;</code> — <b>Report data</b> <i>(reply to proof)</i>\n\n"
        "<b>Community</b>\n"
        "• <code>/rankings</code> · <code>/stats</code> <i>(DM)</i> · <code>/gstatus</code> · <code>/fund</code>\n"
        f"• <b>Inline:</b> <code>@{html.escape(settings.bot_username)} garchomp</code>"
    )


def admin_help_text() -> str:
    return (
        "🛡️ <b>Pokévee Dex — Admin Help</b>\n\n"
        "<b>Admin Commands (Owner + Promoted Admins):</b>\n"
        "• <code>/adminhelp</code> — Show this admin help menu\n"
        "• <code>/sync</code> — Sync today's @Pokeveebot messages (or reply to one)\n"
        "• <code>/synced</code> — Sync all @Pokeveebot messages from this group\n"
        "• <code>/tpin [1-20m]</code> / <code>/unpin</code> / <code>/end</code> — Pin / unpin active battle\n"
        "• <code>/giveaway &lt;tickets&gt; &lt;price_each&gt;</code> — Start a lottery/giveaway\n"
        "• <code>/sell &lt;count&gt;</code> (reply) or <code>/sell &lt;user_id&gt; &lt;count&gt;</code> — Assign tickets\n"
        "• <code>/settokens &lt;amount&gt;</code> / <code>/addtokens &lt;+n|-n&gt;</code> — Adjust total tickets\n"
        "• <code>/setprice &lt;price_each&gt;</code> — Adjust price per ticket\n"
        "• <code>/draw</code> — Animated 3-winner draw (99% Prize Pool / 1% Event Fund)\n"
        "• <code>/cancelgiveaway</code> — Cancel active lottery/giveaway\n"
        "• <code>/fund</code> — Check Event / Mini-Game Fund balance (1%)\n"
        "• <code>/drawguide</code> — Step-by-step lottery draw guide\n"
        "• <code>/answers</code> — List latest 30 saved /answer entries\n"
        "• <code>/setanswer &lt;id|name&gt;</code> — Overwrite cached /answer\n"
        "• <code>/weeklyreport</code> — Post meta summary to Auto Logs\n\n"
        "<b>Owner Only:</b>\n"
        "• <code>/botstats</code> — Registered users, groups &amp; bot analytics\n"
        "• <code>/feedbacks</code> — View saved user feedback notes\n"
        "• <code>/seedsil [n]</code> — Pre-seed silhouette hashes (#1..N)\n"
        "• <code>/resetanswers</code> — Clear all cached /answer entries\n"
        "• <code>/setlogs [chat_id]</code> / <code>/clearlogs</code> — Auto Logs group\n"
        "• <code>/setbackup [chat_id]</code> / <code>/clearbackup</code> — Daily Backup group\n"
        "• <code>/backupnow</code> — Trigger immediate backup\n"
        "• <code>/addadmin &lt;id|reply&gt;</code> / <code>/removeadmin &lt;id|reply&gt;</code> / <code>/admins</code>\n"
        "• <code>/export</code> — Export JSON + CSV + SQLite backup in DM"
    )


def help_buttons(user_id: int | None, is_admin_view: bool = False) -> InlineKeyboardMarkup:
    is_privileged = bool(user_id and db.is_bot_admin(user_id))
    rows = []
    if is_admin_view:
        rows.append([InlineKeyboardButton(text="📖 Public Help", callback_data="help:public")])
    else:
        btn_row = [InlineKeyboardButton(text="📖 Help", callback_data="help:public")]
        if is_privileged:
            btn_row.append(InlineKeyboardButton(text="🛡️ Admin Help", callback_data="help:admin"))
        rows.append(btn_row)
    rows.append([InlineKeyboardButton(text="Add to Your Group", url=f"https://t.me/{settings.bot_username}?startgroup=true")])
    rows.append([
        InlineKeyboardButton(text="💬 Support Group", url="https://t.me/pokeveedex"),
        InlineKeyboardButton(text="🗑️ Close", callback_data="del:msg"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@dp.message(Command("start"))
async def cmd_start(message: Message, bot: Bot) -> None:
    user = message.from_user
    uid = user.id if user else None
    if user:
        try:
            db.record_user(user.id, user.username, user.full_name)
            if message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
                db.record_chat(message.chat.id, message.chat.title, str(message.chat.type))
        except Exception as exc:
            logging.warning("record_user/chat error: %s", exc)
        uname = f"@{user.username}" if user.username else "no username"
        await send_log(
            bot,
            f"👤 <b>/start</b> by {html.escape(user.full_name)} ({html.escape(uname)}, <code>{user.id}</code>) "
            f"in <code>{message.chat.id}</code>",
        )
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) == 2 and parts[1].startswith("guide_"):
        mon_query = parts[1][len("guide_") :].replace("_", " ")
        mon = await dex.get_pokemon(mon_query)
        if mon:
            await message.answer(
                f"<b>{html.escape(mon['name'])} — Choose Your Nature</b>\n"
                f"Recommended: <b>{html.escape(mon['nature'])}</b>\n"
                f"EVs: <code>{html.escape(mon['ev_spread'])}</code>\n\n"
                "Tap the Nature your Pokémon has to see exact Lv.50/100 stats and training order:",
                reply_markup=guide_nature_keyboard(mon),
            )
            return
    await message.answer(
        f"⚡ <b>Welcome to Pokévee Dex (@{html.escape(settings.bot_username)})</b>\n"
        f"Your <b>@{html.escape(settings.pokevee_bot_username)}</b> EV, counter &amp; battle companion.\n\n"
        "Tap <b>Help</b> below or send <code>/help</code> to see all commands.\n"
        f"Inline: <code>@{html.escape(settings.bot_username)} garchomp</code>",
        reply_markup=help_buttons(uid, is_admin_view=False),
    )


@dp.callback_query(F.data.startswith("smg:"))
async def cb_smogon_set(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer("Invalid set.", show_alert=True)
        return
    _, key, idx_str = parts
    mon = await dex.get_pokemon(key.replace("_", " "))
    if not mon:
        await callback.answer("Pokémon not found.", show_alert=True)
        return
    sets = get_smogon_sets(mon["name"])
    if not sets:
        await callback.answer("No competitive sets found.", show_alert=True)
        return
    idx = int(idx_str) % len(sets) if idx_str.isdigit() else 0
    await edit_pokemon_card(
        callback,
        mon,
        render_smogon_set_card(mon, sets, idx),
        smogon_set_keyboard(key, idx, len(sets)),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("nat:"))
async def cb_nature_guide(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer("Invalid selection.", show_alert=True)
        return
    _, key, nat_name = parts
    mon = await dex.get_pokemon(key.replace("_", " "))
    if not mon:
        await callback.answer("Pokémon not found.", show_alert=True)
        return
    text = render_dm_nature_result(mon, nat_name)
    if callback.message:
        await callback.message.edit_text(text, reply_markup=ev_checklist_keyboard(mon, nat_name, 0))
    await callback.answer()


@dp.callback_query(F.data.startswith("evc:"))
async def cb_ev_checklist(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.answer()
        return
    _, key, nat_name, mask_str = parts
    mask = int(mask_str) if mask_str.isdigit() else 0
    mon = await dex.get_pokemon(key.replace("_", " "))
    if not mon:
        await callback.answer("Pokémon not found.", show_alert=True)
        return
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=ev_checklist_keyboard(mon, nat_name, mask))
    await callback.answer("EV milestone updated!")


@dp.message(Command("move"))
async def cmd_move(message: Message) -> None:
    import httpx
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer("Usage: <code>/move Earthquake</code>")
        return
    raw_name = parts[1].strip()
    slug = raw_name.lower().replace(" ", "-")
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"https://pokeapi.co/api/v2/move/{slug}")
            if resp.status_code != 200:
                await message.answer(f"Move <b>{html.escape(raw_name)}</b> not found.")
                return
            data = resp.json()
    except Exception as exc:
        logging.warning("Move lookup failed: %s", exc)
        await message.answer("Could not fetch move data right now. Try again shortly.")
        return
    m_name = data.get("name", slug).replace("-", " ").title()
    m_type = (data.get("type") or {}).get("name", "normal").title()
    m_class = (data.get("damage_class") or {}).get("name", "status").title()
    power = data.get("power")
    acc = data.get("accuracy")
    pp = data.get("pp")
    usage = 0
    try:
        for row in db.get_top_moves(limit=50):
            if row["name"].lower() == m_name.lower():
                usage = row["count"]
                break
    except Exception:
        pass
    lines = [
        f"<b>{html.escape(m_name)}</b> · {TYPE_EMOJI.get(m_type, '')} {m_type} ({m_class})",
        f"• <b>Power:</b> {power if power is not None else '—'} | <b>Accuracy:</b> {f'{acc}%' if acc is not None else '—'} | <b>PP:</b> {pp if pp is not None else '—'}",
    ]
    if usage:
        lines.append(f"• <b>Synced @Pokeveebot Usage:</b> {usage}×")
    if m_class == "Status":
        lines.append("<i>Note: Status moves may behave differently in @Pokeveebot.</i>")
    await message.answer("\n".join(lines))


@dp.message(Command("matchup"))
async def cmd_matchup(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Usage: <code>/matchup Garchomp Charizard</code>")
        return
    m1 = await dex.get_pokemon(parts[1])
    m2 = await dex.get_pokemon(parts[2])
    if not m1 or not m2:
        await message.answer("Could not find one or both Pokémon.")
        return
    s1, s2 = m1["stats"]["spe"], m2["stats"]["spe"]
    spd_line = (
        f"<b>{html.escape(m1['name'])}</b> outspeeds ({s1} vs {s2})"
        if s1 > s2
        else (f"<b>{html.escape(m2['name'])}</b> outspeeds ({s2} vs {s1})" if s2 > s1 else f"Speed tie ({s1} vs {s2})")
    )
    p1 = get_defensive_profile(m1["types"])
    p2 = get_defensive_profile(m2["types"])
    def best_mult(atk_types: list[str], def_prof: dict) -> str:
        best = 1.0
        best_t = ""
        for t in atk_types:
            if t in def_prof["quad_weak"] and best < 4.0:
                best, best_t = 4.0, t
            elif t in def_prof["weak"] and best < 2.0:
                best, best_t = 2.0, t
        return f"{best:.0f}× ({best_t})" if best >= 2.0 else "1× (neutral)"
    await message.answer(
        f"⚔️ <b>Matchup: {html.escape(m1['name'])} vs {html.escape(m2['name'])}</b>\n\n"
        f"• <b>Speed:</b> {spd_line}\n"
        f"• <b>{html.escape(m1['name'])} STAB vs {html.escape(m2['name'])}:</b> {best_mult(m1['types'], p2)}\n"
        f"• <b>{html.escape(m2['name'])} STAB vs {html.escape(m1['name'])}:</b> {best_mult(m2['types'], p1)}"
    )


@dp.message(Command("weeklyreport"))
async def cmd_weeklyreport(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        return
    st = db.get_stats()
    top = db.get_top_moves(limit=5)
    lines = [
        "📊 <b>Pokévee Dex — Weekly Meta Report</b>\n",
        f"• <b>Cached Pokémon:</b> {st.get('pokemon_count', 0)}",
        f"• <b>Synced Battles:</b> {st.get('battles_count', 0)}",
        f"• <b>Synced Moves:</b> {st.get('moves_count', 0)}",
    ]
    if top:
        lines.append("\n<b>Top Synced Moves:</b>")
        for r in top:
            lines.append(f"• {html.escape(r['name'])} — {r['count']}×")
    report = "\n".join(lines)
    await message.answer(report)
    await send_log(bot, report)


@dp.message(Command("seedsil"))
async def cmd_seedsil(message: Message) -> None:
    import httpx
    if not message.from_user or message.from_user.id != settings.owner_telegram_id:
        return
    parts = (message.text or "").split(maxsplit=1)
    limit = 50
    if len(parts) == 2 and parts[1].strip().isdigit():
        limit = max(1, min(200, int(parts[1].strip())))
    status_msg = await message.answer(f"⏳ Seeding silhouette hashes for Dex #1–{limit}...")
    raw_sil = db.get_setting("silhouette_cache")
    sil_map = json.loads(raw_sil) if raw_sil else {}
    if not isinstance(sil_map, dict):
        sil_map = {}
    added = 0
    async with httpx.AsyncClient(timeout=8.0) as client:
        for dex_id in range(1, limit + 1):
            try:
                meta = await client.get(f"https://pokeapi.co/api/v2/pokemon/{dex_id}")
                if meta.status_code != 200:
                    continue
                name = meta.json().get("name", f"#{dex_id}").replace("-", " ").title()
                art = await client.get(
                    f"https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/official-artwork/{dex_id}.png"
                )
                if art.status_code != 200:
                    continue
                h = compute_silhouette_hash(art.content)
                if h:
                    sil_map[h] = name
                    added += 1
            except Exception:
                continue
    db.set_setting("silhouette_cache", json.dumps(sil_map, ensure_ascii=False))
    await status_msg.edit_text(f"✅ Seeded <b>{added}</b> silhouette hashes (total cached: <b>{len(sil_map)}</b>).")


@dp.message(Command("feedback"))
async def cmd_feedback(message: Message, bot: Bot) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer(
            "<b>Send Feedback for Pokévee Dex</b>\n"
            "Usage: <code>/feedback &lt;your suggestion or bug&gt;</code>\n\n"
            "<i>For wrong moves, stats, or /answer reports, reply to the forwarded "
            "@Pokeveebot message as proof when running /feedback.</i>"
        )
        return
    fb_text = parts[1].strip()
    user = message.from_user
    who = html.escape(user.full_name) if user else "Unknown"
    uid = user.id if user else 0
    uname = f"@{user.username}" if (user and user.username) else "no username"
    has_proof = bool(message.reply_to_message)
    proof_note = "Yes (replied message attached)" if has_proof else "No (ask user for @Pokeveebot proof if needed)"
    log_msg = (
        f"💬 <b>User Feedback</b> from {who} ({html.escape(uname)}, <code>{uid}</code>) "
        f"in <code>{message.chat.id}</code>\n"
        f"• <b>Proof:</b> {proof_note}\n"
        f"• <b>Message:</b> {html.escape(fb_text)}"
    )
    try:
        raw_log = db.get_setting("feedback_log")
        entries = json.loads(raw_log) if raw_log else []
        if not isinstance(entries, list):
            entries = []
        entries.append({
            "date": today_iso(),
            "user_id": uid,
            "name": user.full_name if user else "Unknown",
            "username": user.username if user else None,
            "chat_id": message.chat.id,
            "has_proof": has_proof,
            "message": fb_text,
        })
        db.set_setting("feedback_log", json.dumps(entries[-200:], ensure_ascii=False))
    except Exception as exc:
        logging.warning("Could not persist feedback note: %s", exc)
    await send_log(bot, log_msg)
    logs_chat_id = db.get_logs_chat_id()
    if logs_chat_id and message.reply_to_message:
        try:
            await message.reply_to_message.forward(chat_id=logs_chat_id)
        except Exception as exc:
            logging.warning("Could not forward feedback proof: %s", exc)
    await message.answer(
        "✅ Thanks! Your feedback has been sent for review.\n"
        + (
            "<i>Proof attached.</i>"
            if has_proof
            else "<i>If this is about a move, stat, or wrong /answer, please also reply to the @Pokeveebot message as proof next time.</i>"
        )
    )


@dp.message(Command("feedbacks"))
async def cmd_feedbacks(message: Message) -> None:
    if not message.from_user or message.from_user.id != settings.owner_telegram_id:
        return
    try:
        raw_log = db.get_setting("feedback_log")
        entries = json.loads(raw_log) if raw_log else []
    except Exception:
        entries = []
    if not entries:
        await message.answer("No feedback notes recorded yet.")
        return
    lines = [f"<b>Saved Feedback Notes (latest {min(15, len(entries))} of {len(entries)})</b>\n"]
    for i, e in enumerate(reversed(entries[-15:]), 1):
        proof_tag = " [Proof]" if e.get("has_proof") else ""
        lines.append(
            f"{i}. <b>{html.escape(str(e.get('name', 'Unknown')))}</b> "
            f"(<code>{e.get('user_id', 0)}</code>, {e.get('date', '')}){proof_tag}\n"
            f"   {html.escape(str(e.get('message', '')))}"
        )
    await message.answer("\n".join(lines))


@dp.message(Command("catch"))
async def cmd_catch(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) == 2:
        region_key = resolve_region_key(parts[1])
        if region_key:
            await message.answer(render_region_catch(region_key), reply_markup=catch_regions_keyboard(region_key))
            return
        await message.answer(
            "Unknown region. Choose a region below (e.g. <code>/catch sinnoh</code>):",
            reply_markup=catch_regions_keyboard(),
        )
        return
    await message.answer(
        "<b>Regional Meta Catching Guide</b>\n"
        "Pick a region to see top battle-worthy Pokémon to catch and key pre-evolution moves:",
        reply_markup=catch_regions_keyboard(),
    )


@dp.callback_query(F.data.startswith("cat:"))
async def cb_catch_region(callback: CallbackQuery) -> None:
    region_key = (callback.data or "").split(":", 1)[1]
    if region_key not in REGION_LABELS:
        await callback.answer("Region not found.", show_alert=True)
        return
    if callback.message:
        await callback.message.edit_text(render_region_catch(region_key), reply_markup=catch_regions_keyboard(region_key))
    await callback.answer()


@dp.message(Command("help"))
async def cmd_help(message: Message) -> None:
    uid = message.from_user.id if message.from_user else None
    await message.answer(
        public_help_text(),
        reply_markup=help_buttons(uid, is_admin_view=False),
    )


@dp.message(Command("adminhelp"))
async def cmd_adminhelp(message: Message, bot: Bot) -> None:
    uid = message.from_user.id if message.from_user else None
    if not uid or not db.is_bot_admin(uid):
        await message.answer("⛔ This command is for Bot Admins and the Owner only.")
        return
    if message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        try:
            await bot.send_message(
                chat_id=uid,
                text=admin_help_text(),
                reply_markup=help_buttons(uid, is_admin_view=True),
            )
            note = await message.answer("🛡️ Admin Help sent to your DM.")
            await asyncio.sleep(10)
            try:
                await note.delete()
            except Exception:
                pass
            return
        except Exception:
            pass
    await message.answer(
        admin_help_text(),
        reply_markup=help_buttons(uid, is_admin_view=True),
    )


@dp.message(Command("del", "delete"))
async def cmd_owner_delete(message: Message) -> None:
    if not message.from_user or message.from_user.id != settings.owner_telegram_id:
        return
    if message.reply_to_message:
        try:
            await message.reply_to_message.delete()
        except Exception as exc:
            logging.debug("Owner /del target failed: %s", exc)
    try:
        await message.delete()
    except Exception as exc:
        logging.debug("Owner /del command delete failed: %s", exc)


@dp.callback_query(F.data == "del:msg")
async def cb_delete_message(callback: CallbackQuery) -> None:
    if callback.message:
        try:
            await callback.message.delete()
        except Exception as exc:
            logging.debug("Delete message skipped: %s", exc)
            await callback.answer("Could not delete (check bot permissions).", show_alert=True)
            return
    await callback.answer()


@dp.callback_query(F.data == "help:public")
async def cb_help_public(callback: CallbackQuery) -> None:
    uid = callback.from_user.id if callback.from_user else None
    if callback.message:
        try:
            await callback.message.edit_text(
                public_help_text(),
                reply_markup=help_buttons(uid, is_admin_view=False),
            )
            await callback.answer()
            return
        except Exception:
            pass
        await callback.message.answer(
            public_help_text(),
            reply_markup=help_buttons(uid, is_admin_view=False),
        )
    await callback.answer()


@dp.callback_query(F.data == "help:admin")
async def cb_help_admin(callback: CallbackQuery) -> None:
    uid = callback.from_user.id if callback.from_user else None
    if not uid or not db.is_bot_admin(uid):
        await callback.answer("⛔ Admins only.", show_alert=True)
        return
    await callback.message.answer(
        admin_help_text(),
        reply_markup=help_buttons(uid, is_admin_view=True),
    )
    await callback.answer()


@dp.message(Command("build", "data"))
async def cmd_build(message: Message, bot: Bot) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Usage: <code>/build Charizard</code>")
        return
    mon = await dex.get_pokemon(parts[1])
    if not mon:
        await message.answer(f"Could not find <b>{html.escape(parts[1])}</b>. Check the spelling and try again.")
        return
    if message.from_user:
        await send_log(
            bot,
            f"📊 <b>/build</b> {html.escape(mon['name'])} by {html.escape(message.from_user.full_name)} "
            f"(<code>{message.from_user.id}</code>)",
        )
    await send_pokemon_card(message, mon, render_build_card(mon), build_buttons(mon["name"]))


@dp.message(Command("counter"))
async def cmd_counter(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Usage: <code>/counter Charizard</code>")
        return
    mon = await dex.get_pokemon(parts[1])
    if not mon:
        await message.answer(f"Could not find <b>{html.escape(parts[1])}</b>. Check the spelling and try again.")
        return
    await send_pokemon_card(message, mon, render_counter_card(mon), counter_buttons(mon["name"]))


@dp.message(Command("type"))
async def cmd_type(message: Message) -> None:
    parts = (message.text or "").split()[1:]
    if not parts or len(parts) > 2:
        await message.answer("Usage: <code>/type Fire Flying</code> or <code>/type Water</code>")
        return
    types = []
    for p in parts:
        nt = normalize_type(p)
        if not nt:
            await message.answer(f"Unknown type: <b>{html.escape(p)}</b>")
            return
        types.append(nt)

    prof = get_defensive_profile(types)
    lines = [f"🛡️ <b>Defensive Type Chart:</b> {format_types(types)}\n"]
    if prof["quad_weak"]:
        lines.append("<b>4× Weak:</b> " + ", ".join(prof["quad_weak"]))
    if prof["weak"]:
        lines.append("<b>2× Weak:</b> " + ", ".join(prof["weak"]))
    if prof["resist"]:
        lines.append("<b>½× Resist:</b> " + ", ".join(prof["resist"]))
    if prof["quad_resist"]:
        lines.append("<b>¼× Resist:</b> " + ", ".join(prof["quad_resist"]))
    if prof["immune"]:
        lines.append("<b>0× Immune:</b> " + ", ".join(prof["immune"]))
    await message.answer("\n".join(lines))


@dp.message(Command("speed"))
async def cmd_speed(message: Message) -> None:
    parts = (message.text or "").split()[1:]
    if not parts:
        await message.answer("Usage: <code>/speed Charizard</code> or <code>/speed Charizard Garchomp</code>")
        return
    m1 = await dex.get_pokemon(parts[0])
    if not m1:
        await message.answer(f"Could not find <b>{html.escape(parts[0])}</b>.")
        return

    if len(parts) == 1:
        t100 = speed_tiers(m1["stats"]["spe"], 100)
        t50 = speed_tiers(m1["stats"]["spe"], 50)
        await message.answer(
            f"⚡ <b>{html.escape(m1['name'])} Speed Tiers</b> (Base: <b>{m1['stats']['spe']}</b>)\n\n"
            f"<b>Lv. 100:</b> 0 EV: {t100['neutral_0']} · Max Neutral: {t100['neutral_252']} · Max+: {t100['pos_252']}\n"
            f"<b>Lv. 50:</b> 0 EV: {t50['neutral_0']} · Max Neutral: {t50['neutral_252']} · Max+: {t50['pos_252']}"
        )
        return

    m2 = await dex.get_pokemon(parts[1])
    if not m2:
        await message.answer(f"Could not find <b>{html.escape(parts[1])}</b>.")
        return
    s1, s2 = m1["stats"]["spe"], m2["stats"]["spe"]
    if s1 > s2:
        verdict = f"<b>{html.escape(m1['name'])}</b> moves first ({s1} vs {s2})."
    elif s2 > s1:
        verdict = f"<b>{html.escape(m2['name'])}</b> moves first ({s2} vs {s1})."
    else:
        verdict = f"<b>Speed Tie!</b> Both have {s1} Base Speed."
    await message.answer(f"⚡ <b>Speed Check:</b> {html.escape(m1['name'])} vs {html.escape(m2['name'])}\n{verdict}")


@dp.message(Command("compare"))
async def cmd_compare(message: Message) -> None:
    parts = (message.text or "").split()[1:]
    if len(parts) < 2:
        await message.answer("Usage: <code>/compare Charizard Garchomp</code>")
        return
    m1 = await dex.get_pokemon(parts[0])
    m2 = await dex.get_pokemon(parts[1])
    if not m1 or not m2:
        missing = parts[0] if not m1 else parts[1]
        await message.answer(f"Could not find <b>{html.escape(missing)}</b>.")
        return

    s1, s2 = m1["stats"], m2["stats"]
    bst1, bst2 = sum(s1.values()), sum(s2.values())
    labels = [("hp", "HP"), ("atk", "Atk"), ("def", "Def"), ("spa", "SpA"), ("spd", "SpD"), ("spe", "Spe")]
    lines = [
        f"<b>{html.escape(m1['name'])}</b> vs <b>{html.escape(m2['name'])}</b>",
        f"BST: <b>{bst1}</b> vs <b>{bst2}</b>\n",
    ]
    for key, label in labels:
        v1, v2 = s1[key], s2[key]
        mark = " &gt; " if v1 > v2 else (" &lt; " if v2 > v1 else " = ")
        lines.append(f"<code>{label:<3}</code> <b>{v1}</b>{mark}<b>{v2}</b>")

    sp1_100 = speed_tiers(s1["spe"], 100)["pos_252"]
    sp2_100 = speed_tiers(s2["spe"], 100)["pos_252"]
    sp1_50 = speed_tiers(s1["spe"], 50)["pos_252"]
    sp2_50 = speed_tiers(s2["spe"], 50)["pos_252"]
    faster = m1["name"] if s1["spe"] > s2["spe"] else (m2["name"] if s2["spe"] > s1["spe"] else "Speed Tie")
    lines.append(
        f"\n<b>Max+ Speed:</b>\n"
        f"• Lv.100: {sp1_100} vs {sp2_100}\n"
        f"• Lv.50: {sp1_50} vs {sp2_50}\n"
        f"• Faster: <b>{html.escape(faster)}</b>"
    )
    await message.answer("\n".join(lines))


@dp.message(Command("weakto"))
async def cmd_weakto(message: Message) -> None:
    parts = (message.text or "").split()[1:]
    if not parts:
        await message.answer("Usage: <code>/weakto Ice</code> or <code>/weakto Ground</code>")
        return
    t = normalize_type(parts[0])
    if not t:
        await message.answer(f"Unknown type: <b>{html.escape(parts[0])}</b>")
        return

    quad, dbl = [], []
    for mon in db.get_all_pokemon():
        prof = get_defensive_profile(mon["types"])
        if t in prof["quad_weak"]:
            quad.append(mon["name"])
        elif t in prof["weak"]:
            dbl.append(mon["name"])

    lines = [f"<b>Cached Pokemon weak to {TYPE_EMOJI.get(t, '')} {t}:</b>\n"]
    if quad:
        lines.append("<b>4x Weak:</b> " + ", ".join(html.escape(n) for n in quad[:15]))
    if dbl:
        lines.append("<b>2x Weak:</b> " + ", ".join(html.escape(n) for n in dbl[:20]))
    if not quad and not dbl:
        lines.append("None found in cache yet.")
    await message.answer("\n".join(lines))


@dp.message(Command("strongto"))
async def cmd_strongto(message: Message) -> None:
    parts = (message.text or "").split()[1:]
    if not parts or len(parts) > 2:
        await message.answer("Usage: <code>/strongto Fire</code> or <code>/strongto Fire Ground</code>")
        return
    req_types = []
    for p in parts:
        nt = normalize_type(p)
        if not nt:
            await message.answer(f"Unknown type: <b>{html.escape(p)}</b>")
            return
        req_types.append(nt)

    immune, qres, res = [], [], []
    for mon in db.get_all_pokemon():
        prof = get_defensive_profile(mon["types"])
        all_res = set(prof["immune"]) | set(prof["quad_resist"]) | set(prof["resist"])
        if not all(t in all_res for t in req_types):
            continue
        if all(t in prof["immune"] for t in req_types):
            immune.append(mon["name"])
        elif any(t in prof["quad_resist"] for t in req_types):
            qres.append(mon["name"])
        else:
            res.append(mon["name"])

    label = " + ".join(f"{TYPE_EMOJI.get(t, '')} {t}" for t in req_types)
    lines = [f"<b>Cached Pokemon strong vs {label}:</b>\n"]
    if immune:
        lines.append("<b>Immune (0x):</b> " + ", ".join(html.escape(n) for n in immune[:15]))
    if qres:
        lines.append("<b>4x Resist (1/4x):</b> " + ", ".join(html.escape(n) for n in qres[:15]))
    if res:
        lines.append("<b>Resist (1/2x):</b> " + ", ".join(html.escape(n) for n in res[:20]))
    if not immune and not qres and not res:
        lines.append("None found in cache yet.")
    await message.answer("\n".join(lines))


@dp.message(Command("tutorial"))
async def cmd_tutorial(message: Message) -> None:
    await message.answer(
        f"<b>Pokevee Dex (@{html.escape(settings.bot_username)}) — Quick Tutorial</b>\n\n"
        "<b>1. Builds, Final Stats &amp; Forms</b>\n"
        "• <code>/build charizard</code> — Stats, EV spread, Nature &amp; Item\n"
        "• Tap <b>Final Stats</b> for exact Lv.50 / Lv.100 numbers\n"
        "• <code>/build arceus fire</code> or <code>/build mega charizard x</code>\n"
        "• Tap <b>Forms</b> to switch between all 18 Arceus types, Megas &amp; regional forms\n\n"
        "<b>2. Counters &amp; Comparisons</b>\n"
        "• <code>/counter garchomp</code> — 4x/2x weaknesses &amp; top counters\n"
        "• <code>/compare charizard garchomp</code> — Side-by-side stat &amp; speed duel\n"
        "• <code>/weakto ice</code> — Find cached Pokemon weak to a type\n"
        "• <code>/strongto fire ground</code> — Find Pokemon resisting 1 or 2 types\n"
        "• <code>/natures</code> — Full natures cheatsheet\n"
        "• <code>/stats</code> — Meta stats &amp; top synced moves\n\n"
        "<b>3. Battles &amp; Group Tools</b>\n"
        "• <code>/tpin 10m</code> — Timed silent pin on a @Pokeveebot battle (1-20m)\n"
        "• <code>/unpin</code> — Unpin active battle anytime\n"
        "• <code>/answer</code> — Reply to a /guess silhouette to identify it\n"
        "• <code>/gstatus</code> &amp; <code>/fund</code> — Live 99/1 lottery &amp; event fund"
    )


@dp.message(Command("broadcast"))
async def cmd_broadcast(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        await message.answer("Owner only.")
        return
    parts = (message.text or "").split(maxsplit=1)
    text = parts[1].strip() if len(parts) >= 2 else (message.reply_to_message.text or message.reply_to_message.caption if message.reply_to_message else "")
    if not text:
        await message.answer("Usage: <code>/broadcast Your announcement</code> (or reply to a message with <code>/broadcast</code>)")
        return

    with db._conn() as conn:
        user_ids = [int(r[0]) for r in conn.execute("SELECT DISTINCT user_id FROM bot_users").fetchall()]
        chat_ids = [int(r[0]) for r in conn.execute("SELECT DISTINCT chat_id FROM bot_chats").fetchall()]

    sent_ids: set[int] = set()
    targets: list[int] = []
    for cid in user_ids + chat_ids:
        if cid not in sent_ids:
            sent_ids.add(cid)
            targets.append(cid)

    if not targets:
        await message.answer("No registered users or groups found to broadcast to.")
        return

    sent = 0
    failed = 0
    for cid in targets:
        try:
            await bot.send_message(chat_id=cid, text=text)
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)

    await message.answer(
        f"<b>Broadcast Complete</b>\n"
        f"• Unique Targets: <b>{len(targets)}</b>\n"
        f"• Sent: <b>{sent}</b>\n"
        f"• Failed/Blocked: <b>{failed}</b>"
    )
    await send_log(bot, f"Broadcast sent to {sent}/{len(targets)} unique users/groups.")


@dp.message(Command("restart"))
async def cmd_restart(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        await message.answer("Owner only.")
        return
    await message.answer("Restarting Pokévee Dex... Back online in a few seconds.")
    await send_log(bot, f"Bot restart triggered by owner (<code>{message.from_user.id}</code>).")
    import os
    await bot.session.close()
    os._exit(0)


@dp.message(Command("botstats"))
async def cmd_botstats(message: Message) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        await message.answer("Owner only.")
        return
    st = db.get_bot_stats()
    await message.answer(
        f"<b>Pokevee Dex (@{html.escape(settings.bot_username)}) — Bot Analytics</b>\n\n"
        f"• Registered Users: <b>{st['total_users']:,}</b> (+{st['new_today']} today)\n"
        f"• Groups Added: <b>{st['total_chats']:,}</b>\n"
        f"• Cached Pokemon: <b>{st['total_pokemon']:,}</b>\n"
        f"• Synced Battles: <b>{st['total_battles']:,}</b>\n"
        f"• Synced Moves: <b>{st['total_moves']:,}</b>\n"
        f"• Cached /answer Photos: <b>{st['cached_answers']:,}</b>\n"
        f"• Total Lotteries: <b>{st['total_lotteries']:,}</b>\n"
        f"• Event Fund (1%): <b>{st['fund_balance']:,}</b>"
    )


@dp.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    if message.chat.type != ChatType.PRIVATE:
        return
    cached_mons = len(db.get_all_pokemon())
    with db._conn() as conn:
        battles = int(conn.execute("SELECT COUNT(*) FROM battle_logs").fetchone()[0])
        moves = int(conn.execute("SELECT COUNT(*) FROM synced_moves").fetchone()[0])
        top_moves = conn.execute(
            "SELECT name, move_type, seen_count FROM synced_moves ORDER BY seen_count DESC LIMIT 5"
        ).fetchall()
    lines = [
        "<b>Pokevee Dex Meta Stats</b>",
        f"• Cached Pokemon: <b>{cached_mons}</b>",
        f"• Synced Battles: <b>{battles}</b>",
        f"• Synced Moves: <b>{moves}</b>",
    ]
    if top_moves:
        lines.append("\n<b>Top Synced Moves:</b>")
        for m in top_moves:
            lines.append(f"• {html.escape(m['name'])} [{html.escape(m['move_type'])}] — {m['seen_count']}x")
    await message.answer("\n".join(lines))


_NATURE_INFO: dict[str, tuple[str, str, str]] = {
    "lonely": ("+10% Atk", "-10% Def", "Mixed physical attackers that don't mind lower Defense."),
    "adamant": ("+10% Atk", "-10% SpA", "Best for physical attackers that don't use special moves."),
    "naughty": ("+10% Atk", "-10% SpD", "Physical/mixed attackers avoiding SpA drops."),
    "brave": ("+10% Atk", "-10% Spe", "Slow Trick Room physical breakers."),
    "bold": ("+10% Def", "-10% Atk", "Physical walls that rely on special attacks or status."),
    "impish": ("+10% Def", "-10% SpA", "Physical tanks using physical moves."),
    "lax": ("+10% Def", "-10% SpD", "Rare; favors Defense over Special Defense."),
    "relaxed": ("+10% Def", "-10% Spe", "Slow physical walls / Trick Room tanks."),
    "modest": ("+10% SpA", "-10% Atk", "Best for special attackers that don't need max Speed."),
    "mild": ("+10% SpA", "-10% Def", "Mixed special attackers."),
    "rash": ("+10% SpA", "-10% SpD", "Mixed special breakers."),
    "quiet": ("+10% SpA", "-10% Spe", "Slow Trick Room special attackers."),
    "calm": ("+10% SpD", "-10% Atk", "Special walls using special attacks or status."),
    "gentle": ("+10% SpD", "-10% Def", "Rare; favors Special Defense over Defense."),
    "careful": ("+10% SpD", "-10% SpA", "Special tanks using physical moves."),
    "sassy": ("+10% SpD", "-10% Spe", "Slow special walls / Trick Room tanks."),
    "timid": ("+10% Spe", "-10% Atk", "Best for fast special sweepers."),
    "hasty": ("+10% Spe", "-10% Def", "Fast mixed attackers avoiding Attack/SpA drops."),
    "jolly": ("+10% Spe", "-10% SpA", "Best for fast physical sweepers."),
    "naive": ("+10% Spe", "-10% SpD", "Fast mixed attackers keeping both offenses."),
    "hardy": ("Neutral", "None", "No stat changes."),
    "docile": ("Neutral", "None", "No stat changes."),
    "serious": ("Neutral", "None", "No stat changes."),
    "bashful": ("Neutral", "None", "No stat changes."),
    "quirky": ("Neutral", "None", "No stat changes."),
}


@dp.message(Command("natures", "nature"))
async def cmd_natures(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) == 2 and parts[1].strip():
        q = parts[1].strip().lower()
        info = _NATURE_INFO.get(q)
        if info:
            inc, dec, role = info
            await message.answer(
                f"<b>{q.title()} Nature</b> · <b>{inc}</b> / <b>{dec}</b>\n"
                f"<i>{role}</i>"
            )
            return
        await message.answer(f"Nature <b>{html.escape(parts[1].strip())}</b> not found.\n\n" + NATURES_CHEATSHEET)
        return
    await message.answer(NATURES_CHEATSHEET)


_cached_gemini_model: str | None = "gemini-3-flash-preview"


@dp.message(Command("resetanswers"))
async def cmd_resetanswers(message: Message) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        return
    with db._conn() as conn:
        cur = conn.execute("DELETE FROM bot_settings WHERE key LIKE ?", ("img_ans:%",))
        conn.commit()
    await message.answer(f"Cleared <b>{cur.rowcount}</b> cached /answer entries.")


@dp.message(Command("answers"))
async def cmd_answers(message: Message) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        await message.answer("Admins only.")
        return
    with db._conn() as conn:
        rows = conn.execute(
            "SELECT key, value, updated_at FROM bot_settings WHERE key LIKE ? ORDER BY updated_at DESC LIMIT 30",
            ("img_ans:%",),
        ).fetchall()
    from pathlib import Path
    pre_count = 0
    gc_path = Path(__file__).resolve().parent.parent / "data" / "guess_cache.json"
    if gc_path.exists():
        try:
            pre_count = len(json.loads(gc_path.read_text(encoding="utf-8")))
        except Exception:
            pre_count = 0
    if not rows and not pre_count:
        await message.answer("No cached /answer entries yet.")
        return
    lines = [
        f"<b>Saved /answer Cache</b>",
        f"• Pre-loaded /guess hashes: <b>{pre_count}</b>",
        f"• Live DB entries shown: <b>{len(rows)}</b>\n",
    ]
    for idx, r in enumerate(rows, 1):
        lines.append(f"<b>{idx}.</b> <code>{html.escape(r['value'])}</code>")
    if rows:
        lines.append("\nEdit any entry by ID: <code>/setanswer 1 Trubbish</code>")
    await message.answer("\n".join(lines))


@dp.message(Command("removeanswer"))
async def cmd_removeanswer(message: Message) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        await message.answer("Admins only.")
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().isdigit():
        await message.answer("Usage: <code>/removeanswer 1</code> (use <code>/answers</code> to see IDs)")
        return
    idx = int(parts[1].strip())
    with db._conn() as conn:
        rows = conn.execute(
            "SELECT key, value FROM bot_settings WHERE key LIKE ? ORDER BY updated_at DESC LIMIT 30",
            ("img_ans:%",),
        ).fetchall()
        if idx < 1 or idx > len(rows):
            await message.answer(f"Invalid ID. Choose between 1 and {len(rows)} from <code>/answers</code>.")
            return
        target_key = rows[idx - 1]["key"]
        target_val = rows[idx - 1]["value"]
        conn.execute("DELETE FROM bot_settings WHERE key = ?", (target_key,))
        conn.commit()
    await message.answer(f"Removed cached answer #{idx}: <b>{html.escape(target_val)}</b>")


@dp.message(Command("setanswer"))
async def cmd_setanswer(message: Message) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        await message.answer("Admins only.")
        return
    reply = message.reply_to_message
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer(
            "Usage:\n"
            "• <code>/setanswer Trubbish</code> (reply to photo or fix latest)\n"
            "• <code>/setanswer 1 Trubbish</code> (edit by ID from <code>/answers</code>)"
        )
        return

    cache_key: str | None = None
    name: str
    if len(parts) >= 3 and parts[1].isdigit():
        idx = int(parts[1])
        name = parts[2].strip().title()
        with db._conn() as conn:
            rows = conn.execute(
                "SELECT key FROM bot_settings WHERE key LIKE ? ORDER BY updated_at DESC LIMIT 30",
                ("img_ans:%",),
            ).fetchall()
        if idx < 1 or idx > len(rows):
            await message.answer(f"Invalid ID. Choose between 1 and {len(rows)} from <code>/answers</code>.")
            return
        cache_key = rows[idx - 1]["key"]
    else:
        name = " ".join(parts[1:]).strip().title()
        if reply and reply.photo:
            cache_key = f"img_ans:{reply.photo[-1].file_unique_id}"
        else:
            cache_key = db.get_setting(f"last_img_key:{message.chat.id}")
            if not cache_key:
                await message.answer("No recent /answer photo found in this chat. Use <code>/answers</code> and <code>/setanswer &lt;id&gt; &lt;name&gt;</code>.")
                return
    db.set_setting(cache_key, name)
    await message.answer(f"Saved! Updated cached answer to: <b>{html.escape(name)}</b>")


def identify_with_bedrock(img_bytes: bytes) -> str | None:
    if not (settings.aws_access_key_id and settings.aws_secret_access_key):
        return None
    try:
        import boto3

        client = boto3.client(
            "bedrock-runtime",
            region_name=settings.aws_region,
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
        )
        resp = client.converse(
            modelId=settings.bedrock_model_id,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "text": (
                                "This is a 'Who's That Pokemon?' image. Ignore the red/blue background, "
                                "question mark, and Pokemon logo on the right. Look ONLY at the solid black "
                                "silhouette of the Pokemon on the left side. Carefully examine its ear "
                                "shape, head tuft/crest, body proportions, limbs, wings, tail, and pose, and "
                                "match it to official Pokemon artwork (Gens 1-9, including Paradox/regional forms). "
                                "Reply with ONLY the exact Pokemon name (no explanation, no punctuation)."
                            )
                        },
                        {"image": {"format": "jpeg", "source": {"bytes": img_bytes}}},
                    ],
                }
            ],
            inferenceConfig={"temperature": 0.0, "maxTokens": 32},
        )
        parts = resp.get("output", {}).get("message", {}).get("content", [])
        if parts and "text" in parts[0]:
            return parts[0]["text"].strip()
    except Exception as exc:
        logging.warning("Bedrock fallback error: %s", exc)
    return None


@dp.message(Command("answer"))
async def cmd_answer(message: Message, bot: Bot) -> None:
    global _cached_gemini_model
    if not settings.gemini_api_key:
        await message.answer("GEMINI_API_KEY is not configured yet. Add it in Render Environment to enable /answer.")
        return
    reply = message.reply_to_message
    if not reply or not reply.photo:
        await message.answer("Reply to a Pokemon photo with <code>/answer</code>.")
        return

    import base64
    import httpx

    try:
        photo = reply.photo[-1]
        force_fresh = "fresh" in (message.text or "").lower()
        cache_key = f"img_ans:{photo.file_unique_id}"
        if not force_fresh:
            msg_cache = db.get_setting(f"msg_ans:{message.chat.id}:{reply.message_id}")
            if msg_cache:
                db.set_setting(cache_key, msg_cache)
                await message.answer(f"Pokemon: <b>{html.escape(msg_cache)}</b>")
                return
            cached = db.get_setting(cache_key)
            if cached:
                await message.answer(f"Pokemon: <b>{html.escape(cached)}</b>")
                return

        tg_file = await bot.get_file(photo.file_id)
        buf = await bot.download_file(tg_file.file_path)
        img_bytes = buf.read()
        sil_hash = None
        b64_img = base64.b64encode(img_bytes).decode("ascii")

        payload = {
            "contents": [
                {
                    "parts": [
                        {
                            "text": (
                                "This is a 'Who's That Pokemon?' image. Ignore the red/blue background, "
                                "question mark, and Pokemon logo on the right. Look ONLY at the black "
                                "silhouette of the Pokemon on the left side. Carefully examine its ear "
                                "shape, head tuft/crest, body proportions, limbs, wings, and tail, and "
                                "compare against official Pokemon artwork (Gens 1-9). "
                                "Reply with ONLY the exact Pokemon name (no explanation, no punctuation)."
                            )
                        },
                        {
                            "inline_data": {
                                "mime_type": "image/jpeg",
                                "data": b64_img,
                            }
                        },
                    ]
                }
            ],
            "generationConfig": {"temperature": 0, "thinkingConfig": {"thinkingBudget": 0}},
        }
        models_to_try = ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"]
        data = None
        last_err = ""
        async with httpx.AsyncClient(timeout=30.0) as client:
            if _cached_gemini_model:
                models_to_try = [_cached_gemini_model]
            else:
                try:
                    list_resp = await client.get(
                        f"https://generativelanguage.googleapis.com/v1beta/models?key={settings.gemini_api_key}"
                    )
                    if list_resp.status_code == 200:
                        available = set()
                        for m in list_resp.json().get("models", []):
                            methods = m.get("supportedGenerationMethods", [])
                            mname = m.get("name", "").replace("models/", "")
                            if "generateContent" in methods and "gemini" in mname and "embedding" not in mname:
                                available.add(mname)
                        if available:
                            preferred = [
                                "gemini-2.5-flash",
                                "gemini-2.5-pro",
                                "gemini-2.0-flash",
                                "gemini-2.5-flash-lite",
                            ]
                            ordered = [m for m in preferred if m in available]
                            for m in sorted(available):
                                if m not in ordered and "flash" in m and "tts" not in m and "image" not in m:
                                    ordered.append(m)
                            if ordered:
                                models_to_try = ordered[:5]
                except Exception:
                    pass

            for model in models_to_try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={settings.gemini_api_key}"
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    _cached_gemini_model = model
                    data = resp.json()
                    break
                last_err = f"{model}: HTTP {resp.status_code} — {resp.text[:180]}"
        if data is None:
            logging.warning("Gemini failed (%s); switching to Amazon Bedrock fallback.", last_err)
            bedrock_name = await asyncio.to_thread(identify_with_bedrock, img_bytes)
            if bedrock_name:
                db.set_setting(cache_key, bedrock_name)
                db.set_setting(f"last_img_key:{message.chat.id}", cache_key)
                await message.answer(f"Pokemon: <b>{html.escape(bedrock_name)}</b>")
                return
            await message.answer("Vision service is temporarily busy. Please try again in a moment.")
            return
        name = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
            .strip()
        )
        if not name:
            await message.answer("Could not identify the Pokemon from that image.")
            return
        db.set_setting(cache_key, name)
        db.set_setting(f"last_img_key:{message.chat.id}", cache_key)
        if sil_hash:
            try:
                raw_sil = db.get_setting("silhouette_cache")
                sil_map = json.loads(raw_sil) if raw_sil else {}
                if not isinstance(sil_map, dict):
                    sil_map = {}
                sil_map[sil_hash] = name
                db.set_setting("silhouette_cache", json.dumps(sil_map, ensure_ascii=False))
            except Exception as exc:
                logging.debug("Silhouette save skipped: %s", exc)
        await message.answer(f"Pokemon: <b>{html.escape(name)}</b>")
    except Exception as exc:
        logging.warning("/answer error: %s: %s", type(exc).__name__, exc)
        detail = str(exc).strip() or type(exc).__name__
        await message.answer(f"Could not analyze photo: {html.escape(detail)}")


@dp.message(Command("rankings"))
async def cmd_rankings(message: Message) -> None:
    is_group = message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP)
    rows = db.get_battle_rankings(chat_id=message.chat.id if is_group else None, limit=10)
    if not rows:
        await message.answer("No battles synced yet! Promote a Bot Admin and use <code>/sync</code>.")
        return
    title = "Group Battle Rankings" if is_group else "Global Battle Rankings"
    lines = [f"🏆 <b>{title}</b>\n"]
    for i, r in enumerate(rows, 1):
        total = r["wins"] + r["losses"]
        wr = round((r["wins"] / total) * 100) if total else 0
        lines.append(
            f"{i}. <b>{html.escape(r['player'])}</b> — {r['wins']}W / {r['losses']}L ({wr}%) · {r['prize']} 💵"
        )
    await message.answer("\n".join(lines))


@dp.message(Command("gstatus"))
async def cmd_gstatus(message: Message) -> None:
    try:
        g = db.get_active_giveaway(message.chat.id)
        if not g:
            await message.answer("No active token giveaway in this chat right now.")
            return
        summary = db.get_ticket_summary(g["id"], prize_pct=99)
        if summary and summary["sold"] > 0:
            total = summary["total_tickets"]
            sold = summary["sold"]
            filled = round((sold / total) * 10) if total else 0
            bar = "█" * filled + "░" * (10 - filled)
            text = (
                f"<b>Lottery #{g['id']} Status</b>\n"
                f"<code>[{bar}]</code> <b>{sold} / {total} Sold</b>\n\n"
                f"• Ticket Price: <b>{summary['price_each']:,}</b>\n"
                f"• Collected: <b>{summary['collected']:,}</b>\n"
                f"• Prize Pool (99%): <b>{summary['prize_pool']:,}</b> (50/30/20%)\n"
                f"• Event Fund (1%): <b>{summary['fund_cut']:,}</b>\n"
                f"• Remaining: <b>{summary['remaining']}</b>"
            )
            await message.answer(text)
            return
        await message.answer(render_giveaway_card(g), reply_markup=giveaway_keyboard(g["id"]))
    except Exception as exc:
        logging.warning("cmd_gstatus error: %s", exc)
        await message.answer(f"Could not load lottery status: <code>{html.escape(str(exc))}</code>")


# ---- Owner-Only Commands (Logs, Backup, Admins, Export) ----
@dp.message(Command("setlogs"))
async def cmd_setlogs(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        return
    target = parse_chat_id_arg(message)
    db.set_setting("logs_chat_id", str(target))
    await message.answer(f"✅ Auto logs group set to <code>{target}</code>.")
    await send_log(bot, "Auto logging is now enabled for this group!")


@dp.message(Command("clearlogs"))
async def cmd_clearlogs(message: Message) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        return
    db.delete_setting("logs_chat_id")
    await message.answer("🗑️ Auto logs group cleared.")


@dp.message(Command("setbackup"))
async def cmd_setbackup(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        return
    target = parse_chat_id_arg(message)
    db.set_setting("backup_chat_id", str(target))
    await message.answer(
        f"✅ Daily auto-backup group set to <code>{target}</code> "
        f"(runs daily at <b>{settings.backup_hour:02d}:{settings.backup_minute:02d}</b> {settings.timezone})."
    )
    await send_log(bot, f"Daily backup group set to <code>{target}</code>.")


@dp.message(Command("clearbackup"))
async def cmd_clearbackup(message: Message) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        return
    db.delete_setting("backup_chat_id")
    await message.answer("🗑️ Daily auto-backup group cleared.")


@dp.message(Command("backupnow"))
async def cmd_backupnow(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        return
    ok, note = await run_backup_to_group(bot, reason="Manual Backup")
    await message.answer(f"{'✅' if ok else '⚠️'} {note}")


@dp.message(Command("addadmin"))
async def cmd_addadmin(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        return
    target_id = extract_target_user_id(message)
    if not target_id:
        await message.answer("Usage: Reply to a user with <code>/addadmin</code> or pass <code>/addadmin USER_ID</code>.")
        return
    db.add_admin(target_id, message.from_user.id)
    await message.answer(f"✅ User <code>{target_id}</code> promoted to <b>Bot Admin</b>.")
    await send_log(bot, f"Bot Admin added: <code>{target_id}</code>")


@dp.message(Command("removeadmin"))
async def cmd_removeadmin(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        return
    target_id = extract_target_user_id(message)
    if not target_id:
        await message.answer("Usage: Reply to a user with <code>/removeadmin</code> or pass <code>/removeadmin USER_ID</code>.")
        return
    removed = db.remove_admin(target_id)
    msg = f"🗑️ Removed <code>{target_id}</code> from Bot Admins." if removed else f"User <code>{target_id}</code> is not a Bot Admin."
    await message.answer(msg)
    if removed:
        await send_log(bot, f"Bot Admin removed: <code>{target_id}</code>")


@dp.message(Command("admins"))
async def cmd_admins(message: Message) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        return
    admins = db.list_admins()
    if not admins:
        await message.answer("No promoted Bot Admins yet. Only you (Owner) have access.")
        return
    lines = ["🛡️ <b>Promoted Bot Admins</b>\n"]
    for a in admins:
        lines.append(f"• <code>{a['user_id']}</code>")
    await message.answer("\n".join(lines))


@dp.message(Command("export"))
async def cmd_export(message: Message) -> None:
    if not message.from_user or not db.is_owner(message.from_user.id):
        return
    json_path, csv_path, db_path = db.export_all_to_files()
    await message.answer_document(FSInputFile(str(json_path)), caption="📦 Pokévee Dex JSON backup")
    await message.answer_document(FSInputFile(str(csv_path)), caption="📊 Battle logs CSV export")
    if db_path:
        await message.answer_document(FSInputFile(str(db_path)), caption="🗄️ SQLite DB backup")


# ---- Giveaway Commands (Owner + Promoted Bot Admins) ----
@dp.message(Command("giveaway"))
async def cmd_giveaway(message: Message, bot: Bot) -> None:
    if not message.from_user:
        return
    if not db.is_bot_admin(message.from_user.id):
        await message.answer("Admins only. Use <code>/gstatus</code> to check the active lottery.")
        return
    parts = (message.text or "").split()[1:]
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        await message.answer(
            "Usage: <code>/giveaway &lt;tickets&gt; &lt;price_each&gt;</code>\n"
            "Example: <code>/giveaway 100 100</code>\n"
            "Then reply to a player with <code>/sell 5</code> after verifying deposit."
        )
        return
    tokens, pokedollars_each = int(parts[0]), int(parts[1])
    if tokens <= 0 or pokedollars_each <= 0:
        await message.answer("Both tickets and price per ticket must be positive numbers.")
        return
    try:
        g = db.create_giveaway(message.chat.id, message.from_user.id, tokens, pokedollars_each)
    except Exception as exc:
        logging.warning("create_giveaway error: %s", exc)
        await message.answer(f"Could not start lottery: <code>{html.escape(str(exc))}</code>")
        await send_log(bot, f"Giveaway creation failed in <code>{message.chat.id}</code>: {html.escape(str(exc))}")
        return
    await message.answer(
        f"<b>Lottery #{g['id']} Started!</b>\n"
        f"• Total Tickets: <b>{tokens:,}</b> @ <b>{pokedollars_each:,}</b> each\n"
        f"• Split: <b>99% Prize Pool</b> (50/30/20%) · <b>1% Event Fund</b>\n\n"
        "Assign tickets after verifying PD deposit:\n"
        "Reply to player: <code>/sell 5</code> or <code>/sell &lt;user_id&gt; 5</code>"
    )
    await send_log(bot, f"Lottery #{g['id']} started in <code>{message.chat.id}</code>: {tokens:,} tickets @ {pokedollars_each:,} each.")


@dp.message(Command("settokens"))
async def cmd_settokens(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().isdigit():
        await message.answer("Usage: <code>/settokens 150</code>")
        return
    g = db.get_active_giveaway(message.chat.id)
    if not g:
        await message.answer("No active giveaway in this chat. Start one with <code>/giveaway 100 100</code>.")
        return
    updated = db.update_giveaway_tokens(g["id"], int(parts[1].strip()))
    await message.answer("✅ Updated tokens!\n\n" + render_giveaway_card(updated), reply_markup=giveaway_keyboard(updated["id"]))
    await send_log(bot, f"Giveaway #{updated['id']} tokens set to {updated['total_tokens']:,}.")


@dp.message(Command("addtokens"))
async def cmd_addtokens(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Usage: <code>/addtokens +50</code> or <code>/addtokens -20</code>")
        return
    raw = parts[1].strip().replace("+", "")
    if not raw.lstrip("-").isdigit():
        await message.answer("Please pass a whole number like <code>+50</code> or <code>-20</code>.")
        return
    g = db.get_active_giveaway(message.chat.id)
    if not g:
        await message.answer("No active giveaway in this chat.")
        return
    delta = int(raw)
    updated = db.update_giveaway_tokens(g["id"], g["total_tokens"] + delta)
    await message.answer(
        f"✅ Adjusted tokens by <b>{delta:+}</b>!\n\n" + render_giveaway_card(updated),
        reply_markup=giveaway_keyboard(updated["id"]),
    )
    await send_log(bot, f"Giveaway #{updated['id']} tokens adjusted by {delta:+} (now {updated['total_tokens']:,}).")


@dp.message(Command("setprice"))
async def cmd_setprice(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().isdigit():
        await message.answer("Usage: <code>/setprice 150</code> (Pokedollars per token)")
        return
    g = db.get_active_giveaway(message.chat.id)
    if not g:
        await message.answer("No active giveaway in this chat.")
        return
    updated = db.update_giveaway_price(g["id"], int(parts[1].strip()))
    await message.answer("✅ Updated Pokedollar value per token!\n\n" + render_giveaway_card(updated), reply_markup=giveaway_keyboard(updated["id"]))
    await send_log(bot, f"Giveaway #{updated['id']} price set to {updated['pokedollars_each']:,} Pokedollars/token.")


@dp.message(Command("sell"))
async def cmd_sell(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        return
    g = db.get_active_giveaway(message.chat.id)
    if not g:
        await message.answer("No active lottery/giveaway. Start one with <code>/giveaway 100 100</code>.")
        return

    parts = (message.text or "").split()
    target_id: int | None = None
    target_name = "Player"
    target_username: str | None = None
    count: int | None = None

    if message.reply_to_message and message.reply_to_message.from_user and len(parts) == 2 and parts[1].isdigit():
        u = message.reply_to_message.from_user
        target_id = u.id
        target_name = u.full_name
        target_username = u.username
        count = int(parts[1])
    elif len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
        target_id = int(parts[1])
        target_name = f"User {target_id}"
        count = int(parts[2])
    else:
        await message.answer(
            "Usage:\n"
            "• Reply to player: <code>/sell 5</code>\n"
            "• Or by ID: <code>/sell 123456789 5</code>"
        )
        return

    if not count or count <= 0:
        await message.answer("Ticket count must be at least 1.")
        return

    tickets = db.assign_tickets(g["id"], target_id, target_username, target_name, count, message.from_user.id)
    if not tickets:
        summary = db.get_ticket_summary(g["id"], prize_pct=99)
        await message.answer(f"Not enough tickets remaining. Remaining: <b>{summary.get('remaining', 0)}</b>.")
        return

    summary = db.get_ticket_summary(g["id"], prize_pct=99)
    t_range = f"#{tickets[0]}" if len(tickets) == 1 else f"#{tickets[0]}–#{tickets[-1]}"
    await message.answer(
        f"✅ Assigned <b>{len(tickets)}</b> ticket(s) (<code>{t_range}</code>) to <b>{html.escape(target_name)}</b>.\n"
        f"• Sold: <b>{summary['sold']} / {summary['total_tickets']}</b>\n"
        f"• Collected: <b>{summary['collected']:,}</b>\n"
        f"• Prize Pool (99%): <b>{summary['prize_pool']:,}</b> · Event Fund (1%): <b>{summary['fund_cut']:,}</b>"
    )
    await send_log(
        bot,
        f"🎟️ Sold {len(tickets)} ticket(s) ({t_range}) to {html.escape(target_name)} "
        f"(<code>{target_id}</code>) by {html.escape(message.from_user.full_name)}.",
    )


@dp.message(Command("fund"))
async def cmd_fund(message: Message) -> None:
    bal = db.get_event_fund_balance()
    await message.answer(
        f"🏦 <b>Community Event / Mini-Game Fund</b>\n"
        f"Balance: <b>{bal:,}</b> (from 1% of completed lotteries)"
    )


@dp.message(Command("drawguide", "drawrules"))
async def cmd_drawguide(message: Message) -> None:
    await message.answer(
        "<b>Lottery Draw Guide &amp; Rules (Step-by-Step)</b>\n\n"
        "<b>Step 1 — Lottery Starts:</b>\n"
        "An Admin starts the lottery with <code>/giveaway &lt;tickets&gt; &lt;price&gt;</code> (e.g. <code>/giveaway 100 500</code>).\n\n"
        "<b>Step 2 — Deposit Rule (Auto-Verified):</b>\n"
        "Reply directly to the <b>Owner's message</b> with <code>/give &lt;amount&gt;</code> (exact multiple of ticket price).\n"
        "• <b>Do NOT edit</b> your <code>/give</code> message — edited messages are ignored for fairness.\n"
        "• Wait for <b>@Pokeveebot</b> to reply <i>\"Poke dollars sent\"</i> — tickets are assigned automatically (or by Admin via <code>/sell</code>).\n\n"
        "<b>Step 3 — Tickets Assigned:</b>\n"
        "You receive numbered tickets (e.g. <code>#1–#5</code>). <b>No ticket limit</b> per player!\n\n"
        "<b>Step 4 — Track Live Pool:</b>\n"
        "Use <code>/gstatus</code> anytime to see sold/remaining tickets and the live pool.\n\n"
        "<b>Step 5 — Draw Winners (99% / 1% Split):</b>\n"
        "An Admin runs <code>/draw</code>. 99% of collected PD goes to the Prize Pool and 1% goes to the Community Event Fund (<code>/fund</code>).\n"
        "3 different winners are picked (each ticket = 1 entry):\n"
        "• 1st Place: <b>50%</b> of Prize Pool\n"
        "• 2nd Place: <b>30%</b> of Prize Pool\n"
        "• 3rd Place: <b>20%</b> of Prize Pool\n\n"
        "<b>Step 6 — Payout:</b>\n"
        "Winning ticket numbers and amounts are announced publicly, and Admins pay the 3 winners directly."
    )


@dp.message(Command("draw"))
async def cmd_draw(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        return
    g = db.get_active_giveaway(message.chat.id)
    if not g:
        await message.answer("No active giveaway to draw.")
        return
    lottery_res = db.draw_lottery_winners(g["id"], prize_pct=99)
    if lottery_res:
        s = lottery_res["summary"]
        medals = ["1st", "2nd", "3rd"]
        lines = [
            f"<b>Lottery #{g['id']} Results</b>",
            f"Sold: <b>{s['sold']} / {s['total_tickets']}</b> · Collected: <b>{s['collected']:,}</b>",
            f"Prize Pool (99%): <b>{s['prize_pool']:,}</b> · Event Fund (1%): <b>{s['fund_cut']:,}</b>\n",
        ]
        for w in lottery_res["winners"]:
            label = f"@{w['username']}" if w["username"] else w["full_name"]
            rank_label = medals[w["rank"] - 1] if w["rank"] <= len(medals) else f"#{w['rank']}"
            lines.append(
                f"• <b>{rank_label}:</b> {html.escape(label)} (Ticket <code>#{w['ticket_no']}</code>) — "
                f"<b>{w['amount']:,}</b>"
            )
        msg = "\n".join(lines)
        draw_msg = await message.answer(f"Drawing winning tickets from {s['sold']} entries...")
        await asyncio.sleep(1.5)
        try:
            await draw_msg.edit_text("Shuffling ticket drum...")
            await asyncio.sleep(1.5)
            await draw_msg.edit_text(msg)
        except Exception:
            await message.answer(msg)
        await send_log(bot, msg)
        return
    await announce_draw(bot, message.chat.id, g["id"])


@dp.message(Command("cancelgiveaway"))
async def cmd_cancelgiveaway(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        return
    ok = db.cancel_giveaway(message.chat.id)
    await message.answer("🗑️ Active giveaway cancelled." if ok else "No active giveaway in this chat.")
    if ok:
        await send_log(bot, f"Giveaway cancelled in chat <code>{message.chat.id}</code>.")


async def announce_draw(bot: Bot, chat_id: int, giveaway_id: int) -> None:
    res = db.draw_giveaway_winners(giveaway_id, max_winners=3)
    if not res:
        await bot.send_message(chat_id=chat_id, text="This giveaway is already closed.")
        return
    if not res["winners"]:
        await bot.send_message(chat_id=chat_id, text="Giveaway closed — nobody joined!")
        return

    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = [
        f"🏆 <b>Giveaway Winners!</b>",
        f"Pool: <b>{res['total_tokens']:,} Tokens</b> ({res['total_pokedollars']:,} Pokedollars) · Entries: <b>{res['entries_count']}</b>\n",
    ]
    for w in res["winners"]:
        tag = f"@{html.escape(w['username'])}" if w["username"] else html.escape(w["full_name"])
        lines.append(f"{medals.get(w['rank'], '🎉')} <b>{tag}</b> — <b>{w['tokens']:,}</b> tokens ({w['Pokedollars']:,} Pokedollars)")
    text = "\n".join(lines)
    await bot.send_message(chat_id=chat_id, text=text)
    await send_log(bot, f"Giveaway #{giveaway_id} drawn in <code>{chat_id}</code> ({len(res['winners'])} winners).")


# ---- Bot-Admin-Only Commands (/sync, /synced, /pin, /end) ----
@dp.message(Command("sync"))
async def cmd_sync(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        return

    if message.reply_to_message and message.reply_to_message.text:
        text = message.reply_to_message.text
        parsed = parse_pokevee_message(text)
        db.log_pokevee_message(message.chat.id, message.reply_to_message.message_id, text, parsed.state)
        res = await apply_battle_state(bot, message.chat.id, message.reply_to_message.message_id, text)
        await message.answer(
            f"✅ Synced replied message · State: <b>{parsed.state}</b> · Action: <b>{res['action']}</b>"
        )
        return

    stats = await process_sync_batch(message.chat.id, only_today=True)
    summary = (
        f"🔄 <b>Today's @Pokeveebot Sync Complete</b>\n"
        f"• Messages processed: <b>{stats['messages']}</b>\n"
        f"• Moves updated: <b>{stats['moves']}</b>\n"
        f"• Battles started: <b>{stats['battles_started']}</b> | Ended: <b>{stats['battles_ended']}</b>"
    )
    await message.answer(summary)
    await send_log(bot, f"/sync run in <code>{message.chat.id}</code> ({stats['messages']} msgs, {stats['moves']} moves).")


@dp.message(Command("synced"))
async def cmd_synced(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        return
    stats = await process_sync_batch(message.chat.id, only_today=False)
    summary = (
        f"📚 <b>Full Group @Pokeveebot Sync Complete</b>\n"
        f"• Total messages synced: <b>{stats['messages']}</b>\n"
        f"• Moves updated: <b>{stats['moves']}</b>\n"
        f"• Battles started: <b>{stats['battles_started']}</b> | Ended: <b>{stats['battles_ended']}</b>"
    )
    await message.answer(summary)
    await send_log(bot, f"/synced run in <code>{message.chat.id}</code> ({stats['messages']} total msgs).")


def parse_tpin_minutes(text: str) -> int:
    parts = (text or "").split()
    if len(parts) >= 2:
        raw = parts[1].strip().lower().rstrip("m")
        if raw.isdigit():
            return max(1, min(20, int(raw)))
    return max(1, min(20, settings.pin_timeout_minutes or 20))


async def auto_unpin_after(bot: Bot, chat_id: int, message_id: int, minutes: int) -> None:
    await asyncio.sleep(minutes * 60)
    try:
        await bot.unpin_chat_message(chat_id=chat_id, message_id=message_id)
    except Exception as exc:
        logging.warning("Timed unpin error in %s: %s", chat_id, exc)
    active = db.get_active_pin(chat_id)
    if active and active["message_id"] == message_id:
        db.clear_active_pin(chat_id, message_id=active["message_id"])
    await send_log(bot, f"Auto-unpinned battle (msg <code>{message_id}</code>) in <code>{chat_id}</code> after {minutes}m.")


@dp.message(Command("tpin"))
async def cmd_tpin(message: Message, bot: Bot) -> None:
    if not message.from_user:
        return
    if not message.reply_to_message:
        await message.answer(
            "Reply to a started battle message with <code>/tpin</code> or <code>/tpin 5m</code> (1–20 minutes)."
        )
        return
    reply = message.reply_to_message
    sender_username = (reply.from_user.username or "").lower() if reply.from_user else ""
    if sender_username != settings.pokevee_bot_username.lower():
        await message.answer(
            f"<code>/tpin</code> only works on started battle messages from <b>@{html.escape(settings.pokevee_bot_username)}</b>."
        )
        return
    text = reply.text or reply.caption or ""
    parsed = parse_pokevee_message(text)
    if parsed.state == "challenge":
        await message.answer("Skipped: that's an unaccepted challenge lobby message, not a started battle.")
        return
    if parsed.state != "battle_start":
        await message.answer(
            f"<code>/tpin</code> only works on started <b>@{html.escape(settings.pokevee_bot_username)}</b> battle messages."
        )
        return
    minutes = parse_tpin_minutes(message.text or "")
    target_msg_id = reply.message_id
    try:
        await bot.pin_chat_message(
            chat_id=message.chat.id,
            message_id=target_msg_id,
            disable_notification=True,
        )
        db.set_active_pin(message.chat.id, target_msg_id)
        asyncio.create_task(auto_unpin_after(bot, message.chat.id, target_msg_id, minutes))
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="5m", callback_data=f"tpint:{target_msg_id}:5"),
                    InlineKeyboardButton(text="10m", callback_data=f"tpint:{target_msg_id}:10"),
                    InlineKeyboardButton(text="15m", callback_data=f"tpint:{target_msg_id}:15"),
                    InlineKeyboardButton(text="20m", callback_data=f"tpint:{target_msg_id}:20"),
                ],
                [InlineKeyboardButton(text="End & Unpin Battle", callback_data=f"unpin:{message.chat.id}")],
            ]
        )
        await message.answer(
            f"Battle message pinned silently for <b>{minutes} min</b> (auto-unpins automatically).",
            reply_markup=kb,
        )
        await send_log(
            bot,
            f"Battle /tpin ({minutes}m) in <code>{message.chat.id}</code> by {html.escape(message.from_user.full_name)}.",
        )
    except Exception as exc:
        await message.answer(f"Could not pin (make sure I have Pin Messages permission): {html.escape(str(exc))}")


@dp.callback_query(F.data.startswith("tpint:"))
async def cb_tpin_timer(callback: CallbackQuery, bot: Bot) -> None:
    if not callback.message:
        return
    parts = callback.data.split(":")
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        await callback.answer("Invalid timer.", show_alert=True)
        return
    target_msg_id = int(parts[1])
    minutes = max(1, min(20, int(parts[2])))
    chat_id = callback.message.chat.id
    active = db.get_active_pin(chat_id)
    if not active or active["message_id"] != target_msg_id:
        await callback.answer("This battle is no longer pinned.", show_alert=True)
        return
    db.set_active_pin(chat_id, target_msg_id)
    asyncio.create_task(auto_unpin_after(bot, chat_id, target_msg_id, minutes))
    await callback.answer(f"Timer updated to {minutes}m!")
    try:
        await callback.message.edit_text(
            f"Battle message pinned silently for <b>{minutes} min</b> (auto-unpins automatically).",
            reply_markup=callback.message.reply_markup,
        )
    except Exception:
        pass


@dp.message(Command("unpin"))
async def cmd_unpin(message: Message, bot: Bot) -> None:
    if not message.from_user:
        return
    if message.reply_to_message:
        target_id = message.reply_to_message.message_id
        try:
            await bot.unpin_chat_message(chat_id=message.chat.id, message_id=target_id)
        except Exception as exc:
            await message.answer(f"Could not unpin: <code>{html.escape(str(exc))}</code>")
            return
        db.clear_active_pin(message.chat.id, target_id)
        await message.answer("Replied battle message unpinned.")
        await send_log(
            bot,
            f"Battle unpinned (msg <code>{target_id}</code>) in <code>{message.chat.id}</code> "
            f"by {html.escape(message.from_user.full_name)}.",
        )
        return
    active = db.get_active_pin(message.chat.id)
    if not active:
        await message.answer("No active pinned battle found for this chat. Reply to a pinned battle with <code>/unpin</code> to unpin it directly.")
        return
    try:
        await bot.unpin_chat_message(chat_id=message.chat.id, message_id=active["message_id"])
    except Exception as exc:
        logging.warning("Unpin error: %s", exc)
    db.clear_active_pin(message.chat.id, active["message_id"])
    await message.answer("Active battle message unpinned.")
    await send_log(bot, f"Battle unpinned in <code>{message.chat.id}</code> by {html.escape(message.from_user.full_name)}.")


@dp.message(Command("end"))
async def cmd_end(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        return
    active = db.get_active_pin(message.chat.id)
    if not active:
        await message.answer("No active pinned battle found for this chat.")
        return
    try:
        await bot.unpin_chat_message(chat_id=message.chat.id, message_id=active["message_id"])
    except Exception as exc:
        logging.warning("Unpin error: %s", exc)
    db.clear_active_pin(message.chat.id)
    await message.answer("✅ Active battle message unpinned.")
    await send_log(bot, f"Active battle unpinned in <code>{message.chat.id}</code>.")


# ---- Backfill Export Upload (Bot Admins / Owner in DM) ----
@dp.message(F.document)
async def handle_export_upload(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        return
    doc = message.document
    if not doc or not (doc.file_name or "").lower().endswith(".json"):
        return
    file_info = await bot.get_file(doc.file_id)
    raw_bytes = await bot.download_file(file_info.file_path)
    try:
        data = json.loads(raw_bytes.read().decode("utf-8"))
    except Exception:
        await message.answer("Could not parse that JSON file.")
        return

    target_chat_id = message.chat.id
    messages = data.get("messages", [])
    imported = 0
    for m in messages:
        if m.get("type") != "message":
            continue
        sender = str(m.get("from", "")).lower()
        if settings.pokevee_bot_username.lower() not in sender and "pokevee" not in sender and "pokévee" not in sender:
            continue
        txt = m.get("text", "")
        if isinstance(txt, list):
            txt = "".join(x if isinstance(x, str) else x.get("text", "") for x in txt)
        if not txt.strip():
            continue
        mdate = str(m.get("date", ""))[:10] or None
        parsed = parse_pokevee_message(txt)
        db.log_pokevee_message(target_chat_id, m.get("id"), txt, parsed.state, msg_date=mdate)
        for mv in parsed.moves_seen:
            db.upsert_synced_move(mv["name"], mv["type"], mv["power"], mv["accuracy"])
        if parsed.state == "battle_end":
            db.log_battle_result(target_chat_id, parsed.winner or "Unknown", parsed.loser or "Unknown", parsed.prize, msg_date=mdate)
        imported += 1

    await message.answer(f"📥 Imported <b>{imported}</b> @Pokeveebot messages from <code>{html.escape(doc.file_name)}</code>!")
    await send_log(bot, f"📥 Imported {imported} messages from <code>{html.escape(doc.file_name)}</code>.")


# ---- Forwarded @Pokeveebot Messages (Bot Admins / Owner) ----
@dp.message(F.forward_origin, F.text)
async def handle_forwarded(message: Message, bot: Bot) -> None:
    if not message.from_user or not db.is_bot_admin(message.from_user.id):
        return
    text = message.text or ""
    parsed = parse_pokevee_message(text)
    db.log_pokevee_message(message.chat.id, message.message_id, text, parsed.state)
    res = await apply_battle_state(bot, message.chat.id, None, text)
    await message.answer(
        f"✅ Saved forwarded @Pokeveebot message · State: <b>{parsed.state}</b> · "
        f"Moves parsed: <b>{len(parsed.moves_seen)}</b> · Action: <b>{res['action']}</b>"
    )


# ---- Inline Search (@VeeStatBot <pokemon>) ----
@dp.inline_query()
async def handle_inline(query: InlineQuery) -> None:
    results = dex.search_prefix(query.query, limit=6)
    articles = []
    for mon in results:
        b_id = hashlib.md5(f"b:{mon['name']}".encode()).hexdigest()
        c_id = hashlib.md5(f"c:{mon['name']}".encode()).hexdigest()
        articles.append(
            InlineQueryResultArticle(
                id=b_id,
                title=f"{mon['name']} — EV Build & Stats",
                description=f"{'/'.join(mon['types'])} · {mon['ev_spread']} · {mon['nature']}",
                input_message_content=InputTextMessageContent(
                    message_text=render_build_card(mon), parse_mode=ParseMode.HTML
                ),
            )
        )
        articles.append(
            InlineQueryResultArticle(
                id=c_id,
                title=f"{mon['name']} — Counters & Weaknesses",
                description=f"See 4×/2× weaknesses & best counter move types for {mon['name']}",
                input_message_content=InputTextMessageContent(
                    message_text=render_counter_card(mon), parse_mode=ParseMode.HTML
                ),
            )
        )
    await query.answer(articles[:10], cache_time=60)


# ---- Callbacks ----
@dp.callback_query(F.data.startswith("gjoin:"))
async def cb_giveaway_join(callback: CallbackQuery) -> None:
    if not callback.from_user:
        return
    gid = int(callback.data.split(":", 1)[1])
    joined, count = db.join_giveaway(
        gid, callback.from_user.id, callback.from_user.username, callback.from_user.full_name
    )
    if count == 0:
        await callback.answer("This giveaway is closed.", show_alert=True)
        return
    if joined:
        await callback.answer(f"You're in! ({count} participants)", show_alert=True)
        g = db.get_giveaway_by_id(gid)
        if g and callback.message:
            try:
                await callback.message.edit_text(render_giveaway_card(g), reply_markup=giveaway_keyboard(gid))
            except Exception:
                pass
    else:
        await callback.answer("You already joined this giveaway!", show_alert=False)


@dp.callback_query(F.data.startswith("gdraw:"))
async def cb_giveaway_draw(callback: CallbackQuery, bot: Bot) -> None:
    if not callback.from_user or not db.is_bot_admin(callback.from_user.id):
        await callback.answer("Bot Admins only.", show_alert=True)
        return
    gid = int(callback.data.split(":", 1)[1])
    await callback.answer("Drawing winners...")
    await announce_draw(bot, callback.message.chat.id, gid)


@dp.callback_query(F.data.startswith("frm:"))
async def cb_forms(callback: CallbackQuery) -> None:
    base = callback.data.split(":", 1)[1]
    forms = get_available_forms(base)
    if not forms:
        await callback.answer("No alternate forms listed.", show_alert=True)
        return
    kb_rows = []
    for i in range(0, len(forms), 3):
        chunk = forms[i : i + 3]
        kb_rows.append(
            [InlineKeyboardButton(text=label, callback_data=f"bld:{slug}") for label, slug in chunk]
        )
    kb_rows.append([InlineKeyboardButton(text="Back", callback_data=f"bld:{base}")])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    try:
        if callback.message.photo:
            await callback.message.edit_caption(
                caption=f"<b>Select a form for {html.escape(base.title())}:</b>",
                reply_markup=kb,
            )
        else:
            await callback.message.edit_text(
                text=f"<b>Select a form for {html.escape(base.title())}:</b>",
                reply_markup=kb,
            )
    except Exception:
        await callback.message.answer(
            f"<b>Select a form for {html.escape(base.title())}:</b>",
            reply_markup=kb,
        )
    await callback.answer()


@dp.callback_query(F.data.startswith("fst:"))
async def cb_final_stats(callback: CallbackQuery) -> None:
    name = callback.data.split(":", 1)[1].replace("_", " ")
    mon = await dex.get_pokemon(name)
    if mon:
        await edit_pokemon_card(callback, mon, render_final_stats_card(mon), ev_buttons(mon["name"]))
    await callback.answer()


@dp.callback_query(F.data.startswith("evs:"))
async def cb_ev_builds(callback: CallbackQuery) -> None:
    name = callback.data.split(":", 1)[1].replace("_", " ")
    mon = await dex.get_pokemon(name)
    if mon:
        await edit_pokemon_card(callback, mon, render_ev_builds_card(mon), ev_buttons(mon["name"]))
    await callback.answer()


@dp.callback_query(F.data.startswith("ctr:"))
async def cb_counter(callback: CallbackQuery) -> None:
    name = callback.data.split(":", 1)[1].replace("_", " ")
    mon = await dex.get_pokemon(name)
    if mon:
        await edit_pokemon_card(callback, mon, render_counter_card(mon), counter_buttons(mon["name"]))
    await callback.answer()


@dp.callback_query(F.data.startswith("bld:"))
async def cb_build(callback: CallbackQuery) -> None:
    name = callback.data.split(":", 1)[1].replace("_", " ")
    mon = await dex.get_pokemon(name)
    if mon:
        await edit_pokemon_card(callback, mon, render_build_card(mon), build_buttons(mon["name"]))
    await callback.answer()


@dp.callback_query(F.data.startswith("spd:"))
async def cb_speed(callback: CallbackQuery) -> None:
    name = callback.data.split(":", 1)[1].replace("_", " ")
    mon = await dex.get_pokemon(name)
    if mon:
        await edit_pokemon_card(callback, mon, render_speed_card(mon), speed_buttons(mon["name"]))
    await callback.answer()


@dp.callback_query(F.data.startswith("unpin:"))
async def cb_unpin(callback: CallbackQuery, bot: Bot) -> None:
    if not callback.from_user or not db.is_bot_admin(callback.from_user.id):
        await callback.answer("Bot Admins only.", show_alert=True)
        return
    chat_id = int(callback.data.split(":", 1)[1])
    active = db.get_active_pin(chat_id)
    if active:
        try:
            await bot.unpin_chat_message(chat_id=chat_id, message_id=active["message_id"])
        except Exception:
            pass
        db.clear_active_pin(chat_id)
    await callback.answer("Battle unpinned!")
    await callback.message.answer("✅ Active battle message unpinned.")


async def pin_timeout_loop(bot: Bot) -> None:
    if settings.pin_timeout_minutes <= 0:
        return
    tz = ZoneInfo(settings.timezone)
    while True:
        await asyncio.sleep(60)
        now = datetime.now(tz)
        for pin in db.get_all_active_pins():
            try:
                pinned_dt = datetime.fromisoformat(pin["pinned_at"])
                if (now - pinned_dt).total_seconds() >= settings.pin_timeout_minutes * 60:
                    await bot.unpin_chat_message(chat_id=pin["chat_id"], message_id=pin["message_id"])
                    db.clear_active_pin(pin["chat_id"], message_id=pin["message_id"])
                    await send_log(bot, f"Auto-unpinned expired battle in <code>{pin['chat_id']}</code> (msg <code>{pin['message_id']}</code>).")
            except Exception as exc:
                logging.warning("Auto-unpin error: %s", exc)


async def daily_backup_loop(bot: Bot) -> None:
    tz = ZoneInfo(settings.timezone)
    while True:
        await asyncio.sleep(60)
        now = datetime.now(tz)
        today = now.strftime("%Y-%m-%d")
        if db.get_backup_chat_id() is None:
            continue
        if db.get_setting("last_backup_date") == today:
            continue
        if (now.hour, now.minute) >= (settings.backup_hour, settings.backup_minute):
            await run_backup_to_group(bot, reason="Daily Auto Backup")


async def main() -> None:
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    asyncio.create_task(pin_timeout_loop(bot))
    asyncio.create_task(daily_backup_loop(bot))

    from app.listener import start_readonly_listener

    async def _on_live_battle(chat_id: int, msg_id: int, text: str) -> dict:
        return await apply_battle_state(bot, chat_id, msg_id, text)

    async def _on_guess_photo(chat_id: int, msg_id: int, img_bytes: bytes, file_uid: str) -> None:
        global _cached_gemini_model
        if not settings.gemini_api_key:
            return
        cache_key = f"img_ans:{file_uid}"
        cached = db.get_setting(cache_key)
        if cached:
            db.set_setting(f"last_img_key:{chat_id}", cache_key)
            await bot.send_message(chat_id=chat_id, text=f"Pokemon: <b>{html.escape(cached)}</b>", reply_to_message_id=msg_id)
            return

        import base64
        import httpx

        try:
            b64_img = base64.b64encode(img_bytes).decode("ascii")
            payload = {
                "contents": [
                    {
                        "parts": [
                            {
                                "text": (
                                    "This is a 'Who's That Pokemon?' image. Ignore the red/blue background, "
                                    "question mark, and Pokemon logo on the right. Look ONLY at the black "
                                    "silhouette of the Pokemon on the left side. Carefully examine its ear "
                                    "shape, head tuft/crest, body proportions, limbs, wings, and tail, and "
                                    "compare against official Pokemon artwork (Gens 1-9). "
                                    "Reply with ONLY the exact Pokemon name (no explanation, no punctuation)."
                                )
                            },
                            {"inline_data": {"mime_type": "image/jpeg", "data": b64_img}},
                        ]
                    }
                ],
                "generationConfig": {"temperature": 0, "thinkingConfig": {"thinkingBudget": 0}},
            }
            models_to_try = [_cached_gemini_model] if _cached_gemini_model else ["gemini-3-flash-preview", "gemini-2.5-flash", "gemini-2.0-flash"]
            data = None
            async with httpx.AsyncClient(timeout=30.0) as client:
                for model in models_to_try:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={settings.gemini_api_key}"
                    resp = await client.post(url, json=payload)
                    if resp.status_code == 200:
                        _cached_gemini_model = model
                        data = resp.json()
                        break
            if not data:
                return
            name = (
                data.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
                .strip()
            )
            if name:
                db.set_setting(cache_key, name)
                db.set_setting(f"last_img_key:{chat_id}", cache_key)
                await bot.send_message(chat_id=chat_id, text=f"Pokemon: <b>{html.escape(name)}</b>", reply_to_message_id=msg_id)
        except Exception as exc:
            logging.warning("Auto /guess error: %s", exc)

    async def _on_pd_received(
        chat_id: int, user_id: int, username: str | None, full_name: str, amount: int
    ) -> None:
        try:
            g = db.get_active_giveaway(chat_id)
            if not g:
                return
            price = int(g.get("pokedollars_each") or g.get("pearls_each") or 0)
            if price <= 0:
                return
            count = amount // price
            if count <= 0:
                await bot.send_message(
                    chat_id=chat_id,
                    text=(
                        f"Received <b>{amount:,} PD</b> from <b>{html.escape(full_name)}</b>, "
                        f"but minimum ticket price is <b>{price:,} PD</b>."
                    ),
                )
                return
            tickets = db.assign_tickets(g["id"], user_id, username, full_name, count, settings.owner_telegram_id)
            if not tickets:
                summary = db.get_ticket_summary(g["id"], prize_pct=99)
                await bot.send_message(
                    chat_id=chat_id,
                    text=(
                        f"Received <b>{amount:,} PD</b> from <b>{html.escape(full_name)}</b>, "
                        f"but not enough tickets remain (remaining: <b>{summary.get('remaining', 0)}</b>)."
                    ),
                )
                return
            summary = db.get_ticket_summary(g["id"], prize_pct=99)
            t_range = f"#{tickets[0]}" if len(tickets) == 1 else f"#{tickets[0]}–#{tickets[-1]}"
            await bot.send_message(
                chat_id=chat_id,
                text=(
                    f"Verified <b>{amount:,} PD</b> deposit!\n"
                    f"Assigned <b>{len(tickets)}</b> ticket(s) (<code>{t_range}</code>) to <b>{html.escape(full_name)}</b>.\n"
                    f"• Sold: <b>{summary['sold']} / {summary['total_tickets']}</b> · "
                    f"Prize Pool (99%): <b>{summary['prize_pool']:,}</b> · Event Fund (1%): <b>{summary['fund_cut']:,}</b>"
                ),
            )
            await send_log(
                bot,
                f"Auto-sold {len(tickets)} ticket(s) ({t_range}) to {html.escape(full_name)} "
                f"(<code>{user_id}</code>) for {amount:,} PD in <code>{chat_id}</code>.",
            )
        except Exception as exc:
            logging.warning("Auto PD ticket assignment error: %s", exc)

    async def _on_guess_match(chat_id: int, msg_id: int, name: str) -> None:
        db.set_setting(f"msg_ans:{chat_id}:{msg_id}", name)

    raw_learned = db.get_setting("learned_guess_cache")
    try:
        learned_map = json.loads(raw_learned) if raw_learned else {}
        if not isinstance(learned_map, dict):
            learned_map = {}
    except Exception:
        learned_map = {}

    async def _on_guess_learn(img_hash: str, name: str) -> None:
        learned_map[img_hash] = name
        db.set_setting("learned_guess_cache", json.dumps(learned_map, ensure_ascii=False))

    asyncio.create_task(
        start_readonly_listener(
            _on_live_battle,
            on_pd_received=_on_pd_received,
            on_guess_match=_on_guess_match,
            learned_guess_cache=learned_map,
            on_guess_learn=_on_guess_learn,
        )
    )

    if settings.webhook_url:
        from aiohttp import web
        from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

        safe_secret = hashlib.sha256(settings.webhook_secret.encode("utf-8")).hexdigest()[:32]
        webhook_path = f"/webhook/{safe_secret}"
        full_webhook_url = f"{settings.webhook_url.rstrip('/')}{webhook_path}"

        async def health(_request: web.Request) -> web.Response:
            return web.json_response({"ok": True, "bot": settings.bot_username})

        async def on_startup(app: web.Application) -> None:
            await bot.set_webhook(full_webhook_url, secret_token=safe_secret)
            logging.info("Webhook set to %s", full_webhook_url)

        async def on_shutdown(app: web.Application) -> None:
            await bot.session.close()

        app = web.Application()
        app.router.add_get("/", health)
        app.router.add_get("/health", health)
        SimpleRequestHandler(
            dispatcher=dp,
            bot=bot,
            secret_token=safe_secret,
        ).register(app, path=webhook_path)
        setup_application(app, dp, bot=bot)
        app.on_startup.append(on_startup)
        app.on_shutdown.append(on_shutdown)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", settings.port)
        logging.info("Starting webhook server on port %s", settings.port)
        await site.start()
        await asyncio.Event().wait()
    else:
        await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
