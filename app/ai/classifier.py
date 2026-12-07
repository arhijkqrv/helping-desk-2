"""Loads the trained models and predicts category, priority and language."""

import threading
from dataclasses import dataclass

import joblib
import sklearn

from app import config, routing
from .text import normalize

_lock = threading.Lock()
_bundle: dict | None = None

# Words that carry no topic: not shown among the keywords of a prediction.
STOPWORDS = set("""
a an the to of in on at for from with by and or but not no is are was were be been am do does did
can could will would should have has had i me my we our you your he she it they this that there
here how what when where who which why please hello hi hey thanks thank need want help get got
как что где когда кто это этот эта эти я мне меня мой моя мы вы он она они не нет да и а но или
в на с со к по за из у от до для ли же бы уже ещё еще очень можно нужно нужна нужен хочу есть
здравствуйте привет добрый день вечер спасибо пожалуйста помогите подскажите
мен маған менің мені біз сіз ол олар бұл осы сол және бірақ не жоқ бар иә да де та те ма ме ба бе
па пе үшін қалай қашан қайда кім керек еді өте сәлеметсіз сәлем рақмет көмектесіңізші бола
""".split())


@dataclass
class Prediction:
    category: str
    confidence: float                 # probability of the chosen category, 0..1
    probabilities: dict[str, float]   # probability of every category
    priority: str                     # the model's answer, before the urgency rules
    priority_confidence: float
    language: str
    keywords: list[str]               # text fragments that pushed towards the chosen category


def load() -> dict:
    """Load the model file; train it first when it is missing or out of date."""
    global _bundle
    with _lock:
        if _bundle is not None:
            return _bundle
        bundle = None
        if config.MODEL_PATH.exists():
            try:
                bundle = joblib.load(config.MODEL_PATH)
                if bundle["meta"].get("sklearn_version") != sklearn.__version__:
                    bundle = None   # saved with another scikit-learn version
            except Exception:
                bundle = None
        if bundle is None:
            print("[model] No usable model file - training now, this takes about half a minute...")
            from ml import train
            train.main()
            bundle = joblib.load(config.MODEL_PATH)
        _bundle = bundle
        return _bundle


def reload() -> None:
    """Forget the loaded model (used after retraining)."""
    global _bundle
    with _lock:
        _bundle = None


def threshold() -> float:
    """Below this confidence a request goes to manual review: the value set by an admin on
    the Routing page, else CONFIDENCE_THRESHOLD from .env, else the one chosen during training."""
    return routing.threshold_override() or config.CONFIDENCE_THRESHOLD or load()["meta"]["threshold"]


def meta() -> dict:
    return dict(load()["meta"])


def _best(model, clean: str) -> tuple[str, float, dict[str, float]]:
    probabilities = model.predict_proba([clean])[0]
    by_label = {str(label): float(p) for label, p in zip(model.classes_, probabilities)}
    label = max(by_label, key=by_label.get)
    return label, by_label[label], by_label


def _keywords(model, clean: str, label: str, limit: int = 5) -> list[str]:
    """The n-grams with the largest contribution (TF-IDF weight x model weight)."""
    features, clf = model.named_steps["features"], model.named_steps["clf"]
    row = features.transform([clean])
    weights = clf.coef_[list(clf.classes_).index(label)]
    contribution = row.multiply(weights).toarray()[0]
    names = features.get_feature_names_out()
    ranked = [i for i in contribution.argsort()[::-1][:60] if contribution[i] > 0]

    # single meaningful words first, then word pairs
    found = [names[i].split("__", 1)[1] for i in ranked if names[i].startswith("word__")]
    words = [w for w in found if " " not in w and w not in STOPWORDS]
    pairs = [w for w in found if " " in w and not all(part in STOPWORDS for part in w.split())]
    candidates = words + pairs
    if not candidates:   # only unknown words: show the longer character fragments instead
        fragments = [names[i].split("__", 1)[1].strip() for i in ranked if names[i].startswith("char__")]
        candidates = [fragment for fragment in fragments if len(fragment) >= 4]
    result = []
    for word in candidates:
        if len(word) >= 3 and not any(word in kept or kept in word for kept in result):
            result.append(word)
        if len(result) == limit:
            break
    return result


def detect_language(text: str) -> str:
    """Language of a text: "en", "ru" or "kk"."""
    return _best(load()["language"], normalize(text))[0]


def predict(text: str) -> Prediction:
    bundle = load()
    clean = normalize(text)
    category, confidence, probabilities = _best(bundle["category"], clean)
    priority, priority_confidence, _ = _best(bundle["priority"], clean)
    language, _, _ = _best(bundle["language"], clean)
    return Prediction(
        category=category, confidence=confidence, probabilities=probabilities,
        priority=priority, priority_confidence=priority_confidence, language=language,
        keywords=_keywords(bundle["category"], clean, category),
    )
