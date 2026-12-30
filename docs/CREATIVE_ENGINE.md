# TrendAI — Creative Engine (plan and status)

Goal: better short-form ad videos (retention, clicks), proven by real
platform data, without breaking the daily automated pipeline.

Approach: the smallest engine that learns. Each step is measured before
the next one starts. The 06:00 pipeline and Reels autopublish stay
automatic; a manual studio comes only if data shows a lift.

## Current video (baseline)

`ai/video_factory.py`: about 13–15 s, 1080×1920, 30 fps. Scenes: hook →
up to 3 benefits (Ken Burns) → "check today's price" → CTA with the
product number. Licensed music from Cloudinary. Pillow draws text, FFmpeg
handles motion, transitions and encoding.

## Steps

| Step | What | Status |
|---|---|---|
| 1 | Reels stats from Meta (views, reach, reactions, average watch time) per post, daily, in the report | Operational: Facebook verified in production 2026-12-30 (Page token reissued with `read_insights`, `instagram_manage_insights`); Instagram check pending |
| 2 | Creative angles in the AI content bundle (POV, problem → solution, before/after, twist, meme caption), humor level 3, JSON schema + validation | Planned |
| 3 | New Video Factory scenes: POV text, punchline, product reveal, comedic zoom/shake, licensed sound effects | Planned |
| 4 | Experiment: rotate angles across daily products (no duplicate variants of one product); compare by watch time and clicks after 2–3 weeks | Planned |
| 5 | Only if step 4 shows a lift: studio UI, variations, voice-over (paid TTS needs approval), reaction library | Not started |

## Rules carried from the project brief

- No invented specs, discounts, reviews or claims; product facts only.
- Licensed or original assets only; every external asset has a source and a license.
- LLM output is validated against a schema before it reaches the renderer.
- AI scores are estimates; platform metrics decide.
- No duplicate near-identical posts of one product on one account.

## Measurement

- Platform-reported (Meta): `ai.ReelInsight`.
- Clicks: `analytics.ClickEvent` (bots excluded).
- Orders and commissions: `ai.AffiliateOrder` (network-reported).
- Costs: `ai.AIUsage` (estimate from list prices) + fixed monthly costs.
