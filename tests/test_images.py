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


def multi_http(calls, hits_by_query):
    """Pixabay simulé : chaque recherche a ses propres photos."""
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.host == "pixabay.com":
            q = request.url.params["q"]
            return httpx.Response(200, json={"hits": [
                {"id": i, "user": "U", "webformatURL": f"https://cdn.pixabay.test/{i}_640.jpg",
                 "largeImageURL": f"https://cdn.pixabay.test/{i}_1280.jpg"} for i in hits_by_query.get(q, [])]})
        if request.url.host == "cdn.pixabay.test":
            return httpx.Response(200, content=request.url.path.encode())
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_ai_chooses_photo_with_context_and_never_reuses_one(monkeypatch, tmp_path, plan):
    monkeypatch.setenv("PIXABAY_API_KEY", "k")
    images = [i for i in iter_images(plan) if i.recherche]
    queries = {images[0].recherche: [1, 2, 3], images[1].recherche: [2, 3, 4]}
    seen = []

    def choose(previews, description):
        seen.append((previews, description))
        return 2, ""  # la deuxième photo proposée

    calls = []
    found = fill_stock_images(plan, tmp_path, http=multi_http(calls, queries), choose=choose,
                              context="cantine scolaire")
    assert found == 2
    assert images[0].url.endswith("pixabay-2.jpg")
    # La photo 2 est déjà prise : on propose 3 et 4, l'IA garde la deuxième (4).
    assert seen[1][0] == [b"/3_640.jpg", b"/4_640.jpg"]
    assert images[1].url.endswith("pixabay-4.jpg")
    assert "cantine scolaire" in seen[0][1] and images[0].alt in seen[0][1]
    assert "Emplacement" in seen[0][1]


def test_ai_can_ask_for_another_search(monkeypatch, tmp_path, plan):
    monkeypatch.setenv("PIXABAY_API_KEY", "k")
    images = [i for i in iter_images(plan) if i.recherche]
    queries = {images[0].recherche: [1], "school lunch africa": [7], images[1].recherche: [8]}
    answers = iter([(0, "school lunch africa"), (1, ""), (0, "")])
    found = fill_stock_images(plan, tmp_path, http=multi_http([], queries),
                              choose=lambda p, d: next(answers))
    assert images[0].url.endswith("pixabay-7.jpg")
    # Aucune photo ne convient et pas d'autre idée : l'image reste vide plutôt que hors sujet.
    assert images[1].url == "" and found == 1


def test_images_with_context_names_page_and_section(plan):
    from youpii.images import images_with_context

    places = [where for _, where in images_with_context(plan)]
    assert places and all("page" in w.lower() for w in places)
