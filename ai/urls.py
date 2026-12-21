from django.urls import path, include
from rest_framework import routers

from ai.views import (
    ContentViewSet,
    ai_generate,
    index,
    content_hub,
    import_products_page,
    import_products_submit,
    publish_content,
    mark_winner,
    bulk_publish,
    generate_video,
    job_list,
    run_pipeline_now,
    earnings,
    earnings_sync,
)

app_name = "ai"

# DRF router для API
router = routers.DefaultRouter()
router.register(
    r"content",
    ContentViewSet
)

urlpatterns = [
    # HTML views
    path(
        "",
        index,
        name="index"
    ),

    path(
        "generate/",
        ai_generate,
        name="ai_generate"
    ),

    path(
        "content-hub/",
        content_hub,
        name="content_hub"
    ),

    path(
        "import-products/",
        import_products_page,
        name="import_products"
    ),

    path(
        "import-products/run/",
        import_products_submit,
        name="import_products_submit"
    ),

    # API endpoint
    path(
        "api/",
        include(router.urls)
    ),

    path(
    "publish/<int:product_id>/",
    publish_content,
    name="publish_content",
    ),

    path(
    "bulk-publish/",
    bulk_publish,
    name="bulk_publish",
    ),

    path(
    "winner/<int:product_id>/",
    mark_winner,
    name="mark_winner",
    ),

    path(
        "video/generate/<int:product_id>/",
        generate_video,
        name="generate_video",
    ),

    path(
        "jobs/",
        job_list,
        name="job_list",
    ),

    path(
        "jobs/run-pipeline/",
        run_pipeline_now,
        name="run_pipeline_now",
    ),

    path(
        "earnings/",
        earnings,
        name="earnings",
    ),

    path(
        "earnings/sync/",
        earnings_sync,
        name="earnings_sync",
    ),

]