"""Tests pour analysis/nlp.py (Sprint 4) — NLP local déterministe."""

from app.modules.analysis import nlp
from app.modules.categories.model import Category, CategoryField


def make_category(cid, nom, description, champs):
    return Category(
        id=cid,
        nom=nom,
        nom_normalise=nom.lower(),
        description=description,
        couleur=None,
        icone=None,
        champs=[CategoryField.from_dict(c) for c in champs],
        actif=True,
        date_creation=None,
        date_modification=None,
    )


CATEGORIES = [
    make_category(
        "cat-facture",
        "Facture",
        "Factures fournisseurs et clients",
        [
            {"nom": "numero_facture", "libelle": "Numero de facture",
             "type": "texte", "requis": True},
            {"nom": "date_facture", "libelle": "Date de facture",
             "type": "date", "requis": True},
            {"nom": "montant_total", "libelle": "Montant total TTC",
             "type": "nombre", "requis": True},
            {"nom": "fournisseur", "libelle": "Fournisseur",
             "type": "texte", "requis": False},
        ],
    ),
    make_category(
        "cat-contrat",
        "Contrat",
        "Contrats et accords",
        [
            {"nom": "numero_contrat", "libelle": "Numero de contrat",
             "type": "texte", "requis": True},
            {"nom": "date_debut", "libelle": "Date de debut",
             "type": "date", "requis": True},
            {"nom": "date_fin", "libelle": "Date de fin",
             "type": "date", "requis": False},
            {"nom": "partie", "libelle": "Partie cocontractante",
             "type": "texte", "requis": False},
        ],
    ),
    make_category(
        "cat-cv",
        "CV",
        "CV et candidatures",
        [
            {"nom": "candidat", "libelle": "Nom du candidat",
             "type": "texte", "requis": True},
            {"nom": "poste", "libelle": "Poste vise",
             "type": "texte", "requis": True},
            {"nom": "annees_experience", "libelle": "Annees experience",
             "type": "nombre", "requis": False},
        ],
    ),
    make_category(
        "cat-rapport",
        "Rapport",
        "Rapports internes",
        [
            {"nom": "titre", "libelle": "Titre du rapport",
             "type": "texte", "requis": True},
            {"nom": "auteur", "libelle": "Auteur",
             "type": "texte", "requis": True},
            {"nom": "date_rapport", "libelle": "Date du rapport",
             "type": "date", "requis": True},
        ],
    ),
]

FACTURE_TEXT = (
    "Facture N° FAC-2024-007 du 15/03/2024. Fournisseur : Atlas "
    "Services. Montant total TTC : 12 500,00 MAD. TVA 20 %. Contact : "
    "facture@atlas.ma ou +212 612 345 678. Paiement a 30 jours, "
    "echeance le 2024-04-15. Ce document decrit la facture et son "
    "reglement attendu par le service comptabilite."
)

CONTRAT_TEXT = (
    "CONTRAT DE PRESTATION N° CT-2024-015 entre Atlas Services et "
    "Jean Dupont. Date de debut : 01/01/2024. Date de fin : 31/12/2024. "
    "Duree : 12 mois. Resiliation avec preavis de 30 jours. Signature "
    "des parties le 20/12/2023. Les obligations contractuelles sont "
    "detaillees en annexe."
)

CV_TEXT = (
    "Curriculum Vitae. Nom : Karim Benali. Poste : Developpeur Python. "
    "Experience : 5 ans en developpement web. Competences : Python, "
    "React, MongoDB. Formation : Diplome d'ingenieur EMSI. Contact : "
    "karim@example.com. Mobilite sur Casablanca."
)

RAPPORT_TEXT = (
    "Rapport d'activite annuel. Auteur : Sofia Bennani. Date : "
    "10/06/2024. Analyse des resultats du premier semestre. Conclusion : "
    "la croissance est de 12 %. Recommandations : renforcer la "
    "formation continue. Etude de marche realisee pour la direction."
)


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


