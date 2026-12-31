# TrendAI — Architecture

TrendAI finds trending AliExpress products, writes marketing copy with AI,
renders short vertical videos, and publishes them to Telegram, Facebook Reels
and Instagram Reels. Every post points to a product page on the TrendAI site,
which redirects to the affiliate link. Clicks and orders are tracked.

Status: running in production. Revenue comes from AliExpress affiliate
commissions. A multi-tenant SaaS is a later stage.

## Stack

| Layer | Technology |
|---|---|
| Web | Django 4.2, Django REST Framework, Gunicorn |
| Database | PostgreSQL (local: Docker on port 5433) |
| Background jobs | Celery worker with embedded beat (`-B`), Redis broker |
| Media | Cloudinary (videos, images, background music) |
| Video | FFmpeg (scene renderer in `ai/video_factory.py`) |
| AI | Anthropic API (`ai/services.py`) |
| Hosting | Railway: `web`, `worker`, Postgres, Redis |

## Django apps

| App | Responsibility |
|---|---|
| `product_engine` | `Product`, `ProductImage`, `PlatformLink`; public storefront, product landing pages, bio pages, short links, similar-product dedupe |
| `ai` | AI content, video factory, jobs, daily pipeline, Telegram, Meta publishing, earnings, heartbeat |
| `analytics` | Per-product views/clicks (`Analytics`), click events, buy redirect tracking, product scoring |
| `config` | Settings, URLs, Celery app, DB guard, `create_admin` command |
| `trends`, `campaigns` | Legacy models only (no UI). Planned for removal |

### Key modules

| Module | What it does |
|---|---|
| `ai/pipeline.py` | Daily run: pick keywords → search AliExpress → drop blocked titles → score → drop similar products → import → content → video → publish |
| `ai/aliexpress_service.py` | AliExpress import and `create_content()` (one AI request, template fallback) |
| `ai/services.py` | Anthropic client, content bundle schema, Telegram post cleanup |
| `ai/video_factory.py` | Scene plan + FFmpeg command for 9:16 videos |
| `ai/music.py` | Random licensed track from a Cloudinary folder (cached; silence on any error) |
| `ai/publishing.py` | Reel queue (`Publication`), captions, retries |
| `ai/meta.py` | Graph API: Facebook Reels (start → upload → finish), Instagram Reels, token check |
| `ai/telegram.py`, `ai/notifications.py` | Channel posts and admin notifications |
| `ai/earnings.py` | Affiliate order sync and daily report |
| `ai/heartbeat.py` | Daily status message to the admin chat |
| `product_engine/links.py` | Short link and caption line (`site/253`) |
| `product_engine/similarity.py` | Title/image similarity used by the pipeline and public pages |
| `product_engine/quality.py` | Title blocklist (`PIPELINE_BLOCKED_WORDS`: spare parts, licensed characters, sized clothing, ad-restricted items); the pipeline skips them, storefront and sitemap hide them, `/<id>/` still opens |
| `analytics/tracking.py` | Platform (`src`) detection and click counting |

## Data model (main tables)

- `Product`: AliExpress item, affiliate link, price, status
- `ProductImage`, `PlatformLink`: images and per-platform links
- `ai.Content`: AI copy for a product (hook, benefits, captions, Telegram post)
- `ai.Video`: rendered video (Cloudinary file, status)
- `ai.Job`: background job record (type, status, error)
- `ai.Publication`: scheduled Reel per platform (status, attempts, URL)
- `ai.AffiliateOrder`: synced AliExpress orders and commissions
- `product_engine.ProductOffer`: the same product in another store (Amazon, eBay, Walmart, Temu): link added by hand in the admin, https and store domain only, Amazon links must carry `AMAZON_ASSOCIATE_TAG`. A product without an Amazon link gets a "Compare price on Amazon" button: an Amazon search for its short name with our tag (`AMAZON_SEARCH_FALLBACK`, on by default); Amazon prices are never shown
- `analytics.ClickEvent.merchant`: which store a click went to (`aliexpress` by default)
- `ai.ReelInsight`: Meta-reported stats per published Reel (views, reach, likes, comments, shares, saves, average and total watch time), refreshed daily by `ai/insights.py`; access errors are stored, previous numbers are kept
- `ai.AIUsage`: one row per Claude request (model, tokens, estimated USD cost from the price table in `ai/costs.py`; no prompt or answer text)
- `analytics.Analytics`, `ClickEvent`, `Click`: views and clicks

