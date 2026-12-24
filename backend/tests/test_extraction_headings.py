"""Chapters the author marked with "# Heading" stay chapters, however short; guessed ones may be merged."""
from app.services.extraction import split_into_chapters


def test_short_marked_chapters_stay_apart():
    text = "# Forgetting\n\nMemory fades quickly.\n\n# Active recall\n\nTesting yourself works."
    assert [(c.title, c.content) for c in split_into_chapters(text)] == [
        ("Forgetting", "Memory fades quickly."), ("Active recall", "Testing yourself works.")]


def test_short_sub_headings_join_the_chapter_before_them():
    text = "# One\n\n" + "word " * 60 + "\n\n## Small note\n\nJust a line.\n\n# Two\n\nEnd."
    assert [c.title for c in split_into_chapters(text)] == ["One", "Two"]
