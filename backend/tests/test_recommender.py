from datetime import date
import os
from pathlib import Path
import random
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with patch.dict(os.environ, {"DATABASE_URL": "postgresql+psycopg://test:test@localhost/test"}):
    import recommender


def title(media_id, **fields):
    metadata = dict(
        id=media_id, title="", overview="", genres=["Comedy"], keywords=[],
        is_anime=False, media_type="movie", original_language="en",
        release_date=date(2020, 1, 1), vote_average=8.0, vote_count=500, popularity=10,
    )
    return SimpleNamespace(**{**metadata, **fields})


def build_index(rows):
    db = MagicMock()
    db.execute.return_value.all.return_value = rows
    return recommender.build_recommender_index(db)


class DiscoveryRankingTests(unittest.TestCase):
    def test_repeated_anime_dislikes_carry_over_to_comedy_picks(self):
        index = build_index([
            *[title(i, is_anime=True, genres=["Comedy", "Animation"]) for i in range(9)],
            title(9, genres=["Comedy", "Animation"]),
        ])
        preferences = ["Anime", "Comedy"]
        eligible, scores = recommender.score_candidates(preferences, set(), set(range(8)), index)
        self.assertGreater(scores[9], scores[8])
        self.assertTrue(eligible[8])

        rng = MagicMock()
        rng.random.return_value = 0.35
        rng.choices.return_value = [1]  # Comedy
        [pick] = recommender.select_recommendation_rows(
            eligible, scores, index, set(range(8)), set(), set(), 1,
            rng=rng, preferred_genres=preferences,
        )
        self.assertEqual(pick.source.focused_genre, "Comedy")
        self.assertEqual(pick.row, 9)

    def test_format_and_language_preferences_can_reverse(self):
        for attribute, value in [("original_language", "ja"), ("media_type", "tv")]:
            with self.subTest(attribute=attribute):
                index = build_index([
                    title(0), title(1, **{attribute: value}),
                    title(2), title(3, **{attribute: value}),
                ])
                for liked, disliked in [(0, 1), (1, 0)]:
                    eligible, scores = recommender.score_candidates([], {liked}, {disliked}, index)
                    self.assertTrue(eligible.all())
                    self.assertGreater(scores[liked + 2], scores[disliked + 2])

    def test_volume_and_rating_matter_within_format_at_cold_start(self):
        index = build_index([
            title(0, vote_count=15, vote_average=8.1),
            title(1, vote_count=5000),
            title(2, vote_count=5000, vote_average=7.1),
            title(3, media_type="tv"),
        ])
        eligible, scores = recommender.score_candidates([], set(), set(), index)
        self.assertTrue(eligible.all())
        self.assertTrue(np.isfinite(scores).all())
        self.assertGreater(scores[1], scores[0])
        self.assertGreater(scores[1], scores[2])
        picks = recommender.select_recommendation_rows(
            eligible, scores, index, {0, 2}, {0}, set(), 3, rng=random.Random(4),
        )
        self.assertEqual({pick.row for pick in picks}, {1, 3})
        self.assertEqual({pick.source.mode for pick in picks}, {"cold_start"})

    def test_title_similarity_distinguishes_series_with_the_same_genres(self):
        index = build_index([
            title(0, title="Starfall"), title(1, title="Starfall: Origins"),
            title(2, title="Lighthouse"),
        ])
        _, scores = recommender.score_candidates(["Comedy"], set(), {0}, index)
        self.assertGreater(scores[2], scores[1])
        _, scores = recommender.score_candidates(["Comedy"], {0}, set(), index)
        self.assertGreater(scores[1], scores[2])

    def test_sequels_wait_for_other_titles_but_stay_available(self):
        index = build_index([
            title(0, title="Starfall"), title(1, title="Starfall 2"),
            title(2, title="Starfall: Origins"), title(3, title="Lighthouse"),
        ])
        eligible = np.ones(4, dtype=bool)
        scores = np.array([3.0, 2.0, 1.0, -0.5])
        for draw in (0.1, 0.3, 0.9):
            rng = MagicMock()
            rng.random.return_value = draw
            rng.choice.side_effect = lambda options: options[0]
            rng.choices.return_value = [0]
            picks = recommender.select_recommendation_rows(
                eligible, scores, index, {0}, set(), set(), 3, rng=rng,
                preferred_genres=["Comedy"], recent_ids=[0],
            )
            self.assertEqual([pick.row for pick in picks], [3, 1, 2])

    def test_sparse_similarity_handles_empty_rows_and_multiple_blocks(self):
        index = build_index([
            *[title(i) for i in range(256)],
            title(256, keywords=["time loop"]), title(257),
            title(258, keywords=["time loop"]),
        ])
        scores = recommender.get_content_scores(set(range(257)), index)
        self.assertEqual(scores[257], 0)
        self.assertGreater(scores[258], 0)