Legacy: `product_engine.Content`, `Favorite`, `trends.*`, `campaigns.Campaign`.

## URLs

| Path | Access | Purpose |
|---|---|---|
| `/` | public | Storefront (products with a ready video and affiliate link) |
| `/<id>/` | public | Product landing page (the short link used in captions) |
| `/tiktok/` `/instagram/` `/facebook/` `/youtube/` | public | Bio pages per platform |
| `/products/<id>/buy/` | public | Tracked redirect to the affiliate link |
| `/products/<id>/go/<store>/` | public, POST | Click counter for other-store buttons (sent with `navigator.sendBeacon`; the button links straight to the store) |
| `/privacy/` | public | Privacy policy and data deletion |
| `/ping/` | public | Health check |
| `/robots.txt` | public | Keeps crawlers off `/products/` (Buy redirects) and internal sections; points to the sitemap |
| `/sitemap.xml` | public | Storefront, bio pages and every public product page (`/<id>/`) for search engines |
| `/dashboard/` | login | Internal dashboard |
| `/ai/content-hub/`, `/ai/jobs/`, `/ai/import-products/`, `/ai/earnings/` | login | Operations UI |
| `/analytics/dashboard/` | login | Analytics |
| `/admin/` | staff | Django admin |
| `/api/` | DRF | REST API |

## Scheduled tasks (Celery beat, Europe/Kyiv)

| Task | When | Setting |
|---|---|---|
| `run_daily_pipeline` | 06:00 | `PIPELINE_HOUR`, `PIPELINE_ENABLED` |
| `run_reel_insights` | 06:40 | `INSIGHTS_HOUR`, `INSIGHTS_MINUTE`, `INSIGHTS_DAYS` |
| `run_daily_earnings_report` | 07:00 | `EARNINGS_REPORT_HOUR` |
| `run_daily_heartbeat` | 08:00 | `HEARTBEAT_HOUR` |
| `run_publish_due` | every 10 min | `META_AUTOPUBLISH`, `META_PUBLISH_HOURS` |

## Content flow

```
AliExpress API → Product → ai.Content (AI) → ai.Video (FFmpeg + music → Cloudinary)
   → Telegram channel post
   → Publication queue → Facebook Reel / Instagram Reel
Caption "Product 253 → site/253" → landing page → /buy/ (click tracked) → AliExpress
AliExpress orders → AffiliateOrder → 07:00 report (with AI and fixed costs, estimated profit)
```

## Deployment

- Railway builds from the `Dockerfile`. A custom start command on each service
  overrides the Dockerfile `CMD` and the `Procfile`.
- `web`: runs `migrate --noinput`, then Gunicorn (`--timeout 120`).
  Pushing to `main` deploys, and migrations apply on deploy.
- `worker`: `celery -A config worker -B -l info --concurrency=2`.
  FFmpeg renders run one at a time per container (file lock in
  `ai/video_factory.py`): two parallel 1080×1920 renders ran out of memory.
- Environment variables must be set on both services. See
  [SECURITY_POLICY.md](SECURITY_POLICY.md#environment-variables).

## Local development

```bash
docker compose -f docker-compose.dev.yml up -d   # Postgres on 5433
source venv/bin/activate
python manage.py migrate
python manage.py runserver
python -m pytest ai/tests/ -q
```

`config/db_guard.py` refuses a remote `DATABASE_URL` while `DJANGO_DEBUG=True`
unless `ALLOW_REMOTE_DB=True`, so local work cannot touch production data.
