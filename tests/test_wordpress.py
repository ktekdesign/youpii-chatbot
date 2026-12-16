import json

import httpx

from youpii.wordpress import WordPressClient


def test_publish_creates_pages_settings_and_styles(plan):
    calls = []
    next_id = iter(range(100, 200))

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        calls.append((request.method, path))
        assert request.headers["authorization"].startswith("Basic ")
        if request.method == "GET" and path.endswith("/wp/v2/pages"):
            # La page contact existe déjà : elle doit être mise à jour, pas recréée.
            if request.url.params["slug"] == "contact":
                return httpx.Response(200, json=[{"id": 42}])
            return httpx.Response(200, json=[])
        if request.method == "POST" and path.endswith("/wp/v2/pages"):
            body = json.loads(request.content)
            assert body["status"] == "publish" and "<!-- wp:" in body["content"]
            return httpx.Response(201, json={"id": next(next_id)})
        if path.endswith("/wp/v2/themes"):
            href = "https://site.test/wp-json/wp/v2/global-styles/7"
            return httpx.Response(200, json=[{"_links": {"wp:user-global-styles": [{"href": href}]}}])
        return httpx.Response(200, json={})

    client = WordPressClient(
        "https://site.test", "admin", "abcd efgh", http=httpx.Client(transport=httpx.MockTransport(handler))
    )
    result = client.publish(plan)

    assert result.pages["contact"] == 42
    assert result.front_page_id == result.pages["accueil"]
    assert ("POST", "/wp-json/wp/v2/pages/42") in calls
    assert ("POST", "/wp-json/wp/v2/settings") in calls
    assert ("POST", "/wp-json/wp/v2/global-styles/7") in calls
