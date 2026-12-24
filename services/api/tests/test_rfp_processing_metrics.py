from app.rfp.processing import measure_readability


def test_measure_readability_counts_unicode_words_and_sentences():
    metrics = measure_readability("Tres roles. Formación de 12 semanas.\nModalidad híbrida")

    assert metrics == {
        "character_count": 54,
        "word_count": 8,
                "sentence_count": 3,
        "line_count": 2,
                "average_words_per_sentence": 2.67,
    }


def test_measure_readability_empty_text_has_zero_average():
    metrics = measure_readability("")

    assert metrics["word_count"] == 0
    assert metrics["sentence_count"] == 0
    assert metrics["average_words_per_sentence"] == 0
