# TrendAI — Roadmap, Known Issues, Technical Debt

Strategy: earn affiliate commissions first, then turn the proven pipeline into
a SaaS. Revenue-generating work comes before infrastructure and new agents.

States used below: **implemented** → **tested** → **deployed** → **operational**.

## Done (operational)

- Daily pipeline: AliExpress search, scoring, similar-product dedupe, import,
  AI content, video, publishing (06:00)
- Video factory with licensed background music from Cloudinary
- Telegram channel posts written by AI; admin notifications
- Facebook Reels and Instagram Reels autopublish with retries
- Public storefront `/`, short product links `/<id>/`, bio pages
- Click tracking per platform, affiliate order sync, 07:00 earnings report
- 08:00 heartbeat (worker, pipeline, Reels, queue, Meta token status)
- Privacy policy with data deletion section

## Next

| Priority | Item | Business value | Complexity | Notes |
|---|---|---|---|---|
| 1 | Finish domain move to `www.trendaideals.com` | Trust, one canonical address | Low | Live since 2026-12-27; left: apex → www forwarding, Meta privacy URL, bio/button links |
| 1a | Multi-store offers (Phase 1) | Buyers who distrust AliExpress can buy on Amazon/eBay | Low | Implemented: manual Amazon/eBay links per product, store buttons, per-store clicks. Amazon Associates `trendaideals-20` pending 3 sales by ~2027-06-27. Next: eBay Browse API auto-matching, then Amazon Creators API (needs 10 sales / 30 days) |
| 1b | Creative engine, step 1: Reels stats | Measure before changing the video format | Low | Implemented: daily Meta insights per Reel + 7-day summary in the 07:00 report. Plan: `docs/CREATIVE_ENGINE.md` |
| 2 | TikTok workflow | New traffic channel | Low (manual) | Videos and captions already arrive in the admin chat |
| 3 | Conversion-driven selection | Pipeline favours products that actually sell | Medium | Needs 2–3 weeks of click and order data |
| 4 | Per-channel tracking IDs | Revenue per channel | Low | Code done for Telegram, TikTok, Instagram, Facebook, YouTube and site; each ID must exist in AliExpress Portals; site ID is off until `ALIEXPRESS_SITE_TRACKING_ID` is set |
| 5 | Costs and profit in the daily report | Real net profit | Low | Implemented: AI cost per request (estimate from list prices) + `MONTHLY_FIXED_COSTS_USD`; AI history starts at deploy, so the first 30-day figures are partial |
| 6 | YouTube Shorts | New channel | Medium | Needs Google app verification |
| 7 | Meta System User token | Token not tied to a personal login | Low | Blocked: app ownership in the business portfolio |

## Later (SaaS stage)

- Multi-niche catalogs, audiences and accounts
- Multi-tenant accounts, billing
- AI provider abstraction with fallback provider
- Agents only where they add measurable value (e.g. conversion analysis)

## Known issues

- Meta data access must be renewed before it expires (about every 90 days).
- The admin shows times in UTC; the schedule runs in Europe/Kyiv (+2/+3 h).
- The old domain `www.tendai.site` stays allowed so earlier Telegram links
  keep working; keep it renewed until those posts no longer get clicks.

## Technical debt

| Item | Risk | Plan |
|---|---|---|
| Legacy tables: `trends.*`, `campaigns.Campaign`, `product_engine.Content`, `Favorite` | Confusion, dead admin entries | Remove with a reviewed migration (needs approval) |
| `DEFAULT_FILE_STORAGE` / `STATICFILES_STORAGE` deprecation warnings | Breaks on Django 5.1 | Move to `STORAGES` before a Django upgrade |
| `.env.example` missing | Harder local setup | Create from the variable list in `SECURITY_POLICY.md` |