class TestClassify:
    def test_facture_classified(self):
        result = nlp.classify(FACTURE_TEXT, CATEGORIES)
        assert result.predicted_category_id == "cat-facture"
        assert 0.0 < result.confidence <= 1.0

    def test_contrat_classified(self):
        result = nlp.classify(CONTRAT_TEXT, CATEGORIES)
        assert result.predicted_category_id == "cat-contrat"

    def test_cv_classified(self):
        result = nlp.classify(CV_TEXT, CATEGORIES)
        assert result.predicted_category_id == "cat-cv"

    def test_rapport_classified(self):
        result = nlp.classify(RAPPORT_TEXT, CATEGORIES)
        assert result.predicted_category_id == "cat-rapport"

    def test_candidates_sorted_with_confidence_and_terms(self):
        result = nlp.classify(RAPPORT_TEXT, CATEGORIES)
        assert result.candidates, "au moins un candidat attendu"
        scores = [c.score for c in result.candidates]
        assert scores == sorted(scores, reverse=True)
        for candidate in result.candidates:
            assert 0.0 <= candidate.confidence <= 1.0
            assert candidate.matched_terms
            assert candidate.category_id

    def test_ambiguous_text_is_not_forced(self):
        result = nlp.classify(
            "facture contrat analyse rapport cv test", CATEGORIES
        )
        assert result.predicted_category_id is None
        assert result.confidence == 0.0
        assert result.candidates, "les candidats restent explicables"

    def test_short_text_is_not_forced(self):
        result = nlp.classify("ok", CATEGORIES)
        assert result.predicted_category_id is None

    def test_empty_text(self):
        result = nlp.classify("", CATEGORIES)
        assert result.predicted_category_id is None
        assert result.candidates == []

    def test_no_categories(self):
        result = nlp.classify(FACTURE_TEXT, [])
        assert result.predicted_category_id is None

    def test_no_hardcoded_category_id(self):
        # Une catégorie inconnue du code ne peut pas être prédite à tort :
        # seules les catégories fournies (base) sont candidates.
        result = nlp.classify(
            FACTURE_TEXT,
            [c for c in CATEGORIES if c.id == "cat-cv"],
        )
        assert result.predicted_category_id is None


# ---------------------------------------------------------------------------
# Résumé et mots-clés
# ---------------------------------------------------------------------------


class TestSummarize:
    def test_summary_uses_only_original_sentences(self):
        summary = nlp.summarize(RAPPORT_TEXT)
        assert summary
        original_sentences = nlp.split_sentences(RAPPORT_TEXT)
        for sentence in nlp.split_sentences(summary):
            assert sentence in original_sentences

    def test_summary_none_when_too_short(self):
        assert nlp.summarize("Trop court.") is None

    def test_summary_length_limited(self):
        long_text = ". ".join(
            f"Phrase numero {i} avec des mots significatifs pour le "
            "rapport d'activite et les resultats de l'etude"
            for i in range(60)
        )
        summary = nlp.summarize(long_text)
        assert summary is None or len(summary) <= 700


class TestKeywords:
    def test_keywords_exclude_stopwords_and_numbers(self):
        keywords = nlp.keywords(FACTURE_TEXT)
        assert keywords
        for word in ("le", "la", "des", "the", "and", "12", "2024"):
            assert word not in keywords

    def test_keywords_limited_and_deduplicated(self):
        keywords = nlp.keywords(RAPPORT_TEXT * 5)
        assert len(keywords) <= 10
        assert len(keywords) == len(set(keywords))

    def test_keywords_empty_text(self):
        assert nlp.keywords("") == []


# ---------------------------------------------------------------------------
# Langue
# ---------------------------------------------------------------------------


class TestLanguage:
    def test_french(self):
        assert nlp.detect_language(FACTURE_TEXT) == "fr"

    def test_english(self):
        text = (
            "The invoice total amount is due. This report summarizes "
            "the analysis results and the recommendations for the team "
            "during the meeting with the manager."
        )
        assert nlp.detect_language(text) == "en"

    def test_unknown(self):
        assert nlp.detect_language("") == "unknown"
        assert nlp.detect_language("zzz qqq xxx") == "unknown"


# ---------------------------------------------------------------------------
# Entités
# ---------------------------------------------------------------------------


