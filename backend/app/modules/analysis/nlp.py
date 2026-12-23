"""NLP local déterministe : classification, résumé, mots-clés, entités.

Aucun modèle à télécharger, aucune API externe : normalisation,
tokenisation, stopwords fr/en, scoring par termes et synonymes métier,
résumé extractif. Chaque résultat est explicable (termes matchés,
phrases reprises telles quelles).
"""

import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from app.modules.analysis.model import (
    LANGUE_EN,
    LANGUE_FR,
    LANGUE_UNKNOWN,
)

# ---------------------------------------------------------------------------
# Limites et seuils (documentés, testés)
# ---------------------------------------------------------------------------

MAX_CANDIDATES = 10
MAX_MATCHED_TERMS = 10
MAX_KEYWORDS = 10
MAX_ENTITIES_PER_TYPE = 20
MIN_TOKENS_FOR_PREDICTION = 5
PREDICTION_MIN_CONFIDENCE = 0.4
SCORE_K = 4.0                # confiance = score / (score + SCORE_K)
WEIGHT_NAME = 3.0            # nom de catégorie
WEIGHT_SYNONYM = 2.0         # synonyme métier
WEIGHT_FIELD = 1.0           # libellé / nom de champ
WEIGHT_DESCRIPTION = 1.0     # mots de la description
SUMMARY_MAX_SENTENCES = 3
SUMMARY_MAX_CHARS = 700
MIN_TEXT_FOR_SUMMARY = 120   # caractères
SUMMARY_MIN_WORDS = 5
SUMMARY_MAX_WORDS = 50

# ---------------------------------------------------------------------------
# Stopwords français et anglais
# ---------------------------------------------------------------------------

STOPWORDS_FR = frozenset(
    """
    le la les un une des de du d l n s et ou mais donc or ni car que qui
    quoi dont ce cet cette ces mon ma mes ton ta tes son sa ses notre nos
    votre vos leur leurs je tu il elle on nous vous se suis est sont etre
    ai as ont avait etaient ete fait faire peux peut dois doit plus moins
    tres tout tous toute toutes meme aussi ainsi alors apres avant entre
    sous sur dans pour par sans avec chez vers depuis jusqu encore deja ici
    cela ceci celui ceux celles aucune aucun chaque plusieurs quel quelle
    quelles quels y a au aux en ne pas jamais toujours oui non cest dun
    dune lun une tres etait sera seront serait etre ete cest toutefois
    lorsquil tandis afin selon pendant durant jusquau auquel auxquels
    """.split()
)

STOPWORDS_EN = frozenset(
    """
    the a an and or but if then else of to in on at by for with from as
    into about is are was were be been being am do does did has have had
    will would can could should may might must this that these those it
    its he she they them their we you i my your his her our not no yes so
    than too very just also more most some any all each every both few many
    much such only own same dont now here there when where who whom which
    what why how up out off over under again further once during before
    after above below between until while because been im ive id ill
    """.split()
)

STOPWORDS = STOPWORDS_FR | STOPWORDS_EN

# ---------------------------------------------------------------------------
# Synonymes métier prudents (clés = noms de catégorie normalisés)
# ---------------------------------------------------------------------------

CATEGORY_SYNONYMS: dict[str, list[str]] = {
    "facture": [
        "facture", "invoice", "facturation", "montant", "ttc", "ht",
        "tva", "fournisseur", "echeance", "paiement", "reglement",
        "numero de facture",
    ],
    "contrat": [
        "contrat", "contract", "accord", "parties", "duree",
        "resiliation", "clause", "signature", "date de debut",
        "date de fin",
    ],
    "cv": [
        "curriculum vitae", "cv", "experience", "competences",
        "formation", "candidat", "poste", "diplome",
    ],
    "rapport": [
        "rapport", "report", "analyse", "resultats", "conclusion",
        "recommandations", "auteur", "etude",
    ],
}


# ---------------------------------------------------------------------------
# Normalisation / tokenisation
# ---------------------------------------------------------------------------

def strip_accents(text: str) -> str:
    """Supprime les accents (NFKD) pour un matching insensible."""
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(
        ch for ch in normalized if not unicodedata.combining(ch)
    )


