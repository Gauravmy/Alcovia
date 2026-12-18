"""Keyword search over FAQs. Deliberately simple and explainable.

- Older versions of the same question (F002 vs F017, F003 vs F018) are dropped:
  only the most recently updated answer is ever shown.
- An entry is returned only if it genuinely shares terms with the query;
  no match means an empty list, never a "closest" guess.
"""

import re

MAX_RESULTS = 5

_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "do", "does", "did", "i", "my", "me", "we", "our",
    "you", "your", "he", "she", "his", "her", "they", "their", "it", "its", "to", "of", "in", "on", "for",
    "at", "by", "with", "from", "and", "or", "if", "can", "could", "would", "should", "will", "what", "when",
    "where", "which", "who", "how", "why", "there", "this", "that", "any", "about", "get", "much", "many",
    "please", "tell", "know", "want", "need", "have", "has", "so", "as", "up", "not", "no",
}

# A few everyday phrasings mapped onto the words the FAQ itself uses.
_SYNONYMS = {
    "program": "programme",
    "move": "reschedule", "postpone": "reschedule", "shift": "reschedule", "rescheduling": "reschedule",
    "duration": "long", "length": "long", "minute": "long", "minutes": "long",
    "holiday": "break", "vacation": "break",
    "pay": "payment", "fee": "payment", "fees": "payment", "cost": "payment", "price": "payment",
    "money": "refund",
    "kid": "child", "children": "child", "sibling": "child", "brother": "child", "sister": "child",
    "mentors": "mentor", "sessions": "session", "workshops": "workshop",
}


def tokenize(text: str) -> set[str]:
    tokens = set()
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if word in _STOPWORDS:
            continue
        word = _SYNONYMS.get(word, word)
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = _SYNONYMS.get(word[:-1], word[:-1])
        tokens.add(word)
    return tokens


def _question_key(question: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", question.lower()))


def latest_versions(faqs: list[dict]) -> list[dict]:
    """Keep only the newest entry for each distinct question (ISO dates sort as strings)."""
    newest: dict[str, dict] = {}
    for faq in faqs:
        key = _question_key(faq.get("question", ""))
        if key not in newest or str(faq.get("updated_at", "")) > str(newest[key].get("updated_at", "")):
            newest[key] = faq
    return list(newest.values())


def search(faqs: list[dict], query: str) -> list[dict]:
    """Rank FAQs by overlap with the query. Question matches weigh more than answer matches."""
    query_tokens = tokenize(query)
    if not query_tokens:
        return []
    scored = []
    for faq in faqs:
        question_tokens = tokenize(faq.get("question", ""))
        answer_tokens = tokenize(faq.get("answer", "")) | tokenize(faq.get("category", ""))
        in_question = query_tokens & question_tokens
        in_answer = (query_tokens & answer_tokens) - in_question
        # Relevant if it shares a term with the question, or covers at least half the query in its answer.
        if not in_question and len(in_answer) * 2 < len(query_tokens):
            continue
        score = 3 * len(in_question) + len(in_answer)
        scored.append((score, faq))
    # Two stable sorts: best score first, and newest first among equal scores.
    scored.sort(key=lambda item: str(item[1].get("updated_at", "")), reverse=True)
    scored.sort(key=lambda item: item[0], reverse=True)
    if not scored:
        return []
    # Drop weak tail matches (e.g. sharing only the word "session") when a strong match exists.
    best = scored[0][0]
    return [faq for score, faq in scored if score * 2 >= best][:MAX_RESULTS]