class TestEntities:
    def test_dates_iso_french_and_named(self):
        entities = nlp.extract_entities(
            "Le 15/03/2024 puis 2024-04-15 et le 1er juin 2024."
        )
        assert "2024-03-15" in entities.dates
        assert "2024-04-15" in entities.dates
        assert "2024-06-01" in entities.dates

    def test_invalid_date_rejected(self):
        entities = nlp.extract_entities("Date : 32/13/2024.")
        assert entities.dates == []

    def test_amounts_with_currency_and_context(self):
        entities = nlp.extract_entities(
            "Montant total TTC : 12 500,00 MAD. Prix : 99,9 EUR."
        )
        assert any("12 500,00 MAD" in m for m in entities.montants)
        assert any("99,9" in m for m in entities.montants)
        assert 12500.0 in entities.montant_values

    def test_emails(self):
        entities = nlp.extract_entities(
            "Contact : Facture@Atlas.ma et support@atlas.ma."
        )
        assert entities.emails == ["facture@atlas.ma", "support@atlas.ma"]

    def test_moroccan_and_international_phones(self):
        entities = nlp.extract_entities(
            "Tel : +212 612 345 678 ou 0661 23 45 67, "
            "international +33123456789."
        )
        assert any("612 345 678" in p for p in entities.telephones)
        assert any("0661" in p.replace(" ", "") for p in entities.telephones)
        assert any("+33" in p for p in entities.telephones)

    def test_phone_does_not_capture_any_number(self):
        entities = nlp.extract_entities(
            "Reference 123456 et montant 12 500 MAD."
        )
        assert entities.telephones == []

    def test_contextual_numbers(self):
        entities = nlp.extract_entities(
            "Facture N° FAC-2024-007 et contrat CT-2024-015."
        )
        assert "FAC-2024-007" in entities.numeros
        assert "CT-2024-015" in entities.numeros

    def test_percentages(self):
        entities = nlp.extract_entities("TVA 20 % et croissance 7,5%.")
        assert "20%" in entities.pourcentages
        assert "7,5%" in entities.pourcentages

    def test_no_bare_numbers_as_entities(self):
        entities = nlp.extract_entities("Année 2024, page 3, 45 jours.")
        assert entities.numeros == []
        assert entities.telephones == []


# ---------------------------------------------------------------------------
# Métadonnées suggérées
# ---------------------------------------------------------------------------


class TestSuggestedMetadata:
    def test_facture_suggestions_are_typed(self):
        entities = nlp.extract_entities(FACTURE_TEXT)
        facture = next(c for c in CATEGORIES if c.id == "cat-facture")
        suggestions = nlp.suggest_metadata(facture, entities, FACTURE_TEXT)

        assert suggestions["numero_facture"] == "FAC-2024-007"
        assert suggestions["date_facture"] == "2024-03-15"
        assert isinstance(suggestions["montant_total"], (int, float))
        assert suggestions["fournisseur"] == "Atlas Services"
        # Champs requis uniquement si trouvés, jamais inventés.

    def test_contrat_dates_use_context(self):
        entities = nlp.extract_entities(CONTRAT_TEXT)
        contrat = next(c for c in CATEGORIES if c.id == "cat-contrat")
        suggestions = nlp.suggest_metadata(contrat, entities, CONTRAT_TEXT)

        assert suggestions["date_debut"] == "2024-01-01"
        assert suggestions["date_fin"] == "2024-12-31"
        assert suggestions["numero_contrat"] == "CT-2024-015"

    def test_cv_suggestions(self):
        entities = nlp.extract_entities(CV_TEXT)
        cv = next(c for c in CATEGORIES if c.id == "cat-cv")
        suggestions = nlp.suggest_metadata(cv, entities, CV_TEXT)

        assert suggestions["candidat"] == "Karim Benali"
        assert suggestions["poste"] == "Developpeur Python"
        assert suggestions["annees_experience"] == 5

    def test_rapport_does_not_invent_title(self):
        entities = nlp.extract_entities(RAPPORT_TEXT)
        rapport = next(c for c in CATEGORIES if c.id == "cat-rapport")
        suggestions = nlp.suggest_metadata(rapport, entities, RAPPORT_TEXT)

        assert "titre" not in suggestions  # jamais deviné
        assert suggestions["auteur"] == "Sofia Bennani"
        assert suggestions["date_rapport"] == "2024-06-10"

    def test_liste_and_booleen_never_suggested(self):
        category = make_category(
            "cat-x",
            "Facture",
            None,
            [
                {"nom": "statut", "libelle": "Statut", "type": "liste",
                 "requis": False, "options": ["ouvert", "paye"]},
                {"nom": "archive", "libelle": "Archive", "type": "booleen",
                 "requis": False},
            ],
        )
        entities = nlp.extract_entities(FACTURE_TEXT)
        suggestions = nlp.suggest_metadata(category, entities, FACTURE_TEXT)
        assert suggestions == {}

    def test_no_suggestion_without_signal(self):
        facture = next(c for c in CATEGORIES if c.id == "cat-facture")
        entities = nlp.extract_entities("Rien de pertinent ici.")
        suggestions = nlp.suggest_metadata(
            facture, entities, "Rien de pertinent ici."
        )
        assert suggestions == {}
