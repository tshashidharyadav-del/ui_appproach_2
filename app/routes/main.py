"""Main gallery and user profile routes."""

from __future__ import annotations

from flask import Blueprint, abort, current_app, render_template, request
from sqlalchemy import func, select

from app import db
from app.models import Comment, Photo, User

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    page = max(1, request.args.get("page", 1, type=int))
    per_page = current_app.config["PHOTOS_PER_PAGE"]

    stmt = select(Photo).order_by(Photo.created_at.desc(), Photo.id.desc())
    pagination = db.paginate(stmt, page=page, per_page=per_page, error_out=False)

    # Preload comment counts for photos on the current page
    photo_ids = [p.id for p in pagination.items]
    comment_counts: dict[int, int] = {}
    if photo_ids:
        rows = db.session.execute(
            select(Comment.photo_id, func.count(Comment.id))
            .where(Comment.photo_id.in_(photo_ids))
            .group_by(Comment.photo_id)
        ).all()
        comment_counts = {pid: count for pid, count in rows}

    return render_template(
        "index.html",
        pagination=pagination,
        photos=pagination.items,
        comment_counts=comment_counts,
    )


@main_bp.route("/users/<username>")
def profile(username: str):
    user = db.session.execute(
        select(User).where(User.username.ilike(username))
    ).scalar_one_or_none()
    if user is None:
        abort(404)

    page = max(1, request.args.get("page", 1, type=int))
    per_page = current_app.config["PHOTOS_PER_PAGE"]
    stmt = (
        select(Photo)
        .where(Photo.user_id == user.id)
        .order_by(Photo.created_at.desc(), Photo.id.desc())
    )
    pagination = db.paginate(stmt, page=page, per_page=per_page, error_out=False)

    photo_count = db.session.scalar(
        select(func.count(Photo.id)).where(Photo.user_id == user.id)
    ) or 0
    comment_count = db.session.scalar(
        select(func.count(Comment.id)).where(Comment.user_id == user.id)
    ) or 0

    return render_template(
        "profile.html",
        profile_user=user,
        pagination=pagination,
        photos=pagination.items,
        photo_count=photo_count,
        comment_count=comment_count,
    )
