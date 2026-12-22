# Pokévee Dex (`@VeeStatBot`)

A pure Bot API Telegram companion for **`@Pokeveebot`** with accurate Pokémon base stats & EVs, type counters, inline search, `@Pokeveebot` battle sync & pin/unpin, auto logs group, daily auto backup group, and a 3-winner token/pearls giveaway system.

## Commands
### Public
- `/start` — Welcome & quick guide
- `/build <pokemon>` — 6 base stats, EV spread & Nature (PokéAPI fallback included)
- `/counter <pokemon>` — 4×/2× weaknesses, counter move types & top counter Pokémon
- `/type <t1> [t2]` — Defensive type chart
- `/speed <mon1> [mon2]` — Lv.50 / Lv.100 Speed tier check
- `/rankings` — Battle leaderboard from synced matches
- `/gstatus` — Active token giveaway & Join button
- **Inline:** `@VeeStatBot <pokemon>` in any chat

### Owner Only (`OWNER_TELEGRAM_ID`)
- `/setlogs [chat_id]` / `/clearlogs` — Set or clear the Auto Logs group
- `/setbackup [chat_id]` / `/clearbackup` — Set or clear the Daily Auto Backup group
- `/backupnow` — Trigger an immediate backup to the backup group
- `/addadmin <id|reply>` / `/removeadmin <id|reply>` / `/admins` — Manage promoted Bot Admins
- `/export` — Export JSON + CSV + SQLite backup directly in DM

### Owner + Promoted Bot Admins Only
- `/sync` — Sync today's `@Pokeveebot` messages (or reply to one)
- `/synced` — Sync all `@Pokeveebot` messages from this group
- `/pin` / `/end` — Silently pin / unpin active battle message
- `/giveaway <tokens> <pearls_each>` — Start a 3-winner giveaway (e.g. `/giveaway 100 100`)
- `/settokens <amount>` / `/addtokens <+n|-n>` — Increase or decrease total tokens
- `/setprice <pearls_each>` — Increase or decrease pearls per token
- `/draw` / `/cancelgiveaway` — Pick 3 winners (50% / 30% / 20%) or cancel

## Quick Start
1. Copy `.env.example` to `.env` and fill in `BOT_TOKEN` and `OWNER_TELEGRAM_ID`.
2. In `@BotFather`, set name **Pokévee Dex**, username **`@VeeStatBot`**, and turn **Inline Mode ON**.
3. Run:
   ```bash
   docker compose up -d --build
   ```
