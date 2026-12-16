# Changelog

All notable changes to **qq-ai-companion** are recorded here.

---

## 2026-12-16

Layered memory, 28 tools, semantic action audit, Qzone awareness.

- **Prompt tree (`tips.py`)** — rules, tool descriptions, event prompts, image notes and reminder texts now live in one Tips tree (7 branches, 118 leaves); `context.py` no longer keeps big `RULES`/`TOOLS` constants.
- **Context** — `ContextBuilder` grows from 14 to up to 24 sections (only the parts with data appear): short-term notes, promises, recent posts, what others said today, read news, actual sleep, image feeds.
- **4 new tools** — `read_news`, `write_promise`, `finish_promise`, `note_sticker`; total is now **28**.
- **Semantic action audit (`llm.check_action`)** — a cheap semantic check decides whether she promised a tool action or claimed she did one without calling it; retries once, falls back to the old keyword rule.
- **Detail + summary memory (`memories.py`) — the headline feature** — full transcripts are never deleted; conversations are cut into sessions and each closed session is summarized in first person with a separate compression key (`MOLLY_COMPRESS_API_KEY`). Summaries are append-only (never rewritten), older sessions show as summaries while the latest stay raw, and `search_history` reopens any session with both summary and original messages. See [`docs/HANDOVER-COMPRESSED-MEMORY.md`](docs/HANDOVER-COMPRESSED-MEMORY.md).
- **Promises book (`promises.py`)** — who / what / deadline, its own context section, kept after completion.
- **Recent-post cache (`qposts.py`)** and **feed seen markers (`feed_seen.py`)** — the bot won't repeat an old Qzone topic; repeated comments/likes are now reasoned about instead of hard-blocked.
- **Qzone fixes** — `comment_feed` passes `target_uin`; feed images are forwarded to the model; `extract_quote` handles both CQ strings and array format.
- **New modules** — daily news (`news.py`), API cost tracking (`cost.py`), sleep cycle (`sleep.py`), central state store (`state.py`), voice-to-text (`voice.py`).
- **Safety** — `config.example.py`, `health.py`, `deploy.py`, `fetch_backup.py` carry no keys, tokens or private addresses; `config.py` stays out of the repo.

## 2026-11-21

Baseline: persona, long-term memory with daily digests, 24 tools, human pacing, self-chosen sleep schedule, health dashboard.

---

*Older entries: see `docs/HANDOVER.md` (2026-11-21) and the git history.*
