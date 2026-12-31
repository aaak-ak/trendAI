# TrendAI — Security Policy

This repository is public. It must never contain real credentials, personal
data, production data or media files whose licence forbids redistribution.

## Secrets

- All credentials live in environment variables: a local `.env` file
  (git-ignored) or the hosting provider's service variables.
- Never commit, log or print API keys, tokens, passwords or database URLs.
  Code logs only the error type and a safe message.
- Never paste production secrets into chats, issues, screenshots or terminal
  history. Scripts that need a token read it with a hidden prompt (`getpass`).
- Keep separate credentials for development and production.
- If a secret is exposed: revoke it at the provider first, then replace it
  in the host's variables, then check logs for misuse.

### Rotation reminders

| Credential | Lifetime | Action |
|---|---|---|
| Meta Page token | Never expires; Meta data access needs renewal about every 90 days | Re-authorize the app before data access expires |
| Telegram bot token | No expiry | Rotate via BotFather if exposed |
| AliExpress app secret | No expiry | Rotate in the AliExpress portal if exposed |
| Anthropic API key | No expiry | Rotate in the provider console if exposed |

## Environment variables

Names only. Values are never stored in the repository.

| Group | Variables |
|---|---|
| Django | `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_ADMIN_USERNAME`, `DJANGO_ADMIN_PASSWORD`, `DJANGO_ADMIN_EMAIL` |
| Database / queue | `DATABASE_URL`, `ALLOW_REMOTE_DB`, `REDIS_URL` |
| Public site | `SITE_URL`, `SHORT_LINK_HOST`, `PRIVACY_CONTACT_EMAIL` |
| AI | `ANTHROPIC_API_KEY`, `AI_MODEL`, `PIPELINE_AI_MODEL` |
| AliExpress | `ALIEXPRESS_APP_KEY`, `ALIEXPRESS_APP_SECRET`, `ALIEXPRESS_TRACKING_ID` (Telegram), `ALIEXPRESS_TIKTOK_TRACKING_ID`, `ALIEXPRESS_INSTAGRAM_TRACKING_ID`, `ALIEXPRESS_FACEBOOK_TRACKING_ID`, `ALIEXPRESS_YOUTUBE_TRACKING_ID`, `ALIEXPRESS_SITE_TRACKING_ID` (storefront and short links; empty = counted as Telegram). Tracking IDs are public, not secrets |
| Cloudinary | `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`, `VIDEO_MUSIC_CLOUDINARY_FOLDER`, `VIDEO_SHOW_PRICE` |
| Telegram | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (public channel), `TELEGRAM_ADMIN_CHAT_ID` (private reports), `TELEGRAM_CHANNEL_URL` (public t.me link for the site's Join button) |
| Meta | `META_AUTOPUBLISH`, `META_GRAPH_VERSION`, `META_PAGE_ID`, `META_IG_USER_ID`, `META_PAGE_ACCESS_TOKEN`, `META_PUBLISH_HOURS`, `META_MAX_HASHTAGS` |
| Stores | `AMAZON_ASSOCIATE_TAG` (public Amazon tag, default `trendaideals-20`), `AMAZON_SEARCH_FALLBACK` (`1` default: Amazon search button on products without a link; `0` turns it off) |
| Reels stats | `INSIGHTS_HOUR`, `INSIGHTS_MINUTE`, `INSIGHTS_DAYS` (the Page token needs `instagram_manage_insights` and `read_insights`) |
| Costs | `MONTHLY_FIXED_COSTS_USD` (hosting, storage, domain; not a secret) |
| Schedule | `PIPELINE_ENABLED`, `PIPELINE_HOUR`, `PIPELINE_DAILY_COUNT`, `PIPELINE_KEYWORDS_PER_DAY`, `PIPELINE_KEYWORDS`, `PIPELINE_BLOCKED_WORDS_EXTRA`, `EARNINGS_REPORT_HOUR`, `EARNINGS_SYNC_DAYS`, `HEARTBEAT_HOUR` |

On the host, set every variable on both the `web` and the `worker` service.

## Data protection

- Local development uses its own Postgres. `config/db_guard.py` blocks a
  remote database while `DEBUG` is on.
- Migrations must be reversible where possible. Destructive migrations and
  production data changes need explicit owner approval and a backup first.
- No personal data of visitors is stored beyond aggregate click counts and
  platform labels. Bots are excluded from counts.

## Web security

- Internal pages (`/dashboard/`, `/ai/...`, `/analytics/...`, `/products/`)
  require login. Public pages show no admin navigation.
- Production runs with `DEBUG=False`, an explicit `ALLOWED_HOSTS`, HTTPS and
  secure cookies.
- Redirect targets come only from stored affiliate links, never from request
  parameters. The `src` parameter is checked against known platforms.
- Video URLs rendered in templates are validated before output.

## External actions

- Automated publishing is authorized for Telegram, Facebook Reels and
  Instagram Reels only. A new platform or channel needs owner approval.
- Official APIs only. No bots, fake engagement or scraping that breaks a
  platform's terms.
- Affiliate disclosure is shown on every public page.
- Paid limits, new paid services and production credential changes need owner
  approval.

## Repository hygiene

Never commit: `.env*` (except `.env.example`), `db.sqlite3`, `media/`, token
files, audio tracks, editor or assistant configuration. Check `git status`
before every commit.
