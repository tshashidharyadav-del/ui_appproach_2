"""WTForms with CSRF protection and field validation."""

from __future__ import annotations

from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField, FileRequired
from wtforms import BooleanField, PasswordField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Email, EqualTo, Length, Regexp, ValidationError

from app.models import User


class RegisterForm(FlaskForm):
    username = StringField(
        "Username",
        validators=[
            DataRequired(),
            Length(min=3, max=32),
            Regexp(
                r"^[A-Za-z0-9_.-]+$",
                message="Username may only contain letters, numbers, underscores, dots, and hyphens.",
            ),
        ],
    )
    email = StringField(
        "Email",
        validators=[DataRequired(), Email(), Length(max=120)],
    )
    bio = TextAreaField(
        "Bio (optional)",
        validators=[Length(max=280)],
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired(), Length(min=8, max=128)],
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Create Account")

    def validate_username(self, field: StringField) -> None:
        existing = User.query.filter(User.username.ilike(field.data.strip())).first()
        if existing is not None:
            raise ValidationError("That username is already taken.")

    def validate_email(self, field: StringField) -> None:
        existing = User.query.filter(User.email.ilike(field.data.strip())).first()
        if existing is not None:
            raise ValidationError("An account with that email already exists.")


class LoginForm(FlaskForm):
    identifier = StringField(
        "Username or Email",
        validators=[DataRequired(), Length(max=120)],
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired()],
    )
    remember = BooleanField("Keep me signed in")
    submit = SubmitField("Log In")


class UploadForm(FlaskForm):
    title = StringField(
        "Title",
        validators=[DataRequired(), Length(min=1, max=120)],
    )
    description = TextAreaField(
        "Description (optional)",
        validators=[Length(max=2000)],
    )
    photo = FileField(
        "Image File",
        validators=[
            FileRequired(message="Please select an image to upload."),
            FileAllowed(
                ["jpg", "jpeg", "png", "webp", "gif"],
                message="Allowed image formats: JPG, PNG, WEBP, GIF.",
            ),
        ],
    )
    watermark = BooleanField("Add subtle username watermark")
    submit = SubmitField("Upload Photo")


class CommentForm(FlaskForm):
    body = TextAreaField(
        "Add a comment",
        validators=[DataRequired(message="Comment cannot be empty."), Length(min=1, max=1000)],
    )
    submit = SubmitField("Post Comment")


class ActionForm(FlaskForm):
    """Minimal CSRF-protected form for logout and delete POST actions."""