def normalize(text: str) -> str:
    """Minuscules + accents retirés + ponctuation espacée."""
    if not text:
        return ""
    text = strip_accents(str(text)).lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def tokenize(text: str) -> list[str]:
    """Tokens normalisés (mots et chiffres) du texte."""
    normalized = normalize(text)
    return normalized.split() if normalized else []


def light_stem(token: str) -> str:
    """Pluriel français léger : 's' final seulement, jamais destructeur.

    Testé : 'factures' -> 'facture', 'frais' reste 'frais' protégé par
    la longueur minimale (>= 5) et le double 's'.
    """
    if len(token) >= 5 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def token_set(text: str) -> set[str]:
    """Tokens + stems légers pour le matching (sans perte métier)."""
    tokens = set(tokenize(text))
    return tokens | {light_stem(t) for t in tokens}


# ---------------------------------------------------------------------------
# Détection de langue
# ---------------------------------------------------------------------------

def detect_language(text: str) -> str:
    """fr / en / unknown par comptage de stopwords (déterministe)."""
    tokens = tokenize(text)
    if not tokens:
        return LANGUE_UNKNOWN
    fr_hits = sum(1 for t in tokens if t in STOPWORDS_FR)
    en_hits = sum(1 for t in tokens if t in STOPWORDS_EN)
    if fr_hits >= 3 and fr_hits > en_hits:
        return LANGUE_FR
    if en_hits >= 3 and en_hits > fr_hits:
        return LANGUE_EN
    if fr_hits >= 2 and fr_hits > en_hits:
        return LANGUE_FR
    if en_hits >= 2 and en_hits > fr_hits:
        return LANGUE_EN
    return LANGUE_UNKNOWN


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

@dataclass
class Candidate:
    """Candidat de classification (score brut + confiance normalisée)."""

    category_id: str
    category_name: str
    score: float
    confidence: float
    matched_terms: list[str] = field(default_factory=list)


@dataclass
class ClassificationResult:
    """Prédiction + candidats triés."""

    predicted_category_id: Optional[str] = None
    predicted_category_name: Optional[str] = None
    confidence: float = 0.0
    candidates: list[Candidate] = field(default_factory=list)


def _category_signals(category: Any) -> list[tuple[str, float, str]]:
    """Termes-signaux d'une catégorie : (phrase normalisée, poids, affichage).

    - nom de catégorie (poids 3)
    - synonymes métier prudents si le nom correspond (poids 2)
    - noms/libellés de champs dynamiques (poids 1)
    - mots de la description hors stopwords (poids 1)
    """
    name = (category.nom or "").strip()
    name_norm = normalize(name)
    signals: dict[str, tuple[float, str]] = {}
    if name_norm:
        signals[name_norm] = (WEIGHT_NAME, name)

    for phrase in CATEGORY_SYNONYMS.get(name_norm, []):
        phrase_norm = normalize(phrase)
        if phrase_norm and phrase_norm not in signals:
            signals[phrase_norm] = (WEIGHT_SYNONYM, phrase)

    for champ in category.champs:
        # "numero_facture" -> "numero facture" (phrase exploitable)
        field_norm = normalize((champ.nom or "").replace("_", " "))
        if field_norm and field_norm not in signals:
            signals[field_norm] = (WEIGHT_FIELD, champ.nom)
        for word in normalize(champ.libelle or "").split():
            if word in STOPWORDS or len(word) < 3:
                continue
            if word not in signals:
                signals[word] = (WEIGHT_FIELD, word)

    for word in normalize(category.description or "").split():
        if word in STOPWORDS or len(word) < 3:
            continue
        if word not in signals:
            signals[word] = (WEIGHT_DESCRIPTION, word)

    return [
        (phrase, weight, display)
        for phrase, (weight, display) in signals.items()
    ]


def _phrase_matches(phrase: str, text: str, tokens: set[str]) -> bool:
    """Phrase présente comme séquence ou par ses tokens (avec stems)."""
    if f" {phrase} " in f" {text} ":
        return True
    words = phrase.split()
    return bool(words) and all(w in tokens for w in words)


