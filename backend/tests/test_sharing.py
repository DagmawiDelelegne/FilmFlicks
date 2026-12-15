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
    from models import Media, MediaDisplay, User, UserMediaFeedback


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

    def links(self, user_id):
        response = self.client.get(f"/api/accounts-links/{user_id}", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def invite(self, sender, code):
        return self.client.post("/api/accounts-links", headers=self.headers, json={
            "requester_id": sender, "friend_code": code,
        })

    def mutual(self, viewer, friend, **params):
        return self.client.get("/api/mutual-likes", headers=self.headers, params={
            "requester_id": viewer, "recipient_id": friend, **params,
        })

    def test_friend_code_invites_require_consent_and_can_be_canceled(self):
        self.assertEqual(self.client.get("/api/accounts-links/1").status_code, 401)
        first, second = self.links(1), self.links(2)
        self.assertRegex(first["friend_code"], r"^[A-F0-9]{12}$")
        self.assertNotEqual(first["friend_code"], second["friend_code"])
        self.assertEqual(self.invite(1, first["friend_code"]).status_code, 400)
        self.assertEqual(self.invite(3, first["friend_code"]).status_code, 404)
        self.assertEqual(self.invite(1, "invalid").status_code, 422)
        for _ in range(2):
            self.assertEqual(self.invite(2, first["friend_code"]).json(), {"linked_status": False})
        self.assertEqual(self.invite(1, second["friend_code"]).status_code, 409)
        [sender] = self.links(1)["connections"]
        self.assertEqual(sender, {"id": 2, "name": "Viewer", "picture": "", "status": "incoming"})
        self.assertEqual(self.links(2)["connections"][0]["status"], "outgoing")
        self.assertEqual(self.mutual(2, 1).status_code, 403)
        pair = {"requester_id": 1, "recipient_id": 2}
        self.assertEqual(self.client.patch("/api/accounts-links", headers=self.headers, json=pair).status_code, 403)
        self.assertEqual(self.client.request("DELETE", "/api/accounts-unlink", headers=self.headers, json=pair).status_code, 200)
        self.assertEqual(self.links(1)["connections"], [])
        self.assertEqual(self.links(2)["connections"], [])

    def test_linked_accounts_see_only_current_mutual_likes_in_match_order(self):
        self.invite(2, self.links(1)["friend_code"])
        pair = {"requester_id": 2, "recipient_id": 1}
        accepted = self.client.patch("/api/accounts-links", headers=self.headers, json=pair)
        self.assertEqual(accepted.json(), {"linked_status": True})
        self.assertEqual(self.links(2)["connections"][0]["status"], "linked")
        self.assertEqual(self.mutual(1, 2).json(), [])
        self.assertEqual(self.mutual(1, 3).status_code, 403)
        for user_id, media_id in [(2, 11), (2, 13), (2, 10), (1, 12)]:
            result = self.client.post("/api/likes", headers=self.headers, json={
                "user_id": user_id, "media_id": media_id,
            })
            self.assertEqual(result.status_code, 200)
        for viewer, friend in ((1, 2), (2, 1)):
            self.assertEqual([item["id"] for item in self.mutual(viewer, friend).json()], [12, 10])
            page = self.mutual(viewer, friend, page=2, limit=1).json()
            self.assertEqual(page["total_pages"], 2)
            self.assertEqual([item["id"] for item in page["items"]], [10])
        self.client.delete("/api/likes/1/12", headers=self.headers)
        self.assertEqual([item["id"] for item in self.mutual(2, 1).json()], [10])
        self.client.request("DELETE", "/api/accounts-unlink", headers=self.headers, json=pair)
        self.assertEqual(self.mutual(2, 1).status_code, 403)
        self.assertEqual(self.mutual(1, 2).status_code, 403)
        for user_id in (1, 2):
            self.assertIn(10, self.client.get(f"/api/likes/{user_id}/ids", headers=self.headers).json())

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

    def test_shared_title_feedback_is_personal_and_can_be_changed_or_cleared(self):
        def title(viewer_id, kind="movie"):
            return self.client.get(
                f"/api/shares/titles/{kind}/123?viewer_id={viewer_id}", headers=self.headers,
            ).json()

        shared = title(2)
        self.assertIsNone(shared["viewer_feedback"])
        self.assertEqual(title(1)["viewer_feedback"], "like")
        for choice in ("like", "like", "dislike", None, None):
            response = self.client.put("/api/feedback", headers=self.headers, json={
                "user_id": 2, "media_id": shared["id"], "feedback": choice,
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(title(2)["viewer_feedback"], choice)
            self.assertIsNone(title(2, "tv")["viewer_feedback"])
            self.assertEqual(title(1)["viewer_feedback"], "like")
            liked = self.client.get("/api/likes/2/ids", headers=self.headers).json()
            self.assertEqual(shared["id"] in liked, choice == "like")
        with Session(self.engine) as db:
            self.assertIsNone(db.get(UserMediaFeedback, (2, shared["id"])))
            self.assertEqual(db.query(MediaDisplay).count(), 0)

    def test_shared_choice_preserves_undo_for_a_different_discovery_swipe(self):
        swipe = {"user_id": 2, "media_id": 11, "feedback": "dislike"}
        self.assertEqual(self.client.post("/api/feedback", headers=self.headers, json=swipe).status_code, 200)
        choice = {"user_id": 2, "media_id": 10, "feedback": "like"}
        self.assertEqual(self.client.put("/api/feedback", headers=self.headers, json=choice).status_code, 200)
        self.assertEqual(self.client.post("/api/undo/2", headers=self.headers).status_code, 200)
        with Session(self.engine) as db:
            self.assertIsNone(db.get(UserMediaFeedback, (2, 11)))
            self.assertEqual(db.get(UserMediaFeedback, (2, 10)).feedback, "like")

    def test_title_feedback_rejects_invalid_requests_without_clearing_the_choice(self):
        payload = {"user_id": 2, "media_id": 12}
        self.assertEqual(self.client.put("/api/feedback", json={**payload, "feedback": None}).status_code, 401)
        for extra, status in [({}, 422), ({"feedback": "skip"}, 422),
                              ({"media_id": 13, "feedback": "like"}, 404),
                              ({"user_id": 999, "feedback": "like"}, 404)]:
            response = self.client.put("/api/feedback", headers=self.headers, json={**payload, **extra})
            self.assertEqual(response.status_code, status)
        with Session(self.engine) as db:
            self.assertEqual(db.get(UserMediaFeedback, (2, 12)).feedback, "like")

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
