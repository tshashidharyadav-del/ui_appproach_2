"""Flask application factory and extension initialization."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, render_template
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import CSRFProtect

from app.config import DevelopmentConfig, ProductionConfig, TestingConfig

load_dotenv()

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()

login_manager.login_view = "auth.login"
login_manager.login_message = "Please log in to continue."
login_manager.login_message_category = "info"

CONFIG_MAP = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}


def create_app(config_name: str | None = None, config_overrides: dict | None = None) -> Flask:
    app = Flask(__name__)

    env_name = (config_name or os.environ.get("FLASK_ENV") or "development").lower()
    config_cls = CONFIG_MAP.get(env_name, DevelopmentConfig)
    app.config.from_object(config_cls)
    if config_overrides:
        app.config.update(config_overrides)

    # Ensure persistent directories exist for SQLite DB, uploads, and thumbnails
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["THUMBNAIL_FOLDER"]).mkdir(parents=True, exist_ok=True)
    db_uri = app.config["SQLALCHEMY_DATABASE_URI"]
    if db_uri.startswith("sqlite:///") and not db_uri.endswith(":memory:"):
        db_file = Path(db_uri[len("sqlite:///") :])
        db_file.parent.mkdir(parents=True, exist_ok=True)

    # Initialize extensions
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    from app.models import User  # noqa: PLC0415

    @login_manager.user_loader
    def load_user(user_id: str) -> User | None:
        try:
            uid = int(user_id)
        except (TypeError, ValueError):
            return None
        return db.session.get(User, uid)

    # Register blueprints
    from app.routes.auth import auth_bp  # noqa: PLC0415
    from app.routes.main import main_bp  # noqa: PLC0415
    from app.routes.photos import photos_bp  # noqa: PLC0415

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(photos_bp)

    # Security response headers
    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    # Friendly error handlers
    @app.errorhandler(403)
    def forbidden(_err):
        return (
            render_template(
                "errors/error.html",
                code=403,
                title="Access Denied",
                message="You do not have permission to perform that action.",
            ),
            403,
        )

    @app.errorhandler(404)
    def not_found(_err):
        return (
            render_template(
                "errors/error.html",
                code=404,
                title="Not Found",
                message="The page or photo you requested could not be found.",
            ),
            404,
        )

    @app.errorhandler(413)
    def payload_too_large(_err):
        limit_mb = app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024)
        return (
            render_template(
                "errors/error.html",
                code=413,
                title="File Too Large",
                message=f"Uploaded images must be {limit_mb:.1f} MB or smaller.",
            ),
            413,
        )

    # Create tables automatically on startup (safe for SQLite / simple deployments)
    with app.app_context():
        db.create_all()

    return app
