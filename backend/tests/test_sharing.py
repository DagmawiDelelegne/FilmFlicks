import os
import unittest
from datetime import date
from pathlib import Path
import sys
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

with patch.dict(os.environ, {
    "DATABASE_URL": "postgresql+psycopg://test:test@localhost/test",
    "FRONTEND_URL": "http://testserver",
}):
    import api_server_pg
    from database import Base
    from models import Media, User, UserMediaFeedback


@unittest.skipUnless(
    os.getenv("DISPLAY_TEST_DATABASE_URL"),
    "Set DISPLAY_TEST_DATABASE_URL to run isolated PostgreSQL tests",
)
class SharingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        url = os.environ["DISPLAY_TEST_DATABASE_URL"]
        cls.schema = f"sharing_test_{uuid4().hex}"
        cls.admin_engine = create_engine(url)
        with cls.admin_engine.begin() as connection:
            connection.execute(CreateSchema(cls.schema))
        cls.addClassCleanup(cls.clean_schema)
        cls.engine = create_engine(url, connect_args={"options": f"-csearch_path={cls.schema}"})
        Base.metadata.create_all(cls.engine)

    @classmethod
    def clean_schema(cls):
        if hasattr(cls, "engine"):
            cls.engine.dispose()
        with cls.admin_engine.begin() as connection:
            connection.execute(DropSchema(cls.schema, cascade=True))
        cls.admin_engine.dispose()

    def setUp(self):
        with Session(self.engine) as db:
            db.execute(delete(User))
            db.execute(delete(Media))
            db.add_all([
                User(id=1, email="owner@example.invalid", name="Owner"),
                User(id=2, email="viewer@example.invalid", name="Viewer"),
            ])
            db.add_all([
                Media(
                    id=media_id, tmdb_id=tmdb_id, media_type=media_type,
                    title=title, adult=adult, overview="Sharing test title.",
                    genre_ids=[18], genres=["Drama"], thumbnail_url="https://image.tmdb.org/t/p/w500/example.jpg",
                    release_date=date(2020, 1, 1), vote_average=8.0, vote_count=100,
                )
                for media_id, tmdb_id, media_type, title, adult in [
                    (10, 123, "movie", "Test movie", False),
                    (11, 123, "tv", "Test show", False),
                    (12, 456, "movie", "Other viewer's movie", False),
                    (13, 789, "movie", "Adult movie", True),
                ]
            ])
            db.flush()
            db.add_all([
                UserMediaFeedback(user_id=1, media_id=10, feedback="like"),
                UserMediaFeedback(user_id=1, media_id=11, feedback="dislike"),
                UserMediaFeedback(user_id=1, media_id=13, feedback="like"),
                UserMediaFeedback(user_id=2, media_id=12, feedback="like"),
            ])
            db.commit()

        def test_db():
            with Session(self.engine) as db:
                yield db

        self.enterContext(patch.dict(api_server_pg.api.dependency_overrides, {api_server_pg.get_db: test_db}))
        self.enterContext(patch.object(api_server_pg, "INTERNAL_API_SECRET", "sharing-test-secret"))
        self.client = TestClient(api_server_pg.api)
        self.addCleanup(self.client.close)
        self.headers = {"backend-internal-secret": "sharing-test-secret"}

    def manage(self, method, user_id=1):
        return self.client.request(method, f"/api/shares/liked-list/users/{user_id}", headers=self.headers)

    def view_list(self, token, viewer_id=2, **params):
        return self.client.get(f"/api/shares/liked-list/{token}", params={"viewer_id": viewer_id, **params}, headers=self.headers)

    def test_share_requires_trusted_server_and_active_viewer(self):
        token = self.manage("POST").json()["token"]
        self.assertEqual(self.client.get(f"/api/shares/liked-list/{token}?viewer_id=2").status_code, 401)
        self.assertEqual(self.client.post("/api/shares/liked-list/users/1").status_code, 401)
        self.assertEqual(self.view_list(token, viewer_id=999).status_code, 401)
        self.assertEqual(self.client.get("/api/shares/titles/movie/123?viewer_id=2").status_code, 401)
        self.assertEqual(self.client.get("/api/shares/titles/movie/123", headers=self.headers).status_code, 422)

    def test_title_share_uses_tmdb_id_and_media_type(self):
        for media_type, title in (("movie", "Test movie"), ("tv", "Test show")):
            response = self.client.get(f"/api/shares/titles/{media_type}/123?viewer_id=2", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["title"], title)
            self.assertEqual(response.json()["tmdb_id"], 123)
        self.assertEqual(self.client.get("/api/shares/titles/movie/789?viewer_id=2", headers=self.headers).status_code, 404)

    def test_liked_list_is_opt_in_and_reflects_new_likes_and_removals(self):
        self.assertEqual(self.manage("GET").json(), {"token": None})
        token = self.manage("POST").json()["token"]
        first = self.view_list(token).json()
        self.assertEqual([item["id"] for item in first["items"]], [10])
        self.assertEqual(set(first), {"items", "page", "limit", "has_next", "total_pages"})
        with Session(self.engine) as db:
            db.get(UserMediaFeedback, (1, 11)).feedback = "like"
            db.commit()

        first_page = self.view_list(token, limit=1).json()
        second_page = self.view_list(token, limit=1, page=2).json()
        self.assertEqual(first_page["total_pages"], 2)
        self.assertTrue(first_page["has_next"])
        self.assertFalse(second_page["has_next"])
        self.assertEqual({item["id"] for item in first_page["items"] + second_page["items"]}, {10, 11})
        with Session(self.engine) as db:
            db.delete(db.get(UserMediaFeedback, (1, 10)))
            db.commit()
        self.assertEqual([item["id"] for item in self.view_list(token).json()["items"]], [11])

    def test_revoking_or_deleting_an_account_invalidates_its_link(self):
        old_token = self.manage("POST").json()["token"]
        self.assertEqual(self.manage("POST").json()["token"], old_token)
        other_token = self.manage("POST", user_id=2).json()["token"]

        self.assertEqual(self.manage("DELETE").json(), {"token": None})
        self.assertEqual(self.view_list(old_token).status_code, 404)
        self.assertEqual(self.view_list(other_token).status_code, 200)
        new_token = self.manage("POST").json()["token"]
        self.assertNotEqual(new_token, old_token)

        with Session(self.engine) as db:
            db.delete(db.get(User, 1))
            db.commit()
        self.assertEqual(self.view_list(new_token).status_code, 404)
