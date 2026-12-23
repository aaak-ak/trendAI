"""
Публічна сторінка /privacy/ (потрібна Meta для режиму Live):
- відкривається без входу, є розділ Data deletion;
- пошта показується лише з PRIVACY_CONTACT_EMAIL, інакше — сторінка Facebook.
"""
import pytest


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.SECURE_SSL_REDIRECT = False
    settings.PRIVACY_FACEBOOK_PAGE_URL = "https://www.facebook.com/trendai.page"


@pytest.mark.django_db
def test_privacy_page_is_public(client, settings):
    settings.PRIVACY_CONTACT_EMAIL = ""

    response = client.get("/privacy/")

    assert response.status_code == 200
    html = response.content.decode()
    assert "Privacy Policy" in html
    assert 'id="data-deletion"' in html
    assert "<strong>not</strong> store your IP address" in " ".join(html.split())
    assert "https://www.facebook.com/trendai.page" in html
    assert "mailto:" not in html


@pytest.mark.django_db
def test_privacy_page_shows_contact_email(client, settings):
    settings.PRIVACY_CONTACT_EMAIL = "privacy@example.com"

    html = client.get("/privacy/").content.decode()

    assert 'href="mailto:privacy@example.com"' in html
