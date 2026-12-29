"""Comprehensive tests for PhotoShare: auth, CSRF, uploads, permissions, and XSS."""

from __future__ import annotations

import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import create_app, db  # noqa: E402
from app.models import Comment, Photo, User  # noqa: E402

CSRF_RE = re.compile(r'name="csrf_token"[^>]*value="([^"]+)"')


def make_image_bytes(fmt: str = "PNG", size: tuple[int, int] = (800, 600), color=(37, 99, 235)) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", size, color=color)
    img.save(buf, format=fmt)
    return buf.getvalue()


def extract_csrf(response) -> str:
    html = response.get_data(as_text=True)
    match = CSRF_RE.search(html)
    assert match is not None, "CSRF token not found in rendered HTML."
    return match.group(1)


class PhotoSharingAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.upload_dir = Path(self.tmpdir.name) / "uploads"
        self.thumb_dir = Path(self.tmpdir.name) / "thumbs"
        self.app = create_app(
            "testing",
            config_overrides={
                "UPLOAD_FOLDER": self.upload_dir,
                "THUMBNAIL_FOLDER": self.thumb_dir,
                "MAX_CONTENT_LENGTH": 512 * 1024,  # 512 KiB for fast 413 testing
            },
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
        self.tmpdir.cleanup()

    def _register(self, username: str, email: str, password: str = "StrongPass123!"):
        token = extract_csrf(self.client.get("/register"))
        return self.client.post(
            "/register",
            data={
                "csrf_token": token,
                "username": username,
                "email": email,
                "bio": "Test bio",
                "password": password,
                "confirm_password": password,
            },
            follow_redirects=True,
        )

    def _login(self, identifier: str, password: str = "StrongPass123!"):
        token = extract_csrf(self.client.get("/login"))
        return self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "identifier": identifier,
                "password": password,
            },
            follow_redirects=False,
        )

    def _logout(self):
        token = extract_csrf(self.client.get("/"))
        return self.client.post("/logout", data={"csrf_token": token}, follow_redirects=True)

    def _upload_photo(self, title: str, data: bytes, filename: str = "sample.png", watermark: bool = False):
        token = extract_csrf(self.client.get("/upload"))
        payload = {
            "csrf_token": token,
            "title": title,
            "description": "Nice photo <script>alert(1)</script>",
            "photo": (io.BytesIO(data), filename),
        }
        if watermark:
            payload["watermark"] = "y"
        return self.client.post("/upload", data=payload, content_type="multipart/form-data", follow_redirects=False)

    def test_auth_register_login_logout_and_csrf(self) -> None:
        # Missing CSRF token must be rejected
        bad = self.client.post(
            "/register",
            data={"username": "nocsrf", "email": "n@example.com", "password": "Password123", "confirm_password": "Password123"},
        )
        self.assertEqual(bad.status_code, 400)

        # Register succeeds
        res = self._register("alice", "alice@example.com")
        self.assertEqual(res.status_code, 200)
        self.assertIn("alice", res.get_data(as_text=True))

        # Password is hashed, never stored in plaintext
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertIsNotNone(user)
            self.assertNotEqual(user.password_hash, "StrongPass123!")
            self.assertTrue(user.check_password("StrongPass123!"))

        # Logout
        self._logout()
        self.assertEqual(self.client.get("/upload").status_code, 302)

        # Wrong password rejected
        fail = self._login("alice", "WrongPass!")
        self.assertEqual(fail.status_code, 401)

        # Open redirect attempt is ignored
        token = extract_csrf(self.client.get("/login?next=https://evil.example/phish"))
        ok = self.client.post(
            "/login?next=https://evil.example/phish",
            data={"csrf_token": token, "identifier": "alice", "password": "StrongPass123!"},
            follow_redirects=False,
        )
        self.assertEqual(ok.status_code, 302)
        self.assertTrue(ok.headers["Location"].endswith("/"))

    def test_upload_validation_renaming_thumbnail_and_watermark(self) -> None:
        self._register("bob", "bob@example.com")

        # Disguised text file renamed .jpg must be rejected by Pillow
        fake = self._upload_photo("Fake", b"not really an image at all", filename="malware.jpg")
        self.assertEqual(fake.status_code, 400)
        self.assertIn("not a valid image", fake.get_data(as_text=True).lower())

        # Oversized file must return 413
        too_big = self._upload_photo("Huge", b"\x89PNG\r\n\x1a\n" + b"0" * (600 * 1024), filename="big.png")
        self.assertEqual(too_big.status_code, 413)

        # Valid JPEG with watermark succeeds, gets renamed to UUID, and produces thumbnail
        img_bytes = make_image_bytes("JPEG", size=(1200, 900))
        res = self._upload_photo("Harbor View", img_bytes, filename="../../evil_name.jpg", watermark=True)
        self.assertEqual(res.status_code, 302)

        with self.app.app_context():
            photo = Photo.query.first()
            self.assertIsNotNone(photo)
            self.assertNotIn("evil_name", photo.filename)
            self.assertNotIn("..", photo.filename)
            self.assertRegex(photo.filename, r"^[a-f0-9]{32}\.jpg$")
            self.assertTrue((self.upload_dir / photo.filename).is_file())
            self.assertTrue((self.thumb_dir / photo.thumbnail_filename).is_file())
            self.assertTrue(photo.watermarked)

            with Image.open(self.thumb_dir / photo.thumbnail_filename) as thumb:
                self.assertLessEqual(thumb.width, 600)
                self.assertLessEqual(thumb.height, 600)

            photo_id = photo.id
            filename = photo.filename

        # Media serving blocks path traversal
        self.assertEqual(self.client.get("/media/../secret.txt").status_code, 404)
        media_res = self.client.get(f"/media/{filename}")
        self.assertEqual(media_res.status_code, 200)
        self.assertEqual(media_res.headers.get("X-Content-Type-Options"), "nosniff")
        media_res.close()

        # XSS payload in description is escaped by Jinja
        detail_res = self.client.get(f"/photos/{photo_id}")
        html = detail_res.get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_comments_and_ownership_permissions(self) -> None:
        # Alice registers and uploads a photo
        self._register("alice", "alice@example.com")
        self._upload_photo("Sunrise", make_image_bytes("PNG"))
        with self.app.app_context():
            photo_id = Photo.query.first().id

        # Alice adds a comment
        token = extract_csrf(self.client.get(f"/photos/{photo_id}"))
        self.client.post(
            f"/photos/{photo_id}/comments",
            data={"csrf_token": token, "body": "First comment!"},
            follow_redirects=True,
        )
        with self.app.app_context():
            comment_id = Comment.query.first().id
            photo_filename = Photo.query.first().filename
            thumb_filename = Photo.query.first().thumbnail_filename

        self._logout()

        # Unauthenticated user cannot post comment or delete photo
        self.assertEqual(
            self.client.post(f"/photos/{photo_id}/comments", data={"body": "anon"}).status_code,
            400,  # CSRF blocked before view or 302
        )

        # Bob registers and tries to delete Alice's comment & photo -> 403 Forbidden
        self._register("bob", "bob@example.com")
        token = extract_csrf(self.client.get(f"/photos/{photo_id}"))
        self.assertEqual(
            self.client.post(f"/comments/{comment_id}/delete", data={"csrf_token": token}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/photos/{photo_id}/delete", data={"csrf_token": token}).status_code,
            403,
        )

        # Bob can add and delete his own comment
        self.client.post(
            f"/photos/{photo_id}/comments",
            data={"csrf_token": token, "body": "Bob was here"},
            follow_redirects=True,
        )
        with self.app.app_context():
            bob_comment = Comment.query.filter_by(body="Bob was here").first()
            self.assertIsNotNone(bob_comment)
            bob_comment_id = bob_comment.id

        del_res = self.client.post(
            f"/comments/{bob_comment_id}/delete",
            data={"csrf_token": token},
            follow_redirects=False,
        )
        self.assertEqual(del_res.status_code, 302)
        with self.app.app_context():
            self.assertIsNone(db.session.get(Comment, bob_comment_id))

        # Alice logs back in and deletes her photo (files removed from disk)
        self._logout()
        self._login("alice")
        token = extract_csrf(self.client.get(f"/photos/{photo_id}"))
        del_photo = self.client.post(
            f"/photos/{photo_id}/delete",
            data={"csrf_token": token},
            follow_redirects=False,
        )
        self.assertEqual(del_photo.status_code, 302)
        self.assertFalse((self.upload_dir / photo_filename).exists())
        self.assertFalse((self.thumb_dir / thumb_filename).exists())

    def test_gallery_pagination_and_profile(self) -> None:
        self._register("carol", "carol@example.com")
        raw = make_image_bytes("PNG", size=(200, 200))
        for i in range(14):
            self._upload_photo(f"Photo {i}", raw)

        p1 = self.client.get("/?page=1")
        p2 = self.client.get("/?page=2")
        self.assertEqual(p1.status_code, 200)
        self.assertEqual(p2.status_code, 200)
        self.assertIn("Page 1 of 2", p1.get_data(as_text=True))
        self.assertIn("Page 2 of 2", p2.get_data(as_text=True))

        profile = self.client.get("/users/carol")
        self.assertEqual(profile.status_code, 200)
        self.assertIn("14", profile.get_data(as_text=True))
        self.assertEqual(self.client.get("/users/nonexistent").status_code, 404)


if __name__ == "__main__":
    unittest.main()
