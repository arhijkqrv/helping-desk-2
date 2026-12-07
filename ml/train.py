"""Train and evaluate the triage models.

    python -m ml.train

What happens:
1. Load the synthetic training set (ml/data/train.csv), the hand-written gold set
   (ml/data/gold.csv, split into DEV and TEST) and the real questions of students from
   the survey (ml/data/survey_questions.csv, split into TRAIN, DEV and TEST by respondent).
   Only the TRAIN part of the survey is used for training.
2. Choose the model type, its strength (C) and how much a real question counts on DEV
   (gold DEV + survey DEV).
3. Choose the confidence threshold for "manual review" on the same DEV.
4. Measure the final quality on the TEST parts, which are never used for tuning. The same
   recipe without the real questions is measured too, to show what they changed.
5. Save the models (ml/model/model.joblib) and the report (ml/model/metrics.json).
6. Rebuild the table of the "real words?" check from the same data (ml/letter_pairs.py).

The survey has no priority labels, so the priority model learns from the synthetic data only.

If ml/data/feedback.csv exists (corrections made by staff, exported with
`python -m ml.export_feedback`), its rows are added to the training data.
"""

import csv
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import joblib
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, confusion_matrix, f1_score,
                             precision_recall_fscore_support)
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import FeatureUnion, Pipeline

from app import config
from app.ai import priority_rules
from app.ai.text import normalize

DATA_DIR = Path(__file__).parent / "data"
TRAIN_PATH = DATA_DIR / "train.csv"
GOLD_PATH = DATA_DIR / "gold.csv"
FEEDBACK_PATH = DATA_DIR / "feedback.csv"   # optional: corrections exported from the site
SURVEY_PATH = DATA_DIR / "survey_questions.csv"   # real questions of students (python -m ml.survey)
SURVEY_WEIGHTS = [1, 3]              # how many times a real question counts in training, chosen on DEV

LANGS = list(config.LANGUAGES)
C_GRID = [3, 10, 30]                 # regularisation strengths tried on DEV
TARGET_SELECTIVE_ACCURACY = 0.90     # wanted accuracy of automatically routed requests
MIN_THRESHOLD = 0.50                 # never route automatically when the model is less sure
THRESHOLD_GRID = [round(0.30 + 0.05 * i, 2) for i in range(11)]   # 0.30 ... 0.80


# ------------------------------------------------------------------------ data
def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return [row for row in csv.DictReader(handle) if (row.get("text") or "").strip()]


def read_survey() -> dict[str, list[dict]]:
    """Real questions with a category, by split. Rows marked "not a request" are left out."""
    rows = [row for row in read_csv(SURVEY_PATH) if row["category"] in config.CATEGORIES] \
        if SURVEY_PATH.exists() else []
    return {split: [row for row in rows if row["split"] == split] for split in ("train", "dev", "test")}


def texts(rows: list[dict]) -> list[str]:
    return [normalize(row["text"]) for row in rows]


def column(rows: list[dict], name: str) -> list[str]:
    return [row[name] for row in rows]


# ---------------------------------------------------------------------- models
def word_features() -> TfidfVectorizer:
    return TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True,
                           token_pattern=r"(?u)\b\w+\b")


def char_features() -> TfidfVectorizer:
    # Character n-grams cope with word endings in Russian and Kazakh and with typos.
    return TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True, min_df=2)


def logistic_regression(c: float) -> LogisticRegression:
    return LogisticRegression(C=c, max_iter=3000, class_weight="balanced")


CANDIDATES = {
    "word_nb": {
        "title": "Word TF-IDF + Naive Bayes",
        "build": lambda c: Pipeline([("features", word_features()),
                                     ("clf", MultinomialNB(alpha=0.3))]),
    },
    "word_lr": {
        "title": "Word TF-IDF + Logistic Regression",
        "build": lambda c: Pipeline([("features", word_features()),
                                     ("clf", logistic_regression(c))]),
    },
    "char_word_lr": {
        "title": "Character + word TF-IDF + Logistic Regression",
        "build": lambda c: Pipeline([
            ("features", FeatureUnion([("char", char_features()), ("word", word_features())])),
            ("clf", logistic_regression(c)),
        ]),
    },
}


def fit(key: str, c: float, rows: list[dict], target: str) -> Pipeline:
    return CANDIDATES[key]["build"](c).fit(texts(rows), column(rows, target))


def predict_with_confidence(model: Pipeline, rows: list[dict]) -> tuple[list[str], list[float]]:
    probabilities = model.predict_proba(texts(rows))
    best = probabilities.argmax(axis=1)
    return [str(model.classes_[i]) for i in best], [float(p.max()) for p in probabilities]


