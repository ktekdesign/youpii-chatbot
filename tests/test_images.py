import httpx

from youpii.images import fill_stock_images
from youpii.plan import iter_images


def fake_http(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.host == "pixabay.com" and request.url.path == "/api/":
            assert request.url.params["safesearch"] == "true"
            return httpx.Response(200, json={"hits": [
                {"id": 123, "user": "Ama", "largeImageURL": "https://cdn.pixabay.test/photo_1280.jpg"}]})
        if request.url.host == "cdn.pixabay.test":
            return httpx.Response(200, content=b"JPEGDATA")
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_no_key_no_images(monkeypatch, tmp_path, plan):
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    monkeypatch.delenv("PEXELS_API_KEY", raising=False)
    assert fill_stock_images(plan, tmp_path) == 0


def test_pixabay_photos_are_downloaded_locally(monkeypatch, tmp_path, plan):
    monkeypatch.setenv("PIXABAY_API_KEY", "k")
    monkeypatch.delenv("PEXELS_API_KEY", raising=False)
    calls = []
    found = fill_stock_images(plan, tmp_path / "medias", http=fake_http(calls))
    images = [i for i in iter_images(plan) if i.recherche]
    assert found == len(images) == 2
    first = images[0]
    assert first.url.endswith("pixabay-123.jpg") and first.credit == "Ama / Pixabay"
    assert (tmp_path / "medias" / "pixabay-123.jpg").read_bytes() == b"JPEGDATA"
    # Une seule recherche par mot-clé, un seul téléchargement par photo.
    assert sum("cdn.pixabay.test" in c for c in calls) == 1
