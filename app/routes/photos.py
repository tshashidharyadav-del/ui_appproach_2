"""Photo upload, detail, media serving, delete, and comment routes."""

from __future__ import annotations

from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import select

from app import db
from app.forms import ActionForm, CommentForm, UploadForm
from app.images import (
    InvalidImageError,
    is_safe_media_filename,
    process_and_save_upload,
    remove_image_files,
)
from app.models import Comment, Photo

photos_bp = Blueprint("photos", __name__)


@photos_bp.route("/upload", methods=["GET", "POST"])
@login_required
def upload():
    form = UploadForm()
    if form.validate_on_submit():
        watermark_text = f"© {current_user.username}" if form.watermark.data else None
        try:
            processed = process_and_save_upload(
                file_storage=form.photo.data,
                upload_folder=Path(current_app.config["UPLOAD_FOLDER"]),
                thumbnail_folder=Path(current_app.config["THUMBNAIL_FOLDER"]),
                max_bytes=current_app.config["MAX_CONTENT_LENGTH"],
                thumbnail_size=current_app.config["THUMBNAIL_SIZE"],
                watermark_text=watermark_text,
            )
        except InvalidImageError as exc:
            flash(str(exc), "error")
            return render_template("upload.html", form=form), 400

        photo = Photo(
            user_id=current_user.id,
            title=form.title.data.strip(),
            description=(form.description.data or "").strip(),
            filename=processed.filename,
            thumbnail_filename=processed.thumbnail_filename,
            mime_type=processed.mime_type,
            width=processed.width,
            height=processed.height,
            file_size=processed.file_size,
            watermarked=bool(watermark_text),
        )
        db.session.add(photo)
        db.session.commit()

        flash("Photo uploaded successfully!", "success")
        return redirect(url_for("photos.detail", photo_id=photo.id))

    return render_template("upload.html", form=form)


@photos_bp.route("/photos/<int:photo_id>")
def detail(photo_id: int):
    photo = db.session.get(Photo, photo_id)
    if photo is None:
        abort(404)

    comments = db.session.execute(
        select(Comment)
        .where(Comment.photo_id == photo.id)
        .order_by(Comment.created_at.asc(), Comment.id.asc())
    ).scalars().all()

    return render_template(
        "photo_detail.html",
        photo=photo,
        comments=comments,
        comment_form=CommentForm(),
        delete_form=ActionForm(),
    )


@photos_bp.route("/photos/<int:photo_id>/delete", methods=["POST"])
@login_required
def delete_photo(photo_id: int):
    photo = db.session.get(Photo, photo_id)
    if photo is None:
        abort(404)
    if photo.user_id != current_user.id:
        abort(403)

    form = ActionForm()
    if not form.validate_on_submit():
        abort(400)

    filename = photo.filename
    thumb_filename = photo.thumbnail_filename
    db.session.delete(photo)
    db.session.commit()

    remove_image_files(
        Path(current_app.config["UPLOAD_FOLDER"]),
        Path(current_app.config["THUMBNAIL_FOLDER"]),
        filename,
        thumb_filename,
    )
    flash("Photo deleted.", "info")
    return redirect(url_for("main.profile", username=current_user.username))


@photos_bp.route("/photos/<int:photo_id>/comments", methods=["POST"])
@login_required
def add_comment(photo_id: int):
    photo = db.session.get(Photo, photo_id)
    if photo is None:
        abort(404)

    form = CommentForm()
    if form.validate_on_submit():
        body = form.body.data.strip()
        if not body:
            flash("Comment cannot be empty.", "error")
        else:
            comment = Comment(photo_id=photo.id, user_id=current_user.id, body=body)
            db.session.add(comment)
            db.session.commit()
            flash("Comment posted.", "success")
    else:
        for errors in form.errors.values():
            for err in errors:
                flash(err, "error")

    return redirect(url_for("photos.detail", photo_id=photo.id))


@photos_bp.route("/comments/<int:comment_id>/delete", methods=["POST"])
@login_required
def delete_comment(comment_id: int):
    comment = db.session.get(Comment, comment_id)
    if comment is None:
        abort(404)
    if comment.user_id != current_user.id:
        abort(403)

    form = ActionForm()
    if not form.validate_on_submit():
        abort(400)

    photo_id = comment.photo_id
    db.session.delete(comment)
    db.session.commit()
    flash("Comment deleted.", "info")
    return redirect(url_for("photos.detail", photo_id=photo_id))


@photos_bp.route("/media/<filename>")
def serve_photo(filename: str):
    if not is_safe_media_filename(filename):
        abort(404)
    return send_from_directory(
        Path(current_app.config["UPLOAD_FOLDER"]),
        filename,
        as_attachment=False,
        max_age=86400,
    )


@photos_bp.route("/thumbnails/<filename>")
def serve_thumbnail(filename: str):
    if not is_safe_media_filename(filename):
        abort(404)
    return send_from_directory(
        Path(current_app.config["THUMBNAIL_FOLDER"]),
        filename,
        as_attachment=False,
        max_age=86400,
    )
