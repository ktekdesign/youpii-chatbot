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
            return httpx.Response(200, json=[{"stylesheet": "youpii", "_links": {"wp:user-global-styles": [{"href": href}]}}])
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
    assert result.theme_active
    assert ("POST", "/wp-json/wp/v2/template-parts/youpii//header") in calls
    assert ("POST", "/wp-json/wp/v2/template-parts/youpii//footer") in calls


def test_publish_sends_whatsapp_and_ambiance_to_theme(plan):
    settings = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/wp/v2/settings"):
            settings.update(json.loads(request.content))
        if request.method == "GET" and path.endswith("/wp/v2/pages"):
            return httpx.Response(200, json=[])
        if request.method == "POST" and path.endswith("/wp/v2/pages"):
            return httpx.Response(201, json={"id": 1 + len(settings)})
        if path.endswith("/wp/v2/themes"):
            href = "https://site.test/wp-json/wp/v2/global-styles/7"
            return httpx.Response(200, json=[{"_links": {"wp:user-global-styles": [{"href": href}]}}])
        return httpx.Response(200, json={})

    client = WordPressClient("https://site.test", "admin", "x", http=httpx.Client(transport=httpx.MockTransport(handler)))
    result = client.publish(plan)
    assert settings["youpii_whatsapp"] == "2290100000000"
    assert settings["youpii_ambiance"] == "chaleureux"
    assert not result.theme_active  # thème actif inconnu : pas de parties d'en-tête
    assert "youpii_suivi" not in settings  # aucun pixel dans le plan : ceux de l'admin sont gardés

    settings.clear()
    plan.suivi.meta_pixel = "123456789012345"
    client.publish(plan)
    suivi = json.loads(settings["youpii_suivi"])
    assert suivi["meta_pixel"] == "123456789012345" and suivi["bandeau"] is True


def test_local_photos_are_uploaded_to_media_library(tmp_path, plan):
    photo = tmp_path / "pixabay-1.jpg"
    photo.write_bytes(b"JPEG")
    plan.pages[0].sections[0].image.url = str(photo)
    uploads, pages = [], {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/wp/v2/media"):
            uploads.append(request.headers["content-disposition"])
            assert request.content == b"JPEG"
            return httpx.Response(201, json={"id": 9, "source_url": "https://site.test/wp-content/uploads/pixabay-1.jpg"})
        if request.method == "GET" and path.endswith("/wp/v2/pages"):
            return httpx.Response(200, json=[])
        if request.method == "POST" and path.endswith("/wp/v2/pages"):
            body = json.loads(request.content)
            pages[body["slug"]] = body["content"]
            return httpx.Response(201, json={"id": len(pages)})
        if path.endswith("/wp/v2/themes"):
            return httpx.Response(200, json=[{"_links": {"wp:user-global-styles": [{"href": "x/global-styles/7"}]}}])
        return httpx.Response(200, json={})

    client = WordPressClient("https://site.test", "admin", "pw", http=httpx.Client(transport=httpx.MockTransport(handler)))
    client.publish(plan, media_dir=tmp_path)
    assert uploads == ['attachment; filename="pixabay-1.jpg"']
    assert "https://site.test/wp-content/uploads/pixabay-1.jpg" in pages["accueil"]
    assert plan.pages[0].sections[0].image.url == str(photo)  # le plan d'origine n'est pas modifié


def test_old_pages_listed_and_unpublished():
    drafted = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[{"id": 1, "slug": "accueil"}, {"id": 5, "slug": "faire-un-don"}])
        drafted.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})

    client = WordPressClient("https://site.test", "admin", "x", http=httpx.Client(transport=httpx.MockTransport(handler)))
    others = client.other_published_pages({1})
    assert others == [(5, "faire-un-don")]
    client.unpublish_page(5)
    assert drafted == [("/wp-json/wp/v2/pages/5", {"status": "draft"})]


def test_preview_removes_pages_of_previous_versions(tmp_path, monkeypatch, plan):
    from youpii import config
    from youpii.cli import main
    from youpii.versions import VersionStore

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path / "v"))
    (tmp_path / "apercu" / "demo").mkdir(parents=True)
    (tmp_path / "apercu" / "demo" / "nos-programmes.html").write_text("ancienne")
    plan.pages = [p for p in plan.pages if p.slug in ("accueil", "contact")]
    VersionStore(str(tmp_path / "v"), "demo").save(plan)
    main(["apercu", "demo"])
    assert sorted(f.name for f in (tmp_path / "apercu" / "demo").iterdir()) == ["accueil.html", "contact.html"]


def test_files_outside_media_folder_are_never_uploaded(tmp_path, plan):
    medias = tmp_path / "medias"
    medias.mkdir()
    secret = tmp_path / "comptes.json"
    secret.write_text("secret")
    plan.pages[0].sections[0].image.url = str(medias / ".." / "comptes.json")
    uploads, pages = [], {}

    def handler(request):
        path = request.url.path
        if path.endswith("/wp/v2/media"):
            uploads.append(request.content)
        if request.method == "POST" and path.endswith("/wp/v2/pages"):
            pages[json.loads(request.content)["slug"]] = 1
            return httpx.Response(201, json={"id": len(pages)})
        if request.method == "GET" and path.endswith("/wp/v2/pages"):
            return httpx.Response(200, json=[])
        if path.endswith("/wp/v2/themes"):
            return httpx.Response(200, json=[{"_links": {"wp:user-global-styles": [{"href": "x/global-styles/7"}]}}])
        return httpx.Response(200, json={})

    client = WordPressClient("https://site.test", "admin", "x", http=httpx.Client(transport=httpx.MockTransport(handler)))
    client.publish(plan, media_dir=medias)
    assert not uploads


def test_plan_paths_outside_media_folder_are_dropped(tmp_path, plan):
    from youpii import parcours

    plan.pages[0].sections[0].image.url = "/etc/passwd"
    parcours.keep_safe_images(plan, tmp_path / "medias")
    assert plan.pages[0].sections[0].image.url == ""
