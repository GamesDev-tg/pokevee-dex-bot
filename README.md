# Pokévee Dex (`@VeeStatBot`)

A Telegram companion for **`@Pokeveebot`** with Pokémon base stats & EVs, type counters, inline search, optional read-only Telethon listener for live `@Pokeveebot` battle auto-pin/unpin & Pokévee Guess auto-answers, auto logs group, daily auto backup group, and a 3-winner token/Pokedollars giveaway & lottery system.

## Commands

### Public
- `/start` — Welcome & quick help (with **Add to Group** button)
- `/help` — Full command guide
- `/build <pokemon>` — 6 base stats, EV spread & Nature (PokéAPI fallback included)
- `/counter <pokemon>` — 4×/2× weaknesses, counter move types & top counter Pokémon
- `/type <t1> [t2]` — Defensive type chart
- `/speed <mon1> [mon2]` — Lv.50 / Lv.100 Speed tier check
- `/compare <mon1> <mon2>` — Side-by-side stat comparison
- `/weakto <type>` / `/strongto <type>` — Type coverage lookup
- `/tutorial` — Quick usage tutorial
- `/rankings` — Battle leaderboard from synced matches
- `/gstatus` — Active token giveaway / lottery & Join button
- `/answer` — Identify a Pokémon silhouette (reply to photo; requires `GEMINI_API_KEY`)
- **Inline:** `@VeeStatBot <pokemon>` in any chat

### Owner Only (`OWNER_TELEGRAM_ID`)
- `/setlogs [chat_id]` / `/clearlogs` — Set or clear the Auto Logs group
- `/setbackup [chat_id]` / `/clearbackup` — Set or clear the Daily Auto Backup group
- `/backupnow` — Trigger an immediate backup to the backup group
- `/addadmin <id|reply>` / `/removeadmin <id|reply>` / `/admins` — Manage promoted Bot Admins
- `/botstats` — View tracked users & groups
- `/broadcast <message>` — Send an announcement to tracked users/groups
- `/restart` — Restart the bot process
- `/export` — Export JSON + CSV + SQLite backup directly in DM

### Owner + Promoted Bot Admins Only
- `/adminhelp` — Admin command reference
- `/sync` — Sync today's `@Pokeveebot` messages (or reply to one)
- `/synced` — Sync all `@Pokeveebot` messages from this group
- `/pin` / `/end` — Silently pin / unpin active battle message
- `/giveaway <tokens> <pokedollars_each>` — Start a 3-winner giveaway (e.g. `/giveaway 100 100`)
- `/settokens <amount>` / `/addtokens <+n|-n>` — Increase or decrease total tokens
- `/setprice <pokedollars_each>` — Increase or decrease Pokedollars per token
- `/draw` / `/cancelgiveaway` — Pick 3 winners (50% / 30% / 20%) or cancel
- `/drawguide`, `/answers`, `/setanswer`, `/resetanswers` — Guess group & draw helpers

## Environment Variables
See `.env.example` for all options:
- **Required:** `BOT_TOKEN`, `OWNER_TELEGRAM_ID`
- **Database:** `DATABASE_URL` (PostgreSQL for Render/cloud) or `SQLITE_PATH` (default SQLite)
- **Webhook (Render):** `WEBHOOK_URL`, `WEBHOOK_SECRET`, `PORT`
- **Gemini Auto-Answer (Optional):** `GEMINI_API_KEY`
- **Read-Only Telethon Listener (Optional):** `TG_API_ID`, `TG_API_HASH`, `TG_SESSION`

## Quick Start
```bash
cp .env.example .env
docker compose up -d --build
```