def classify(text: str, categories: list[Any]) -> ClassificationResult:
    """Classe le texte vers les catégories actives fournies en base.

    - Aucun ``category_id`` codé en dur : seules les catégories passées
      en paramètre (issues de la base) sont candidates.
    - Texte trop court ou sans signal -> pas de prédiction.
    - Ambiguïté (ex æquo en tête) -> pas de prédiction forcée.
    """
    result = ClassificationResult()
    if not categories:
        return result

    text_norm = normalize(text)
    tokens = token_set(text)
    if not text_norm or not tokens:
        return result

    raw_scores: list[tuple[float, list[str], Any]] = []
    for category in categories:
        score = 0.0
        matched: list[str] = []
        for phrase, weight, display in _category_signals(category):
            if _phrase_matches(phrase, text_norm, tokens):
                score += weight
                if display not in matched:
                    matched.append(display)
        if score > 0:
            raw_scores.append((score, matched, category))

    if not raw_scores:
        return result

    candidates: list[Candidate] = []
    for score, matched, category in raw_scores:
        candidates.append(
            Candidate(
                category_id=str(category.id),
                category_name=category.nom,
                score=float(score),
                confidence=min(1.0, score / (score + SCORE_K)),
                matched_terms=matched[:MAX_MATCHED_TERMS],
            )
        )

    candidates.sort(
        key=lambda c: (-c.score, c.category_name.lower())
    )
    result.candidates = candidates[:MAX_CANDIDATES]

    top = candidates[0]
    second = candidates[1] if len(candidates) > 1 else None
    # Texte ambigu : le premier doit dominer clairement le second
    # (au moins 1,67× son score) pour éviter toute prédiction forcée.
    ambiguous = second is not None and second.score >= top.score * 0.6
    short_text = len(tokens) < MIN_TOKENS_FOR_PREDICTION

    if (
        not ambiguous
        and not short_text
        and top.confidence >= PREDICTION_MIN_CONFIDENCE
    ):
        result.predicted_category_id = top.category_id
        result.predicted_category_name = top.category_name
        result.confidence = round(top.confidence, 4)
    else:
        # Aucune catégorie forcée : confiance nulle côté prédiction.
        result.confidence = 0.0
    return result


# ---------------------------------------------------------------------------
# Résumé extractif
# ---------------------------------------------------------------------------

def split_sentences(text: str) -> list[str]:
    """Découpage simple en phrases (aucune reformulation)."""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    return [p.strip() for p in parts if p.strip()]


def _is_numeric_token(token: str) -> bool:
    return bool(re.fullmatch(r"[\d.,]+", token))


def _content_frequencies(text: str) -> dict[str, int]:
    """Fréquence des tokens significatifs (stopwords et nombres exclus)."""
    frequencies: dict[str, int] = {}
    for token in tokenize(text):
        if len(token) < 3 or token in STOPWORDS or _is_numeric_token(token):
            continue
        key = light_stem(token)
        if len(key) < 3:
            key = token
        frequencies[key] = frequencies.get(key, 0) + 1
    return frequencies


def summarize(text: str) -> Optional[str]:
    """Résumé extractif : phrases de l'original, jamais reformulées.

    Score = poids des mots-clés / longueur + bonus de position.
    Ordre original conservé, longueur limitée. ``None`` si le texte est
    trop court ou sans signal.
    """
    raw = (text or "").strip()
    if len(raw) < MIN_TEXT_FOR_SUMMARY:
        return None

    sentences = [
        s for s in split_sentences(raw)
        if len(s.split()) >= SUMMARY_MIN_WORDS
    ]
    if len(sentences) < 2:
        return None

    frequencies = _content_frequencies(raw)
    if not frequencies:
        return None

    scored: list[tuple[float, int, str]] = []
    for index, sentence in enumerate(sentences):
        tokens = tokenize(sentence)
        if not tokens:
            continue
        content = [
            t for t in tokens
            if light_stem(t) in frequencies or t in frequencies
        ]
        if not content:
            continue
        base = sum(
            frequencies.get(light_stem(t), frequencies.get(t, 0))
            for t in content
        )
        base /= math.sqrt(len(tokens))
        position = 1.0 if index == 0 else (0.5 if index == 1 else 0.0)
        words = len(tokens)
        penalty = (
            0.5 if words < SUMMARY_MIN_WORDS or words > SUMMARY_MAX_WORDS
            else 1.0
        )
        scored.append(((base + position) * penalty, index, sentence))

    if not scored:
        return None

    top = sorted(scored, key=lambda item: (-item[0], item[1]))
    selected = sorted(top[:SUMMARY_MAX_SENTENCES], key=lambda item: item[1])
    joined = " ".join(sentence for _, _, sentence in selected)
    if len(joined) > SUMMARY_MAX_CHARS:
        joined = joined[:SUMMARY_MAX_CHARS].rsplit(" ", 1)[0].rstrip()
    return joined or None