def final_priorities(rows: list[dict], model_pred: list[str]) -> list[str]:
    """Model answer combined with the urgency rules."""
    return [priority_rules.combine(pred, priority_rules.detect(row["text"]).level)
            for row, pred in zip(rows, model_pred)]


# --------------------------------------------------------------------- metrics
def wilson_interval(correct: int, total: int, z: float = 1.96) -> list[float]:
    """95% confidence interval for an accuracy measured on a small test set."""
    if total == 0:
        return [0.0, 0.0]
    p = correct / total
    centre = p + z * z / (2 * total)
    spread = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    denominator = 1 + z * z / total
    return [round((centre - spread) / denominator, 3), round((centre + spread) / denominator, 3)]


def classification_summary(y_true: list[str], y_pred: list[str], labels: list[str]) -> dict:
    precision, recall, f1, support = precision_recall_fscore_support(
        y_true, y_pred, labels=labels, zero_division=0)
    correct = sum(t == p for t, p in zip(y_true, y_pred))
    return {
        "n": len(y_true),
        "accuracy": round(accuracy_score(y_true, y_pred), 3),
        "accuracy_ci95": wilson_interval(correct, len(y_true)),
        "macro_f1": round(f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0), 3),
        "labels": labels,
        "per_class": [
            {"label": label, "precision": round(float(precision[i]), 3),
             "recall": round(float(recall[i]), 3), "f1": round(float(f1[i]), 3),
             "support": int(support[i])}
            for i, label in enumerate(labels)
        ],
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=labels).tolist(),
    }


def accuracy_by_language(rows: list[dict], y_true: list[str], y_pred: list[str]) -> dict:
    result = {}
    for lang in LANGS:
        pairs = [(t, p) for row, t, p in zip(rows, y_true, y_pred) if row["lang"] == lang]
        result[lang] = {"n": len(pairs),
                        "accuracy": round(sum(t == p for t, p in pairs) / max(len(pairs), 1), 3)}
    return result


def threshold_table(y_true: list[str], y_pred: list[str], confidence: list[float]) -> list[dict]:
    """For every threshold: how many requests are routed automatically and how accurately."""
    table = []
    for threshold in THRESHOLD_GRID:
        kept = [(t, p) for t, p, c in zip(y_true, y_pred, confidence) if c >= threshold]
        table.append({
            "threshold": threshold,
            "coverage": round(len(kept) / len(y_true), 3),
            "accuracy": round(sum(t == p for t, p in kept) / max(len(kept), 1), 3),
        })
    return table


def choose_threshold(table: list[dict]) -> float:
    """Smallest threshold (not below MIN_THRESHOLD) that keeps automatic routing
    at the target accuracy on DEV."""
    for row in table:
        if row["threshold"] >= MIN_THRESHOLD and row["accuracy"] >= TARGET_SELECTIVE_ACCURACY:
            return row["threshold"]
    return MIN_THRESHOLD


def priority_summary(y_true: list[str], y_pred: list[str]) -> dict:
    levels = config.PRIORITIES
    within_one = sum(abs(levels.index(t) - levels.index(p)) <= 1 for t, p in zip(y_true, y_pred))
    true_urgent = sum(t == "Urgent" for t in y_true)
    predicted_urgent = sum(p == "Urgent" for p in y_pred)
    hits = sum(t == "Urgent" and p == "Urgent" for t, p in zip(y_true, y_pred))
    at_least_high = sum(t == "Urgent" and p in ("High", "Urgent") for t, p in zip(y_true, y_pred))
    return {
        **classification_summary(y_true, y_pred, levels),
        "within_one_level": round(within_one / len(y_true), 3),
        "urgent": {
            "support": true_urgent,
            "recall": round(hits / max(true_urgent, 1), 3),
            "precision": round(hits / max(predicted_urgent, 1), 3),
            # share of truly urgent requests that were marked High or Urgent
            "marked_high_or_urgent": round(at_least_high / max(true_urgent, 1), 3),
        },
    }


