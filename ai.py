"""Department: TF-IDF + Naive Bayes. Priority: keyword rules. Duplicates: cosine similarity."""
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import make_pipeline

DATA = {
    "IT": ["computer not working", "laptop is slow", "internet is down", "wifi not connecting",
           "cannot login to email", "password reset", "printer not printing", "software crashes",
           "monitor screen black", "server error"],
    "HR": ["leave request not approved", "attendance marked wrong", "colleague behaviour problem",
           "need experience letter", "shift timing issue", "holiday list not shared",
           "id card not issued", "training not provided", "manager is rude", "joining documents pending"],
    "Maintenance": ["ac not cooling", "fan not working", "water leakage washroom", "broken chair",
                    "light bulb fused", "door lock damaged", "office not cleaned", "lift stopped",
                    "water cooler broken", "electric switch sparking"],
    "Finance": ["salary not credited", "reimbursement pending", "wrong tax deduction",
                "payslip not received", "bonus incorrect", "invoice payment delayed",
                "travel expense not paid", "pf amount mismatch", "advance payment", "overtime pay missing"],
}
DEPARTMENTS = list(DATA)
model = make_pipeline(TfidfVectorizer(ngram_range=(1, 2)), MultinomialNB(alpha=0.3))
model.fit([t for v in DATA.values() for t in v], [d for d, v in DATA.items() for _ in v])


def classify(text):
    text = text.lower()
    if any(w in text for w in ("urgent", "fire", "spark", "shock", "down", "leak",
                               "not working", "stopped", "salary not")):
        priority = "High"
    elif any(w in text for w in ("request", "suggestion", "letter", "holiday")):
        priority = "Low"
    else:
        priority = "Medium"
    return model.predict([text])[0], priority


def find_duplicate(text, others):
    """others: list of (id, text). Returns the id of a very similar complaint, or None."""
    if not others:
        return None
    matrix = TfidfVectorizer().fit_transform([text] + [t for _, t in others])
    scores = cosine_similarity(matrix[0], matrix[1:])[0]
    best = scores.argmax()
    return others[best][0] if scores[best] > 0.5 else None