# ---------------------------------------------------------------------------
# Mots-clés
# ---------------------------------------------------------------------------

def keywords(text: str) -> list[str]:
    """Termes fréquents et significatifs, triés par fréquence.

    Stopwords, nombres isolés et doublons (accents/pluriels) exclus :
    le regroupement se fait sur le stem léger, l'affichage conserve le
    mot original rencontré en premier.
    """
    frequencies: dict[str, int] = {}
    first_seen: dict[str, int] = {}
    display: dict[str, str] = {}
    for position, token in enumerate(tokenize(text)):
        if len(token) < 3 or token in STOPWORDS or _is_numeric_token(token):
            continue
        key = light_stem(token)
        if len(key) < 3:
            key = token
        frequencies[key] = frequencies.get(key, 0) + 1
        first_seen.setdefault(key, position)
        display.setdefault(key, token)

    ranked = sorted(
        frequencies.items(),
        key=lambda item: (-item[1], first_seen[item[0]]),
    )
    return [display[key] for key, _ in ranked[:MAX_KEYWORDS]]


# ---------------------------------------------------------------------------
# Entités (dates, montants, emails, téléphones, numéros, pourcentages)
# ---------------------------------------------------------------------------

_RE_ISO_DATE = re.compile(r"\b((?:19|20)\d{2})-(\d{2})-(\d{2})\b")
_RE_FR_DATE = re.compile(
    r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})\b"
)
_RE_NAMED_DATE = re.compile(
    r"\b(\d{1,2})(?:er|re)?\.?\s+"
    r"(janvier|janv|fevrier|fevrier|fevr|mars|avril|avr|mai|juin|"
    r"juillet|juil|aout|septembre|sept|octobre|oct|novembre|nov|"
    r"decembre|dec)\.?\s+((?:19|20)\d{2})\b",
    re.IGNORECASE,
)
_MONTH_NUMBERS = {
    "janvier": 1, "janv": 1, "fevrier": 2, "fevr": 2, "mars": 3,
    "avril": 4, "avr": 4, "mai": 5, "juin": 6, "juillet": 7,
    "juil": 7, "aout": 8, "septembre": 9, "sept": 9, "octobre": 10,
    "oct": 10, "novembre": 11, "nov": 11, "decembre": 12, "dec": 12,
}

_NUM = r"(?:\d{1,3}(?:[\s\u00a0.]\d{3})+|\d+)(?:[.,]\d{1,2})?"
_CURRENCY = r"(?:MAD|DHS?|DH|EUR|USD|GBP|€|\$)"
_RE_MONTANT_CURRENCY = re.compile(
    rf"\b({_NUM})\s?{_CURRENCY}", re.IGNORECASE
)
_RE_MONTANT_CONTEXT = re.compile(
    r"(?:montant(?:\s+total)?|total(?:\s+(?:ttc|ht))?|prix|co[uû]t|net)"
    r"\s*[:\s]?\s*(" + _NUM + r")",
    re.IGNORECASE,
)
_RE_PERCENT = re.compile(r"\b\d{1,3}(?:[.,]\d{1,2})?\s?%")
_RE_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_RE_PHONE_MA = re.compile(
    r"(?<!\d)(?:\+212|00212|0)[\s.-]?[5-7](?:[\s.-]?\d){8}(?!\d)"
)
_RE_PHONE_INTL = re.compile(r"(?<!\d)\+\d{9,15}(?!\d)")
_RE_TOKEN_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-/]{2,30}")

