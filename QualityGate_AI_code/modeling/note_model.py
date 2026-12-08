"""The TF-IDF defect-type classifier for inspectors' notes."""
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

import config
from modeling.evaluation import evaluate_classifier


def train_note_model(train_frame):
    model = Pipeline([
        ("vectorise", TfidfVectorizer(ngram_range=config.TFIDF_NGRAM_RANGE, min_df=config.TFIDF_MIN_DF,
                                      sublinear_tf=True, stop_words="english")),
        ("classify", LogisticRegression(max_iter=config.LOGISTIC_MAX_ITER, class_weight="balanced",
                                        random_state=config.RANDOM_STATE)),
    ])
    model.fit(train_frame["note_text"].fillna("").astype(str), train_frame["defect_type"].astype(str))
    return model


def evaluate_note_model(model, eval_frame):
    metrics = evaluate_classifier(model, eval_frame["note_text"].fillna("").astype(str),
                                  eval_frame["defect_type"].astype(str))
    if metrics["macro_f1"] < config.MIN_NOTE_MACRO_F1:
        raise ValueError(f"Note model reached macro F1 {metrics['macro_f1']}, "
                         f"below the minimum {config.MIN_NOTE_MACRO_F1}")
    return metrics


def classify_note(model, note_text):
    probabilities = model.predict_proba([note_text or ""])[0]
    classes = [str(label) for label in model.classes_]
    best_index = 0
    for index, value in enumerate(probabilities):
        if value > probabilities[best_index]:
            best_index = index
    confidence = round(float(probabilities[best_index]), 4)
    defect_type = classes[best_index] if confidence >= config.NOTE_MIN_CONFIDENCE else config.UNCLEAR_TYPE
    return {"defect_type": defect_type, "confidence": confidence}
