import pytest

from jarvis.ui.latex_text import MarkdownWords, latex_to_unicode


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("$E = mc^2$", "E = mc²"),
        (r"$\psi_{n\ell m}$", "ψ_nℓ m"),
        (r"$\frac{\hbar^2}{2m}\nabla^2\psi$", "(ℏ²)/(2m)∇²ψ"),
        (r"$\sum_{i=1}^{N} x_i$", "∑ᵢ₌₁ᴺ xᵢ"),
        (r"$\sqrt{x^2+y^2}$", "√(x²+y²)"),
        (r"$\alpha \to \beta$", "α → β"),
    ],
)
def test_an_inline_formula_becomes_unicode(source, expected):
    assert latex_to_unicode(source) == expected


def test_a_display_formula_sits_on_its_own_indented_line():
    text = latex_to_unicode("Energy:\n$$E = mc^2$$\nholds.")
    assert "\n\n    E = mc²\n\n" in text


def test_prices_and_code_stay_as_written():
    text = "costs $5 and $6, `$x^2$` and\n```\n$y^2$\n```"
    assert latex_to_unicode(text) == text


def test_the_markdown_words_keep_the_converted_text_as_plain():
    assert MarkdownWords("- one\n- $x^2$").plain == "- one\n- x²"