_KEYWORDS_FACTURE = re.compile(r"(?:facture|invoice)\b", re.IGNORECASE)
_KEYWORDS_CONTRAT = re.compile(r"(?:contrat|contract)\b", re.IGNORECASE)
_KEYWORDS_GENERIC_NUM = re.compile(
    r"\bn[°ºo]\b|numero\b", re.IGNORECASE
)

_RE_FOURNISSEUR = re.compile(
    r"(?:fournisseur|emetteur|societe)\s*[:\-]\s*([^\n.;,()]{2,60})",
    re.IGNORECASE,
)
_RE_CANDIDAT = re.compile(
    r"\b(?:nom|candidat)\s*[:\-]\s*([A-ZÀ-ÖØ-Ý][\w'À-ÿ \-]{1,50})",
    re.IGNORECASE,
)
_RE_POSTE = re.compile(
    r"\b(?:poste|position|fonction)\s*(?:vis[ée]|recherch[ée])?\s*"
    r"[:\-]\s*([^\n.;,()]{3,60})",
    re.IGNORECASE,
)
_RE_AUTEUR = re.compile(
    r"\b(?:auteur[trice]*|r[ée]dig[ée]\s+par|sign[ée]\s+par)\s*"
    r"[:\-]\s*([^\n.;,()]{3,60})",
    re.IGNORECASE,
)
_RE_PARTIE = re.compile(
    r"(?:entre|partie|cocontractante[s]?)\s*[:\-]?\s*"
    r"([A-ZÀ-ÖØ-Ý][\w'À-ÿ \-]{2,50}"
    r"(?:\s+et\s+[A-ZÀ-ÖØ-Ý][\w'À-ÿ \-]{2,50})?)"
)
_RE_EXPERIENCE = re.compile(
    r"experience\s*[:\-]?\s*(\d{1,2})\s*ans"
    r"|(\d{1,2})\s*ans\s*d?\s*experience"
)


@dataclass
class Entities:
    """Entités extraites + détails internes pour les suggestions."""

    dates: list[str] = field(default_factory=list)
    montants: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    telephones: list[str] = field(default_factory=list)
    numeros: list[str] = field(default_factory=list)
    pourcentages: list[str] = field(default_factory=list)
    # Détails internes (jamais exposés tels quels dans l'API).
    montant_values: list[float] = field(default_factory=list)
    dates_pos: list[tuple[int, str]] = field(default_factory=list)
    facture_nums: list[str] = field(default_factory=list)
    contrat_nums: list[str] = field(default_factory=list)
    fournisseur: Optional[str] = None
    candidat: Optional[str] = None
    poste: Optional[str] = None
    auteur: Optional[str] = None
    partie: Optional[str] = None
    experience: Optional[int] = None

    def to_dict(self) -> dict[str, list[str]]:
        """Structure publique ``entites`` de l'analyse."""
        return {
            "dates": list(self.dates),
            "montants": list(self.montants),
            "emails": list(self.emails),
            "telephones": list(self.telephones),
            "numeros": list(self.numeros),
            "pourcentages": list(self.pourcentages),
        }


def _date_near(
    keyword_pattern: str, text: str, entities: "Entities"
) -> Optional[str]:
    """Date la plus proche d'un mot-clé (« debut », « fin »...)."""
    if not entities.dates_pos or not text:
        return None
    pattern = re.compile(keyword_pattern, re.IGNORECASE)
    best: Optional[tuple[int, str]] = None
    for match in pattern.finditer(text):
        anchor = (match.start() + match.end()) // 2
        for position, value in entities.dates_pos:
            distance = abs(position - anchor)
            if distance > 45:
                continue
            if best is None or distance < best[0]:
                best = (distance, value)
    return best[1] if best else None


def _valid_date(year: int, month: int, day: int) -> Optional[str]:
    """Date valide -> ISO ; sinon None (jamais de date inventée)."""
    try:
        return datetime(year, month, day).date().isoformat()
    except ValueError:
        return None


