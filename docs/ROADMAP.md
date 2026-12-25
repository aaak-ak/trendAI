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
| 1 | Permanent `.com` domain | Trust, shorter links, survives a domain loss | Low | DNS → host → `DJANGO_ALLOWED_HOSTS` → `SITE_URL` → redirect old domain → Meta privacy URL |
| 2 | TikTok workflow | New traffic channel | Low (manual) | Videos and captions already arrive in the admin chat |
| 3 | Conversion-driven selection | Pipeline favours products that actually sell | Medium | Needs 2–3 weeks of click and order data |
| 4 | Per-channel tracking IDs | Revenue per channel | Low | Separate AliExpress tracking IDs per platform |
| 5 | Costs and profit in the daily report | Real net profit | Low | AI and hosting costs vs. commissions |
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
- The current domain is temporary; captions and bio links depend on
  `SITE_URL` / `SHORT_LINK_HOST`.

## Technical debt

| Item | Risk | Plan |
|---|---|---|
| Legacy tables: `trends.*`, `campaigns.Campaign`, `product_engine.Content`, `Favorite` | Confusion, dead admin entries | Remove with a reviewed migration (needs approval) |
| `DEFAULT_FILE_STORAGE` / `STATICFILES_STORAGE` deprecation warnings | Breaks on Django 5.1 | Move to `STORAGES` before a Django upgrade |
| `README.md` is a CV, not project docs | New contributors lack an entry point | Link to `docs/` from the README |
| `.env.example` missing | Harder local setup | Create from the variable list in `SECURITY_POLICY.md` |