# ------------------------------------------------------------------------ main
def main() -> dict:
    if not TRAIN_PATH.exists():
        from ml import build_dataset
        build_dataset.main()
    synthetic = read_csv(TRAIN_PATH)
    feedback = read_csv(FEEDBACK_PATH) if FEEDBACK_PATH.exists() else []
    gold = read_csv(GOLD_PATH)
    gold_dev = [row for row in gold if row["split"] == "dev"]
    test = [row for row in gold if row["split"] == "test"]
    survey = read_survey()
    base = synthetic + feedback
    dev = gold_dev + survey["dev"]           # hand-written and real questions
    print(f"synthetic: {len(synthetic)}   feedback: {len(feedback)}   survey train/dev/test: "
          f"{len(survey['train'])}/{len(survey['dev'])}/{len(survey['test'])}   gold dev: {len(gold_dev)}"
          f"   gold test: {len(test)}")

    # 1. model type, strength and the weight of real questions, judged on DEV
    comparison, fitted = [], {}
    for key, candidate in CANDIDATES.items():
        for c in (C_GRID if key.endswith("_lr") else [None]):
            for weight in (SURVEY_WEIGHTS if survey["train"] else [0]):
                model = fit(key, c, base + survey["train"] * weight, "category")
                pred, _ = predict_with_confidence(model, dev)
                row = {"key": key, "title": candidate["title"], "C": c, "survey_weight": weight,
                       "dev_accuracy": round(accuracy_score(column(dev, "category"), pred), 3),
                       "dev_macro_f1": round(f1_score(column(dev, "category"), pred, average="macro"), 3)}
                comparison.append(row)
                fitted[(key, c, weight)] = model
                label = candidate["title"] + (f" (C={c})" if c else "") + f", real questions x{weight}"
                print(f"  {label:<72} dev accuracy {row['dev_accuracy']:.3f}  macro-F1 {row['dev_macro_f1']:.3f}")
    best = max(comparison, key=lambda row: (row["dev_macro_f1"], row["dev_accuracy"]))
    key, c, weight = best["key"], best["C"], best["survey_weight"]
    title = CANDIDATES[key]["title"] + (f" (C={c})" if c else "")
    print(f"chosen: {title}, every real question counts {weight} time(s)")

    category_model = fitted[(key, c, weight)]
    priority_model = fit(key, c, base, "priority")            # the survey has no priority labels
    language_model = fit(key, c, base + survey["train"] * weight, "lang")

    # 2. confidence threshold on DEV
    dev_pred, dev_conf = predict_with_confidence(category_model, dev)
    dev_table = threshold_table(column(dev, "category"), dev_pred, dev_conf)
    threshold = choose_threshold(dev_table)
    print(f"confidence threshold (chosen on dev): {threshold}")

    # 3. final numbers on TEST
    def selective(rows: list[dict], pred: list[str], conf: list[float]) -> dict:
        kept = [(row["category"], p) for row, p, cf in zip(rows, pred, conf) if cf >= threshold]
        return {
            "threshold": threshold,
            "auto_routed_share": round(len(kept) / len(rows), 3),
            "auto_routed_accuracy": round(sum(t == p for t, p in kept) / max(len(kept), 1), 3),
            "manual_review_share": round(1 - len(kept) / len(rows), 3),
        }

    y_test = column(test, "category")
    test_pred, test_conf = predict_with_confidence(category_model, test)
    category_test = classification_summary(y_test, test_pred, config.CATEGORIES)
    category_test["by_language"] = accuracy_by_language(test, y_test, test_pred)
    majority = Counter(column(base, "category")).most_common(1)[0][0]

    dev_priority, _ = predict_with_confidence(priority_model, gold_dev)
    test_priority, _ = predict_with_confidence(priority_model, test)
    language_pred, _ = predict_with_confidence(language_model, test)

    # real questions of students: TEST part, with and without them in training
    survey_report = None
    if survey["test"]:
        y_survey = column(survey["test"], "category")
        survey_pred, survey_conf = predict_with_confidence(category_model, survey["test"])
        without = fit(key, c, base, "category") if weight else category_model
        without_pred, without_conf = predict_with_confidence(without, survey["test"])
        without_gold, _ = predict_with_confidence(without, test)
        survey_priority, _ = predict_with_confidence(priority_model, survey["test"])
        final_survey_priority = final_priorities(survey["test"], survey_priority)
        survey_report = {
            "sizes": {split: len(rows) for split, rows in survey.items()},
            "respondents": {split: len({row["response"] for row in rows}) for split, rows in survey.items()},
            "weight": weight,
            "test": {**classification_summary(y_survey, survey_pred, config.CATEGORIES),
                     "by_language": accuracy_by_language(survey["test"], y_survey, survey_pred)},
            "test_selective": selective(survey["test"], survey_pred, survey_conf),
            "without_real_questions": {
                "test": classification_summary(y_survey, without_pred, config.CATEGORIES),
                "test_selective": selective(survey["test"], without_pred, without_conf),
                "gold_test_accuracy": round(accuracy_score(y_test, without_gold), 3),
            },
            # these are ordinary questions: a high share of High/Urgent would mean false alarms
            "priority_shares": {level: round(final_survey_priority.count(level) / len(y_survey), 3)
                                for level in config.PRIORITIES},
            "labels": "categories set by hand by Claude (AI assistant), to be checked by the team",
        }

    metrics = {
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sklearn_version": sklearn.__version__,
        "model": {"key": key, "C": c, "title": title, "survey_weight": weight},
        "data": {
            "synthetic_size": len(synthetic),
            "feedback_size": len(feedback),
            "survey_train_size": len(survey["train"]),
            "training_size": len(base) + len(survey["train"]) * weight,
            "gold_dev_size": len(gold_dev),
            "survey_dev_size": len(survey["dev"]),
            "gold_test_size": len(test),
            "survey_test_size": len(survey["test"]),
            "by_category": dict(Counter(column(base, "category"))),
            "by_priority": dict(Counter(column(base, "priority"))),
            "by_language": dict(Counter(column(base, "lang"))),
        },
        "model_comparison_dev": comparison,
        "threshold": {"value": threshold, "target_accuracy": TARGET_SELECTIVE_ACCURACY,
                      "minimum": MIN_THRESHOLD, "dev_table": dev_table},
        "survey": survey_report,
        "category": {
            "dev": classification_summary(column(dev, "category"), dev_pred, config.CATEGORIES),
            "dev_selective": selective(dev, dev_pred, dev_conf),
            "test": category_test,
            "test_selective": selective(test, test_pred, test_conf),
            "majority_baseline_accuracy": round(sum(t == majority for t in y_test) / len(test), 3),
        },
        "priority": {
            "dev": {
                "model_only": priority_summary(column(gold_dev, "priority"), dev_priority),
                "model_plus_rules": priority_summary(column(gold_dev, "priority"),
                                                     final_priorities(gold_dev, dev_priority)),
            },
            "test": {
                "model_only": priority_summary(column(test, "priority"), test_priority),
                "model_plus_rules": priority_summary(column(test, "priority"),
                                                     final_priorities(test, test_priority)),
            },
        },
        "language": {"test": classification_summary(column(test, "lang"), language_pred, LANGS)},
    }

    # 4. save
    config.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({
        "category": category_model, "priority": priority_model, "language": language_model,
        "meta": {"threshold": threshold, "sklearn_version": sklearn.__version__,
                 "trained_at": metrics["trained_at"], "title": title,
                 "training_size": len(base) + len(survey["train"]) * weight},
    }, config.MODEL_PATH)
    config.METRICS_PATH.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")

    final = metrics["priority"]["test"]["model_plus_rules"]
    routed = metrics["category"]["test_selective"]
    print("--- TEST (hand-written, never used for training or tuning) ---")
    print(f"category  accuracy {category_test['accuracy']:.3f}  CI95 {category_test['accuracy_ci95']}"
          f"  macro-F1 {category_test['macro_f1']:.3f}")
    print(f"          by language { {k: v['accuracy'] for k, v in category_test['by_language'].items()} }")
    print(f"          auto-routed {routed['auto_routed_share']:.0%} of requests at accuracy"
          f" {routed['auto_routed_accuracy']:.3f}")
    print(f"priority  accuracy {final['accuracy']:.3f}  within one level {final['within_one_level']:.3f}"
          f"  urgent recall {final['urgent']['recall']:.3f}"
          f"  urgent marked High+ {final['urgent']['marked_high_or_urgent']:.3f}")
    print(f"language  accuracy {metrics['language']['test']['accuracy']:.3f}")
    if survey_report:
        print("--- REAL QUESTIONS OF STUDENTS, survey TEST (never used for training or tuning) ---")
        now, before = survey_report["test"], survey_report["without_real_questions"]["test"]
        print(f"category  accuracy {now['accuracy']:.3f}  CI95 {now['accuracy_ci95']}  macro-F1 {now['macro_f1']:.3f}"
              f"   (without the real questions in training: {before['accuracy']:.3f}, macro-F1 {before['macro_f1']:.3f})")
        print(f"          by language { {k: v['accuracy'] for k, v in now['by_language'].items()} }")
        print(f"          auto-routed {survey_report['test_selective']['auto_routed_share']:.0%} at accuracy"
              f" {survey_report['test_selective']['auto_routed_accuracy']:.3f}")
    print(f"saved {config.MODEL_PATH.name} and {config.METRICS_PATH.name}")

    from ml import letter_pairs        # 6. the text check learns from the same data
    letter_pairs.main()
    return metrics


if __name__ == "__main__":
    main()