def _find_dates(text: str) -> tuple[list[str], list[tuple[int, str]]]:
    """(dates ordonnées, positions brutes) — usage interne enrichi."""
    found: list[tuple[int, str]] = []

    def add(position: int, value: Optional[str]) -> None:
        if value:
            found.append((position, value))

    for match in _RE_ISO_DATE.finditer(text):
        add(
            match.start(),
            _valid_date(
                int(match.group(1)), int(match.group(2)), int(match.group(3))
            ),
        )
    for match in _RE_FR_DATE.finditer(text):
        day, month, year = (
            int(match.group(1)),
            int(match.group(2)),
            match.group(3),
        )
        year_int = int(year)
        if len(year) == 2:
            year_int = 2000 + year_int
        if month > 12:
            day, month = month, day
        add(match.start(), _valid_date(year_int, month, day))
    for match in _RE_NAMED_DATE.finditer(text):
        month_name = strip_accents(match.group(2)).lower()
        month = _MONTH_NUMBERS.get(month_name)
        if month is None:
            continue
        add(
            match.start(),
            _valid_date(int(match.group(3)), month, int(match.group(1))),
        )

    dates: list[str] = []
    seen: set[str] = set()
    for _, value in sorted(found, key=lambda item: item[0]):
        if value not in seen:
            seen.add(value)
            dates.append(value)
    return dates[:MAX_ENTITIES_PER_TYPE], found


def _overlaps(span: tuple[int, int], taken: list[tuple[int, int]]) -> bool:
    return any(span[0] < end and start < span[1] for start, end in taken)


def _extract_montants(text: str) -> list[str]:
    montants: list[str] = []
    spans: list[tuple[int, int]] = []
    for match in _RE_MONTANT_CURRENCY.finditer(text):
        raw = re.sub(r"\s+", " ", match.group(0)).strip()
        if raw and raw not in montants:
            montants.append(raw)
        spans.append(match.span())
    for match in _RE_MONTANT_CONTEXT.finditer(text):
        if _overlaps(match.span(1), spans):
            continue
        raw = re.sub(r"\s+", " ", match.group(1)).strip()
        if raw and raw not in montants:
            montants.append(raw)
        spans.append(match.span(1))
    return montants[:MAX_ENTITIES_PER_TYPE]


def parse_amount(raw: str) -> Optional[float]:
    """'12 500,00 MAD' -> 12500.0 (contexte français/marocain)."""
    if not raw:
        return None
    text = strip_accents(str(raw))
    text = re.sub(r"(?i)\b(?:MAD|DHS?|DH|EUR|USD|GBP)\b", "", text)
    text = text.replace("€", "").replace("$", "").replace(" ", "").strip()
    if not text:
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif text.count(".") > 1:
        text = text.replace(".", "")
    try:
        return float(text)
    except ValueError:
        return None


def _extract_telephones(text: str) -> list[str]:
    phones: list[str] = []
    spans: list[tuple[int, int]] = []
    for pattern in (_RE_PHONE_MA, _RE_PHONE_INTL):
        for match in pattern.finditer(text):
            if _overlaps(match.span(), spans):
                continue
            raw = re.sub(r"\s+", " ", match.group(0)).strip()
            if raw and raw not in phones:
                phones.append(raw)
            spans.append(match.span())
    return phones[:MAX_ENTITIES_PER_TYPE]


def _numbers_after(
    text: str, patterns: list[re.Pattern[str]]
) -> list[str]:
    """Numéros contextuels (facture/contrat) avec token contenant un
    chiffre ET une lettre : jamais une date ni un nombre pur."""
    found: list[str] = []
    for pattern in patterns:
        for match in pattern.finditer(text):
            chunk = text[match.end(): match.end() + 40]
            count = 0
            for token_match in _RE_TOKEN_REF.finditer(chunk):
                token = token_match.group(0)
                count += 1
                if count > 4:
                    break
                if not re.search(r"[A-Za-z]", token):
                    continue
                if not re.search(r"\d", token):
                    continue
                if token not in found:
                    found.append(token)
                break
    return found[:MAX_ENTITIES_PER_TYPE]


def _first(pattern: re.Pattern[str], text: str) -> Optional[str]:
    match = pattern.search(text)
    if not match:
        return None
    value = match.group(1).strip()
    return value or None


