"""Machine translation of FAQ answers (app/translate.py and POST /api/faq/{id}/translate).

Most tests replace the model with a stand-in, so they run on every computer. The last test uses
the real Tilmash model and runs only where models/tilmash-ct2 exists (scripts/convert_tilmash.py).
"""

import importlib.util
from types import SimpleNamespace

import pytest

from app import config, translate

IT_ANSWER = {"category": "IT", "language": "en", "question": "How do I change my password on Helping Desk?",
             "answer": "Open My account and fill in the Change password form."}


@pytest.fixture()
def model(monkeypatch):
    """A stand-in for the model: "[kk] text" for a translation into Kazakh, and so on."""
    monkeypatch.setattr(translate, "available", lambda: True)
    monkeypatch.setattr(translate, "translate", lambda text, source, target: f"[{target}] {text}")


def add_answer(client, login, department: str = "IT", body: dict = IT_ANSWER) -> dict:
    login(department)
    response = client.post("/api/faq", json=body)
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------- the module itself
def test_sentences_are_split_where_a_new_sentence_starts():
    assert translate.split_sentences("Use the link. If it fails, write to IT!") == [
        "Use the link.", "If it fails, write to IT!"]
    assert translate.split_sentences("Өтініш жіберіңіз. Академиялық кеңсе хабарлайды.") == [
        "Өтініш жіберіңіз.", "Академиялық кеңсе хабарлайды."]
    assert translate.split_sentences("Pay 5 000 tg., e.g. by card.") == ["Pay 5 000 tg., e.g. by card."]
    assert translate.split_sentences("   ") == []


def test_lines_and_list_marks_stay_in_place(monkeypatch):
    """Every sentence goes to the model on its own; the text comes back with its lines."""
    vocabulary: dict[str, int] = {}

    class Tokenizer:
        def encode(self, text, add_special_tokens=False):
            return SimpleNamespace(tokens=text.split())

        def token_to_id(self, token):
            return vocabulary.setdefault(token, len(vocabulary))

        def decode(self, ids, skip_special_tokens=True):
            words = {number: token for token, number in vocabulary.items()}
            return " ".join(words[number] for number in ids)

    class Translator:
        def translate_batch(self, batch, target_prefix, **options):
            assert all(sentence[0] == "eng_Latn" and sentence[-1] == "</s>" for sentence in batch)
            return [SimpleNamespace(hypotheses=[[prefix[0], *(word.upper() for word in sentence[1:-1])]])
                    for sentence, prefix in zip(batch, target_prefix)]

    monkeypatch.setattr(translate, "_engine", {"translator": Translator(), "tokenizer": Tokenizer()})
    text = "1. Open the page. Then wait.\n\n- Done."
    assert translate.translate(text, "en", "ru") == "1. OPEN THE PAGE. THEN WAIT.\n\n- DONE."
    assert translate.translate(text, "en", "en") == text
    # the name of the site goes through as a made-up word and comes back unchanged
    assert translate.translate("Open Helping Desk.", "en", "ru") == "OPEN Helping Desk."
    with pytest.raises(LookupError):
        translate.translate(text, "en", "de")


# ------------------------------------------------------------------- the editor
def test_a_published_answer_gets_published_translations(client, login, model):
    original = add_answer(client, login)
    assert client.get("/api/faq/manage").json()["translation"] is True

    created = client.post(f"/api/faq/{original['id']}/translate").json()["created"]
    assert sorted(item["language"] for item in created) == ["kk", "ru"]
    for item in created:
        assert item["published"] is True and item["translatedFrom"] == original["id"]
        assert item["category"] == "IT" and item["question"] == f"[{item['language']}] {IT_ANSWER['question']}"
    public = client.get("/api/faq").json()["articles"]
    assert sorted(article["language"] for article in public) == ["en", "kk", "ru"]

    # a second press adds nothing: every language is there now
    assert client.post(f"/api/faq/{original['id']}/translate").json()["created"] == []
    # a translation is not translated again
    refused = client.post(f"/api/faq/{created[0]['id']}/translate")
    assert refused.status_code == 400 and "machine translation" in refused.json()["error"]


def test_a_hidden_answer_gets_hidden_translations(client, login, model):
    original = add_answer(client, login, body={**IT_ANSWER, "published": False})
    created = client.post(f"/api/faq/{original['id']}/translate").json()["created"]
    assert len(created) == 2 and not any(item["published"] for item in created)
    assert client.get("/api/faq").json()["articles"] == []

    # published later one by one, like any answer
    kazakh = next(item for item in created if item["language"] == "kk")
    body = {key: kazakh[key] for key in ("category", "language", "question", "answer")}
    assert client.put(f"/api/faq/{kazakh['id']}", json={**body, "published": True}).status_code == 200
    assert [article["language"] for article in client.get("/api/faq").json()["articles"]] == ["kk"]

    # the original goes, its translations stay (no longer linked)
    assert client.delete(f"/api/faq/{original['id']}").status_code == 200
    left = client.get("/api/faq/manage").json()["articles"]
    assert len(left) == 2 and all(article["translatedFrom"] is None for article in left)


def test_only_the_department_of_the_answer_translates_it(client, login, model):
    original = add_answer(client, login)
    login("Finance")
    assert client.post(f"/api/faq/{original['id']}/translate").status_code == 404
    client.post("/api/auth/logout")
    assert client.post(f"/api/faq/{original['id']}/translate").status_code == 401
    login("Admin")
    assert len(client.post(f"/api/faq/{original['id']}/translate").json()["created"]) == 2


def test_without_the_model_the_editor_says_so(client, login):
    original = add_answer(client, login)
    assert client.get("/api/faq/manage").json()["translation"] is False     # the conftest has no model
    refused = client.post(f"/api/faq/{original['id']}/translate")
    assert refused.status_code == 503 and "README" in refused.json()["error"]


def test_a_failed_translation_saves_nothing(client, login, monkeypatch):
    def broken(text, source, target):
        raise translate.TranslationError("out of memory")

    monkeypatch.setattr(translate, "available", lambda: True)
    monkeypatch.setattr(translate, "translate", broken)
    original = add_answer(client, login)
    failed = client.post(f"/api/faq/{original['id']}/translate")
    assert failed.status_code == 500 and "by hand" in failed.json()["error"]
    assert len(client.get("/api/faq/manage").json()["articles"]) == 1


# ------------------------------------------------------------------- the real model
REAL_MODEL = config.BASE_DIR / "models" / "tilmash-ct2"


@pytest.mark.skipif(not (REAL_MODEL / "model.bin").is_file()
                    or importlib.util.find_spec("ctranslate2") is None
                    or importlib.util.find_spec("tokenizers") is None,
                    reason="Tilmash is not installed here (scripts/convert_tilmash.py)")
def test_tilmash_translates_between_kazakh_russian_and_english(monkeypatch):
    monkeypatch.setattr(config, "TRANSLATION_MODEL_DIR", REAL_MODEL)
    monkeypatch.setattr(translate, "_engine", {})
    assert translate.available()
    kazakh = translate.translate("Отправьте обращение и напишите, куда нужна справка.", "ru", "kk")
    assert "өтініш" in kazakh.lower() and "анықтама" in kazakh.lower()
    assert "Helping Desk" in translate.translate("Как сменить пароль в Helping Desk?", "ru", "kk")
    english = translate.translate("Өтініш жіберіңіз.", "kk", "en")
    assert "request" in english.lower() or "application" in english.lower()
    lines = translate.translate("Откройте «Мой аккаунт».\nЗаполните форму.", "ru", "en").split("\n")
    assert len(lines) == 2 and all(line.strip() for line in lines)