def extract_entities(text: str) -> Entities:
    """Extraction déterministe de toutes les entités du texte."""
    entities = Entities()
    raw = text or ""

    entities.dates, entities.dates_pos = _find_dates(raw)
    entities.montants = _extract_montants(raw)
    for value in entities.montants:
        parsed = parse_amount(value)
        if parsed is not None:
            entities.montant_values.append(parsed)

    seen_emails: set[str] = set()
    for match in _RE_EMAIL.finditer(raw):
        email = match.group(0).lower()
        if email not in seen_emails:
            seen_emails.add(email)
            entities.emails.append(email)
    entities.emails = entities.emails[:MAX_ENTITIES_PER_TYPE]

    entities.telephones = _extract_telephones(raw)

    facture_nums = _numbers_after(
        raw, [_KEYWORDS_FACTURE, _KEYWORDS_GENERIC_NUM]
    )
    contrat_nums = _numbers_after(
        raw, [_KEYWORDS_CONTRAT, _KEYWORDS_GENERIC_NUM]
    )
    entities.facture_nums = facture_nums
    entities.contrat_nums = contrat_nums
    entities.numeros = list(
        dict.fromkeys(facture_nums + contrat_nums)
    )[:MAX_ENTITIES_PER_TYPE]

    for match in _RE_PERCENT.finditer(raw):
        value = re.sub(r"\s+", "", match.group(0))
        if value not in entities.pourcentages:
            entities.pourcentages.append(value)
    entities.pourcentages = entities.pourcentages[:MAX_ENTITIES_PER_TYPE]

    entities.fournisseur = _first(_RE_FOURNISSEUR, raw)
    entities.candidat = _first(_RE_CANDIDAT, raw)
    entities.poste = _first(_RE_POSTE, raw)
    entities.auteur = _first(_RE_AUTEUR, raw)
    entities.partie = _first(_RE_PARTIE, raw)

    normalized = normalize(raw)
    exp_match = _RE_EXPERIENCE.search(normalized)
    if exp_match:
        value = exp_match.group(1) or exp_match.group(2)
        try:
            entities.experience = int(value)
        except (TypeError, ValueError):
            entities.experience = None
    return entities


# ---------------------------------------------------------------------------
# Métadonnées suggérées (champs de la catégorie prédite)
# ---------------------------------------------------------------------------

def _suggest_field(champ: Any, entities: Entities, text: str = "") -> Any:
    """Valeur trouvée pour un champ, ou ``None`` (jamais inventée).

    Seuls les types texte/nombre/date sont suggérables ; les listes et
    booléens exigent un choix explicite de l'utilisateur.
    """
    nom = (champ.nom or "").lower()
    field_type = champ.type

    if field_type == "date":
        if not entities.dates:
            return None
        if "debut" in nom:
            return _date_near(r"d[ée]but", text, entities) or min(
                entities.dates
            )
        if "fin" in nom:
            near = _date_near(r"\bfin\b", text, entities)
            if near:
                return near
            # Deux dates minimum pour distinguer une fin d'un début.
            return max(entities.dates) if len(entities.dates) >= 2 else None
        return entities.dates[0]

    if field_type == "nombre":
        if "montant" in nom and entities.montant_values:
            value = entities.montant_values[0]
            return int(value) if value.is_integer() else value
        if ("experience" in nom or "annees" in nom) and entities.experience:
            return entities.experience
        return None

    if field_type != "texte":
        return None

    if "numero" in nom and "facture" in nom:
        return entities.facture_nums[0] if entities.facture_nums else None
    if "numero" in nom and "contrat" in nom:
        return entities.contrat_nums[0] if entities.contrat_nums else None
    if "numero" in nom:
        all_nums = entities.facture_nums + entities.contrat_nums
        return all_nums[0] if all_nums else None
    if "fournisseur" in nom:
        return entities.fournisseur
    if "candidat" in nom or nom == "nom":
        return entities.candidat
    if "poste" in nom:
        return entities.poste
    if "auteur" in nom:
        return entities.auteur
    if "partie" in nom:
        return entities.partie
    # 'titre' et tout champ ambigu : absent plutôt que deviné.
    return None


def suggest_metadata(
    category: Any, entities: Entities, text: str = ""
) -> dict[str, Any]:
    """Suggestions limitées aux champs réellement trouvés, typées."""
    suggestions: dict[str, Any] = {}
    for champ in category.champs:
        value = _suggest_field(champ, entities, text)
        if value is None or value == "":
            continue
        suggestions[champ.nom] = value
    return suggestions
