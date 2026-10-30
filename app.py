import os
import json
import random
import csv
import io
import uuid
import secrets
import hashlib
import smtplib
import threading
import mimetypes
import math
import re
from urllib.parse import quote_plus
from email.message import EmailMessage
from functools import wraps
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import psycopg2
from psycopg2.extras import RealDictCursor
import bcrypt as _bcrypt
import webauthn




from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, Response, jsonify, send_file, abort
)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert as pg_insert
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from wellness_data import QUIZ_QUESTIONS, WELLNESS_ARTICLES, WELLNESS_CATEGORIES
from wellness_routes import register_wellness_routes

NATIONAL_REGULATORY_AUTHORITY_OPTIONS = (
    "National Medical Commission (NMC)",
    "National Dental Commission (NDC)",
    "National Commission for Indian System of Medicine (NCISM)",
    "National Commission for Homoeopathy (NCH)",
    "Indian Nursing Council (INC)",
    "Pharmacy Council of India (PCI)",
    "NCAHP / Applicable State Allied & Healthcare Council",
    "Rehabilitation Council of India (RCI)",
)

STATE_OR_UT_OPTIONS = (
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh",
    "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka",
    "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram",
    "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu",
    "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
    "Andaman and Nicobar Islands", "Chandigarh",
    "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Jammu and Kashmir",
    "Ladakh", "Lakshadweep", "Puducherry",
)

try:
    from webauthn import (
        generate_registration_options,
        verify_registration_response,
        generate_authentication_options,
        verify_authentication_response,
    )
    from webauthn.helpers.structs import (
        AuthenticatorSelectionCriteria,
        ResidentKeyRequirement,
        UserVerificationRequirement,
        AuthenticatorAttachment,
        PublicKeyCredentialDescriptor,
    )
    from webauthn.helpers.cose import COSEAlgorithmIdentifier
    from webauthn.helpers import bytes_to_base64url, base64url_to_bytes
    WEBAUTHN_AVAILABLE = True
except Exception:
    WEBAUTHN_AVAILABLE = False

app = Flask(__name__)
app.secret_key = os.environ.get("SESSION_SECRET", "medicare-dev-secret-key-2024")

# ── PostgreSQL database ────────────────────────────────────────────────────────
DATABASE_URL = os.environ.get("postgresql+psycopg2://medicare_user:me1FtnbBxkrVhvNWsnmZUdhgdLAa0ilm@dpg-dbi0fsjbc2fs739o41f0-a.virginia-postgres.render.com/medicare_user_kcjn")

app.config["SQLALCHEMY_DATABASE_URI"] = (
    "postgresql+psycopg2://medicare_user:me1FtnbBxkrVhvNWsnmZUdhgdLAa0ilm@dpg-dbi0fsjbc2fs739o41f0-a.virginia-postgres.render.com:5432/medicare_user_kcjn?sslmode=require"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
APP_TIMEZONE = ZoneInfo(os.environ.get("APP_TIMEZONE", "Asia/Kolkata"))
EMERGENCY_ESCALATION_MINUTES = max(
    1, int(os.environ.get("EMERGENCY_ESCALATION_MINUTES", "10"))
)
EMERGENCY_SEARCH_RADIUS_KM = max(
    1.0, float(os.environ.get("EMERGENCY_SEARCH_RADIUS_KM", "25"))
)
EMERGENCY_SEARCH_MAX_RADIUS_KM = max(
    EMERGENCY_SEARCH_RADIUS_KM,
    float(os.environ.get("EMERGENCY_SEARCH_MAX_RADIUS_KM", "100")),
)
EMERGENCY_LOCATION_STALE_SECONDS = max(
    30, int(os.environ.get("EMERGENCY_LOCATION_STALE_SECONDS", "120"))
)
EMERGENCY_MAX_LOCATION_ACCURACY_METERS = 10000
EMERGENCY_PATIENT_RETENTION_DAYS = 30
ACTIVE_EMERGENCY_STATUSES = ("notified", "responded", "en_route", "arrived")


def utcnow_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def local_datetime(value, fmt="%d %b %Y · %I:%M %p %Z"):
    if not value:
        return "Needs verification"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(APP_TIMEZONE).strftime(fmt)


app.jinja_env.filters["local_datetime"] = local_datetime
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    "pool_pre_ping": True,          # detect stale connections before use
    "pool_recycle": 280,            # recycle connections every ~4 min (Render idles at 5)
    "connect_args": {"connect_timeout": 10},
}
app.config["UPLOAD_FOLDER"] = os.path.join(os.path.dirname(__file__), "static", "uploads", "doctors")
app.config["DOCS_FOLDER"] = os.path.join(os.path.dirname(__file__), "static", "uploads", "doctor_docs")
app.config["PHARMACY_DOCS_FOLDER"] = os.path.join(os.path.dirname(__file__), "static", "uploads", "pharmacy_docs")
app.config["MEDICINE_PHOTOS_FOLDER"] = os.path.join(os.path.dirname(__file__), "static", "uploads", "medicine_products")
app.config["ALLOWED_EXTENSIONS"] = {"png", "jpg", "jpeg", "webp"}
app.config["ALLOWED_DOC_EXTENSIONS"] = {"png", "jpg", "jpeg", "gif", "webp", "pdf"}
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
os.makedirs(app.config["DOCS_FOLDER"], exist_ok=True)
os.makedirs(app.config["PHARMACY_DOCS_FOLDER"], exist_ok=True)
os.makedirs(app.config["MEDICINE_PHOTOS_FOLDER"], exist_ok=True)


@app.before_request
def protect_private_doctor_documents():
    """Keep uploaded professional documents behind their authenticated review routes."""
    if request.endpoint == "static":
        filename = (request.view_args or {}).get("filename", "").replace("\\", "/").lstrip("/")
        if filename.startswith("uploads/doctor_docs/"):
            abort(404)


admin_db = SQLAlchemy(app)

# ── Admin Panel Models ─────────────────────────────────────────────────────────

class AdminAccount(admin_db.Model):
    __tablename__ = "admin_accounts"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    username = admin_db.Column(admin_db.String(80), unique=True, nullable=False)
    display_name = admin_db.Column(admin_db.String(120), nullable=False, default="")
    role = admin_db.Column(admin_db.String(20), nullable=False, default="admin")
    password_hash = admin_db.Column(admin_db.String(255), nullable=False)
    pin_hash = admin_db.Column(admin_db.String(255), nullable=True)
    webauthn_credential_id = admin_db.Column(admin_db.Text, nullable=True)
    webauthn_public_key = admin_db.Column(admin_db.Text, nullable=True)
    webauthn_sign_count = admin_db.Column(admin_db.Integer, default=0)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)

    def check_password(self, password):
        return _bcrypt.checkpw(password.encode(), self.password_hash.encode())

    def check_pin(self, pin):
        if not self.pin_hash:
            return False
        return _bcrypt.checkpw(pin.encode(), self.pin_hash.encode())

    def has_2fa(self):
        return bool(self.pin_hash or self.webauthn_credential_id)

    @property
    def is_superadmin(self):
        return self.role == "superadmin"


class AdminAppUser(admin_db.Model):
    __tablename__ = "admin_app_users"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    username = admin_db.Column(admin_db.String(80), unique=True, nullable=False)
    email = admin_db.Column(admin_db.String(120), nullable=False)
    password_hash = admin_db.Column(admin_db.String(255), nullable=False)
    role = admin_db.Column(admin_db.String(20), default="user")
    status = admin_db.Column(admin_db.String(20), default="active")
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)
    searches = admin_db.relationship(
        "AdminSearchHistory", backref="user", lazy=True, cascade="all, delete-orphan"
    )

    @property
    def search_count(self):
        return len(self.searches)


class AccountToken(admin_db.Model):
    """Hash-only, expiring, single-use tokens for all existing account types."""
    __tablename__ = "account_tokens"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    owner_type = admin_db.Column(admin_db.String(20), nullable=False)  # user, doctor, seller, admin
    owner_id = admin_db.Column(admin_db.Integer, nullable=False)
    email = admin_db.Column(admin_db.String(255), nullable=False)
    token_hash = admin_db.Column(admin_db.String(128), unique=True, nullable=False)
    purpose = admin_db.Column(admin_db.String(30), nullable=False)  # registration, email_change, password_reset
    new_email = admin_db.Column(admin_db.String(255), nullable=True)
    expires_at = admin_db.Column(admin_db.DateTime, nullable=False)
    used_at = admin_db.Column(admin_db.DateTime, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


class PendingEmailChange(admin_db.Model):
    __tablename__ = "pending_email_changes"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    owner_type = admin_db.Column(admin_db.String(20), nullable=False)
    owner_id = admin_db.Column(admin_db.Integer, nullable=False)
    old_email = admin_db.Column(admin_db.String(255), nullable=False)
    new_email = admin_db.Column(admin_db.String(255), nullable=False)
    token_hash = admin_db.Column(admin_db.String(128), unique=True, nullable=False)
    expires_at = admin_db.Column(admin_db.DateTime, nullable=False)
    verified_at = admin_db.Column(admin_db.DateTime, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


class AccountCreationAudit(admin_db.Model):
    __tablename__ = "account_creation_audits"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    created_by_admin_id = admin_db.Column(admin_db.Integer, nullable=False)
    account_type = admin_db.Column(admin_db.String(20), nullable=False)
    account_id = admin_db.Column(admin_db.Integer, nullable=False)
    username = admin_db.Column(admin_db.String(150), nullable=True)
    email = admin_db.Column(admin_db.String(255), nullable=False)
    creation_method = admin_db.Column(admin_db.String(30), nullable=False, default="admin_created")
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


class AccountAuditLog(admin_db.Model):
    __tablename__ = "account_audit_logs"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    admin_id = admin_db.Column(admin_db.Integer, nullable=False)
    action = admin_db.Column(admin_db.String(60), nullable=False)
    account_type = admin_db.Column(admin_db.String(20), nullable=False)
    account_id = admin_db.Column(admin_db.Integer, nullable=False)
    old_value = admin_db.Column(admin_db.String(255), nullable=True)
    new_value = admin_db.Column(admin_db.String(255), nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


class AdminNotification(admin_db.Model):
    __tablename__ = "admin_notifications"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    title = admin_db.Column(admin_db.String(180), nullable=False)
    message = admin_db.Column(admin_db.Text, nullable=False)
    object_type = admin_db.Column(admin_db.String(50), nullable=True)
    object_id = admin_db.Column(admin_db.Integer, nullable=True)
    is_read = admin_db.Column(admin_db.Boolean, default=False, nullable=False)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


class EmailDeliveryLog(admin_db.Model):
    __tablename__ = "email_delivery_logs"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    recipient = admin_db.Column(admin_db.String(255), nullable=False)
    subject = admin_db.Column(admin_db.String(255), nullable=False)
    purpose = admin_db.Column(admin_db.String(40), nullable=False)
    status = admin_db.Column(admin_db.String(20), nullable=False)
    error = admin_db.Column(admin_db.Text, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


class DocumentVerification(admin_db.Model):
    """Automated OCR/metadata consistency screening plus human decision."""
    __tablename__ = "document_verifications"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    owner_type = admin_db.Column(admin_db.String(20), nullable=False)
    owner_id = admin_db.Column(admin_db.Integer, nullable=False)
    document_id = admin_db.Column(admin_db.Integer, nullable=False)
    document_type = admin_db.Column(admin_db.String(150), nullable=False)
    ai_status = admin_db.Column(admin_db.String(30), default="pending_ai_review", nullable=False)
    extracted_information = admin_db.Column(admin_db.Text, nullable=True)
    ai_flags = admin_db.Column(admin_db.Text, nullable=True)
    verification_result = admin_db.Column(admin_db.Text, nullable=True)
    final_status = admin_db.Column(admin_db.String(30), default="pending_admin_review", nullable=False)
    reviewed_by = admin_db.Column(admin_db.Integer, nullable=True)
    reviewed_at = admin_db.Column(admin_db.DateTime, nullable=True)
    admin_note = admin_db.Column(admin_db.Text, nullable=True)
    email_sent = admin_db.Column(admin_db.Boolean, default=False, nullable=False)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)
    updated_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DocumentVerificationAudit(admin_db.Model):
    """Immutable audit trail for every internal document decision."""
    __tablename__ = "document_verification_audits"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    verification_id = admin_db.Column(admin_db.Integer, nullable=False)
    applicant_id = admin_db.Column(admin_db.Integer, nullable=False)
    account_type = admin_db.Column(admin_db.String(20), nullable=False)
    document_id = admin_db.Column(admin_db.Integer, nullable=False)
    admin_id = admin_db.Column(admin_db.Integer, nullable=False)
    previous_status = admin_db.Column(admin_db.String(40), nullable=False)
    new_status = admin_db.Column(admin_db.String(40), nullable=False)
    action = admin_db.Column(admin_db.String(40), nullable=False)
    admin_note = admin_db.Column(admin_db.Text, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow, nullable=False)


class AdminSearchHistory(admin_db.Model):
    __tablename__ = "admin_search_history"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    user_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("admin_app_users.id"), nullable=False)
    problem = admin_db.Column(admin_db.String(255), nullable=False)
    category = admin_db.Column(admin_db.String(80), default="general")
    results_count = admin_db.Column(admin_db.Integer, default=0)
    searched_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


# ── Doctor Documents Model (defined before Doctor so relationship resolves) ────

class DoctorDocument(admin_db.Model):
    __tablename__ = "doctor_documents"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    doctor_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("doctors.id"), nullable=False)
    doc_type = admin_db.Column(admin_db.String(100), nullable=False)
    doc_label = admin_db.Column(admin_db.String(150), nullable=True)
    filename = admin_db.Column(admin_db.String(300), nullable=False)
    file_path = admin_db.Column(admin_db.String(500), nullable=False)
    verification_status = admin_db.Column(admin_db.String(30), default="pending", nullable=False)
    ai_status = admin_db.Column(admin_db.String(30), default="pending_ai_review", nullable=False)
    ai_flags = admin_db.Column(admin_db.Text, nullable=True)
    uploaded_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


# ── Doctor Management Models ───────────────────────────────────────────────────

class Doctor(admin_db.Model):
    __tablename__ = "doctors"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    full_name = admin_db.Column(admin_db.String(150), nullable=False)
    # Keep registration_number as a compatibility alias for older Medicare
    # features. New registrations also store the canonical value below.
    registration_number = admin_db.Column(admin_db.String(150), nullable=False)
    profession = admin_db.Column(admin_db.String(120), nullable=True)
    national_regulatory_authority = admin_db.Column(admin_db.String(160), nullable=True)
    state_or_ut = admin_db.Column(admin_db.String(100), nullable=True)
    state_registration_council = admin_db.Column(admin_db.String(180), nullable=True)
    professional_registration_number = admin_db.Column(admin_db.String(150), nullable=True)
    regulatory_verification_status = admin_db.Column(
        admin_db.String(30), nullable=False, default="Pending Verification"
    )
    qualification = admin_db.Column(admin_db.String(200), nullable=False)
    specialization = admin_db.Column(admin_db.String(150), nullable=False)
    hospital_name = admin_db.Column(admin_db.String(200), nullable=False)
    state = admin_db.Column(admin_db.String(100), nullable=False)
    district = admin_db.Column(admin_db.String(100), nullable=False)
    city = admin_db.Column(admin_db.String(100), nullable=False)
    address = admin_db.Column(admin_db.Text, nullable=False)
    phone = admin_db.Column(admin_db.String(20), nullable=False)
    email = admin_db.Column(admin_db.String(120), nullable=False)
    username = admin_db.Column(admin_db.String(120), unique=True, nullable=True)
    experience_years = admin_db.Column(admin_db.Integer, default=0)
    consultation_fee = admin_db.Column(admin_db.Numeric(10, 2), default=0)
    available_days = admin_db.Column(admin_db.String(200), nullable=True)
    available_time = admin_db.Column(admin_db.String(200), nullable=True)
    profile_photo = admin_db.Column(admin_db.String(300), nullable=True)
    password_hash = admin_db.Column(admin_db.String(255), nullable=False)
    status = admin_db.Column(admin_db.String(20), default="pending")  # pending, approved, rejected
    verification_method = admin_db.Column(admin_db.String(30), default="self_registered", nullable=False)
    ai_verification_status = admin_db.Column(admin_db.String(30), default="pending", nullable=False)
    ai_verification_note = admin_db.Column(admin_db.Text, nullable=True)
    verification_completed_at = admin_db.Column(admin_db.DateTime, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)
    # Extended fields
    dob = admin_db.Column(admin_db.Date, nullable=True)
    upi_id = admin_db.Column(admin_db.String(100), nullable=True)
    bank_account_holder = admin_db.Column(admin_db.String(150), nullable=True)
    # Registered clinic/workplace coordinates; never overwritten by device GPS.
    emergency_available = admin_db.Column(admin_db.Boolean, nullable=False, default=False)
    emergency_latitude = admin_db.Column(admin_db.Numeric(10, 7), nullable=True)
    emergency_longitude = admin_db.Column(admin_db.Numeric(10, 7), nullable=True)
    emergency_duty_opt_in = admin_db.Column(
        admin_db.Boolean, nullable=False, default=False
    )
    emergency_duty_consent_at = admin_db.Column(admin_db.DateTime, nullable=True)
    emergency_phone_share = admin_db.Column(
        admin_db.Boolean, nullable=False, default=False
    )
    emergency_phone_share_consent_at = admin_db.Column(
        admin_db.DateTime, nullable=True
    )
    appointments = admin_db.relationship(
        "Appointment", backref="doctor", lazy=True, foreign_keys="Appointment.doctor_id"
    )
    documents = admin_db.relationship(
        "DoctorDocument", backref="doctor_doc", lazy=True, cascade="all, delete-orphan"
    )
    reviews = admin_db.relationship(
        "DoctorReview", backref="doctor", lazy=True, cascade="all, delete-orphan"
    )

    def check_password(self, password):
        return _bcrypt.checkpw(password.encode(), self.password_hash.encode())

    @property
    def total_patients(self):
        return admin_db.session.query(admin_db.func.count(Appointment.id)).filter(
            Appointment.doctor_id == self.id,
            Appointment.status == "Completed",
        ).scalar() or 0

    @property
    def todays_appointments(self):
        today = datetime.utcnow().date()
        return [a for a in self.appointments if a.appointment_date == today]

    @property
    def upcoming_appointments(self):
        today = datetime.utcnow().date()
        return sorted(
            [a for a in self.appointments if a.appointment_date > today],
            key=lambda x: x.appointment_date
        )

    @property
    def previous_appointments(self):
        today = datetime.utcnow().date()
        return sorted(
            [a for a in self.appointments if a.appointment_date < today],
            key=lambda x: x.appointment_date, reverse=True
        )


class DoctorReview(admin_db.Model):
    __tablename__ = "doctor_reviews"
    __table_args__ = (
        UniqueConstraint("user_id", "doctor_id", name="uq_doctor_reviews_user_doctor"),
        CheckConstraint("rating >= 1 AND rating <= 5", name="ck_doctor_reviews_rating_range"),
    )

    id = admin_db.Column(admin_db.Integer, primary_key=True)
    # users is maintained by the existing PostgreSQL account flow. Its FK is
    # added after init_db() has ensured that table exists.
    user_id = admin_db.Column(admin_db.Integer, nullable=False)
    doctor_id = admin_db.Column(
        admin_db.Integer, admin_db.ForeignKey("doctors.id", ondelete="CASCADE"),
        nullable=False,
    )
    rating = admin_db.Column(admin_db.Integer, nullable=False)
    review_text = admin_db.Column(admin_db.Text, nullable=False, default="")
    status = admin_db.Column(admin_db.String(20), nullable=False, default="pending")
    created_at = admin_db.Column(admin_db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = admin_db.Column(admin_db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class DoctorReviewModerationAudit(admin_db.Model):
    __tablename__ = "doctor_review_moderation_audits"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    review_id = admin_db.Column(
        admin_db.Integer,
        admin_db.ForeignKey("doctor_reviews.id", ondelete="SET NULL"),
        nullable=True,
    )
    admin_id = admin_db.Column(admin_db.Integer, nullable=False)
    previous_status = admin_db.Column(admin_db.String(20), nullable=False)
    new_status = admin_db.Column(admin_db.String(20), nullable=False)
    created_at = admin_db.Column(admin_db.DateTime, nullable=False, default=datetime.utcnow)


class DoctorReviewReport(admin_db.Model):
    __tablename__ = "doctor_review_reports"
    __table_args__ = (
        UniqueConstraint("review_id", "reporter_user_id", name="uq_review_reporter"),
    )
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    review_id = admin_db.Column(
        admin_db.Integer, admin_db.ForeignKey("doctor_reviews.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    reporter_user_id = admin_db.Column(admin_db.Integer, nullable=False)
    reason = admin_db.Column(admin_db.String(500), nullable=False)
    status = admin_db.Column(admin_db.String(20), nullable=False, default="open", index=True)
    created_at = admin_db.Column(admin_db.DateTime, nullable=False, default=datetime.utcnow)
    resolved_at = admin_db.Column(admin_db.DateTime, nullable=True)
    review = admin_db.relationship("DoctorReview", backref="reports")


class EmergencyRequest(admin_db.Model):
    __tablename__ = "emergency_requests"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    patient_name = admin_db.Column(admin_db.String(120), nullable=False)
    patient_mobile = admin_db.Column(admin_db.String(20), nullable=False)
    patient_latitude = admin_db.Column(admin_db.Numeric(10, 7), nullable=True)
    patient_longitude = admin_db.Column(admin_db.Numeric(10, 7), nullable=True)
    patient_location_updated_at = admin_db.Column(admin_db.DateTime, nullable=True)
    patient_data_redacted_at = admin_db.Column(admin_db.DateTime, nullable=True)
    public_token_hash = admin_db.Column(admin_db.String(64), nullable=False, unique=True)
    # Keep the historical ID without a foreign key so deleting a doctor account
    # cannot erase or block access to the emergency audit trail.
    current_doctor_id = admin_db.Column(admin_db.Integer, nullable=True, index=True)
    status = admin_db.Column(admin_db.String(30), nullable=False, default="searching", index=True)
    created_at = admin_db.Column(admin_db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    updated_at = admin_db.Column(admin_db.DateTime, nullable=False, default=datetime.utcnow)
    responded_at = admin_db.Column(admin_db.DateTime, nullable=True)
    closed_at = admin_db.Column(admin_db.DateTime, nullable=True)


class EmergencyNotificationAttempt(admin_db.Model):
    __tablename__ = "emergency_notification_attempts"
    __table_args__ = (
        UniqueConstraint("emergency_request_id", "attempt_number", name="uq_emergency_attempt_number"),
    )
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    emergency_request_id = admin_db.Column(
        admin_db.Integer,
        admin_db.ForeignKey("emergency_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    doctor_id = admin_db.Column(admin_db.Integer, nullable=False, index=True)
    attempt_number = admin_db.Column(admin_db.Integer, nullable=False)
    status = admin_db.Column(admin_db.String(20), nullable=False, default="notified")
    notified_at = admin_db.Column(admin_db.DateTime, nullable=False, default=datetime.utcnow)
    responded_at = admin_db.Column(admin_db.DateTime, nullable=True)


class EmergencyRequestEvent(admin_db.Model):
    __tablename__ = "emergency_request_events"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    emergency_request_id = admin_db.Column(
        admin_db.Integer,
        admin_db.ForeignKey("emergency_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = admin_db.Column(admin_db.String(30), nullable=False)
    detail = admin_db.Column(admin_db.String(180), nullable=True)
    actor_type = admin_db.Column(admin_db.String(24), nullable=True)
    actor_id = admin_db.Column(admin_db.Integer, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, nullable=False, default=datetime.utcnow)


class DoctorLiveLocation(admin_db.Model):
    """Only the latest device position is retained; no location history is stored."""

    __tablename__ = "doctor_live_locations"
    doctor_id = admin_db.Column(
        admin_db.Integer,
        admin_db.ForeignKey("doctors.id", ondelete="CASCADE"),
        primary_key=True,
    )
    latitude = admin_db.Column(admin_db.Numeric(10, 7), nullable=False)
    longitude = admin_db.Column(admin_db.Numeric(10, 7), nullable=False)
    accuracy_meters = admin_db.Column(admin_db.Numeric(10, 2), nullable=True)
    updated_at = admin_db.Column(admin_db.DateTime, nullable=False, index=True)


def _doctor_registration_exists(authority, state_or_ut, council, registration_number, exclude_id=None):
    if not authority.strip() or not state_or_ut.strip() or not registration_number.strip():
        return False
    query = admin_db.session.query(Doctor.id).filter(
        admin_db.func.lower(admin_db.func.btrim(Doctor.national_regulatory_authority)) == authority.strip().lower(),
        admin_db.func.lower(admin_db.func.btrim(Doctor.state_or_ut)) == state_or_ut.strip().lower(),
        admin_db.func.lower(admin_db.func.btrim(Doctor.professional_registration_number)) == registration_number.strip().lower(),
    )
    if council.strip():
        query = query.filter(
            admin_db.func.lower(admin_db.func.btrim(Doctor.state_registration_council))
            == council.strip().lower()
        )
    else:
        query = query.filter(
            admin_db.func.coalesce(admin_db.func.btrim(Doctor.state_registration_council), "") == ""
        )
    if exclude_id is not None:
        query = query.filter(Doctor.id != exclude_id)
    return query.first() is not None


def _doctor_metrics(doctor_ids):
    doctor_ids = list(set(doctor_ids))
    metrics = {
        doctor_id: {
            "average_rating": None,
            "total_reviews": 0,
            "patients_served": 0,
        }
        for doctor_id in doctor_ids
    }
    if not doctor_ids:
        return metrics

    review_rows = admin_db.session.query(
        DoctorReview.doctor_id,
        admin_db.func.avg(DoctorReview.rating),
        admin_db.func.count(DoctorReview.id),
    ).filter(
        DoctorReview.doctor_id.in_(doctor_ids),
        DoctorReview.status == "published",
    ).group_by(DoctorReview.doctor_id).all()
    for doctor_id, average, count in review_rows:
        metrics[doctor_id]["average_rating"] = round(float(average), 1)
        metrics[doctor_id]["total_reviews"] = count

    patient_rows = admin_db.session.query(
        Appointment.doctor_id,
        admin_db.func.count(Appointment.id),
    ).filter(
        Appointment.doctor_id.in_(doctor_ids),
        Appointment.status == "Completed",
    ).group_by(Appointment.doctor_id).all()
    for doctor_id, count in patient_rows:
        metrics[doctor_id]["patients_served"] = count
    return metrics


def _review_csrf_token():
    token = session.get("_doctor_review_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_doctor_review_csrf"] = token
    return token


def _valid_review_csrf_token(submitted):
    expected = session.get("_doctor_review_csrf", "")
    return bool(expected and submitted) and secrets.compare_digest(expected, submitted)


def _user_has_completed_visit(user_id, doctor_id):
    return admin_db.session.query(Appointment.id).filter_by(
        patient_id=user_id, doctor_id=doctor_id, status="Completed"
    ).first() is not None


class Appointment(admin_db.Model):
    __tablename__ = "appointments"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    patient_id = admin_db.Column(admin_db.Integer, nullable=False)  # references users(id)
    patient_name = admin_db.Column(admin_db.String(150), nullable=False)
    patient_email = admin_db.Column(admin_db.String(120), nullable=True)
    doctor_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("doctors.id"), nullable=False)
    appointment_date = admin_db.Column(admin_db.Date, nullable=False)
    appointment_time = admin_db.Column(admin_db.String(50), nullable=False)
    consultation_type = admin_db.Column(admin_db.String(50), default="In-Person")
    status = admin_db.Column(admin_db.String(50), default="Pending")  # Pending, Accepted, Rejected, Completed, Confirmed, Cancelled, Cancelled by Patient, Cancelled by Doctor, Cancelled by Admin, Payment Expired
    meeting_link = admin_db.Column(admin_db.Text, nullable=True)
    notes = admin_db.Column(admin_db.Text, nullable=True)
    reason_for_visit = admin_db.Column(admin_db.Text, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)
    completed_at = admin_db.Column(admin_db.DateTime, nullable=True, index=True)
    payment_status = admin_db.Column(admin_db.String(20), default="Pending")  # Pending, Completed, Expired, Refund Pending
    accepted_at = admin_db.Column(admin_db.DateTime, nullable=True)
    # Cancellation tracking
    payment_completed = admin_db.Column(admin_db.Boolean, default=False, nullable=False)
    cancelled_by = admin_db.Column(admin_db.String(50), nullable=True)   # 'patient', 'doctor', 'admin', 'system'
    cancelled_at = admin_db.Column(admin_db.DateTime, nullable=True)
    cancellation_reason = admin_db.Column(admin_db.Text, nullable=True)


# ── Notifications Model ────────────────────────────────────────────────────────

class Notification(admin_db.Model):
    __tablename__ = "notifications"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    recipient_type = admin_db.Column(admin_db.String(20), nullable=False)  # 'patient' or 'doctor'
    recipient_id = admin_db.Column(admin_db.Integer, nullable=False)
    message = admin_db.Column(admin_db.Text, nullable=False)
    is_read = admin_db.Column(admin_db.Boolean, default=False)
    appointment_id = admin_db.Column(admin_db.Integer, nullable=True)
    emergency_request_id = admin_db.Column(
        admin_db.Integer, admin_db.ForeignKey("emergency_requests.id", ondelete="SET NULL"),
        nullable=True,
    )
    notif_type = admin_db.Column(admin_db.String(50), nullable=True)  # submitted, accepted, rejected, payment_reminder, payment_done, confirmed, cancelled, new_appointment, payment_received
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


# ── Demo Payment Settings Model ───────────────────────────────────────────────

class DemoPaymentSettings(admin_db.Model):
    __tablename__ = "payment_demo"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    demo_pin = admin_db.Column(admin_db.String(10), nullable=False, default="1234")
    updated_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)

    @staticmethod
    def get_pin():
        s = admin_db.session.query(DemoPaymentSettings).first()
        if not s:
            s = DemoPaymentSettings(demo_pin="1234")
            admin_db.session.add(s)
            admin_db.session.commit()
        return s.demo_pin


# ── Doctor Slots Model ────────────────────────────────────────────────────────

class DoctorSlot(admin_db.Model):
    """
    Represents one bookable appointment slot for a doctor.
    - Recurring (weekly): slot_date=NULL, day_of_week='Monday' etc.
    - One-off custom: slot_date=<date>, day_of_week=NULL
    """
    __tablename__ = "doctor_slots"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    doctor_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("doctors.id"), nullable=False)
    slot_date = admin_db.Column(admin_db.Date, nullable=True)       # NULL = recurring
    day_of_week = admin_db.Column(admin_db.String(12), nullable=True)  # 'Monday' … for recurring
    slot_time = admin_db.Column(admin_db.String(8), nullable=False)    # 'HH:MM' 24-hr
    slot_type = admin_db.Column(admin_db.String(10), default="auto")   # 'auto' | 'custom'
    status = admin_db.Column(admin_db.String(12), default="available") # 'available' | 'disabled'
    is_private = admin_db.Column(admin_db.Boolean, default=False)
    assigned_username = admin_db.Column(admin_db.String(100), nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)

    doctor = admin_db.relationship("Doctor", backref=admin_db.backref("slots", lazy=True))


# ── Doctor Clinical Notes Model ───────────────────────────────────────────────

class DoctorNote(admin_db.Model):
    """
    Clinical notes written by the doctor for a specific appointment.
    One note per appointment. Visible only to the treating doctor (and admin).
    """
    __tablename__ = "doctor_notes"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    appointment_id = admin_db.Column(
        admin_db.Integer,
        admin_db.ForeignKey("appointments.id", ondelete="CASCADE"),
        nullable=False, unique=True
    )
    doctor_id = admin_db.Column(
        admin_db.Integer, admin_db.ForeignKey("doctors.id"), nullable=False
    )
    patient_id = admin_db.Column(admin_db.Integer, nullable=False)  # mirrors appointments.patient_id
    chief_complaint = admin_db.Column(admin_db.Text, nullable=True)
    present_illness  = admin_db.Column(admin_db.Text, nullable=True)
    diagnosis        = admin_db.Column(admin_db.Text, nullable=True)
    clinical_findings= admin_db.Column(admin_db.Text, nullable=True)
    investigation    = admin_db.Column(admin_db.Text, nullable=True)
    treatment_plan   = admin_db.Column(admin_db.Text, nullable=True)
    followup_date    = admin_db.Column(admin_db.Date, nullable=True)
    notes_text       = admin_db.Column(admin_db.Text, nullable=True)
    created_at  = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)
    updated_at  = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)

    appointment = admin_db.relationship(
        "Appointment",
        backref=admin_db.backref("doctor_note", uselist=False, cascade="all,delete-orphan")
    )
    doctor = admin_db.relationship(
        "Doctor", backref=admin_db.backref("clinical_notes", lazy=True)
    )


class DoctorRegulatoryVerificationAudit(admin_db.Model):
    __tablename__ = "doctor_regulatory_verification_audits"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    doctor_id = admin_db.Column(admin_db.Integer, nullable=False, index=True)
    admin_id = admin_db.Column(admin_db.Integer, nullable=False)
    previous_status = admin_db.Column(admin_db.String(30), nullable=False)
    new_status = admin_db.Column(admin_db.String(30), nullable=False)
    note = admin_db.Column(admin_db.String(500), nullable=False)
    created_at = admin_db.Column(admin_db.DateTime, nullable=False, default=datetime.utcnow)


# ── Doctor Prescriptions ─────────────────────────────────────────────────────
# This is separate from MarketplacePrescription: the latter stores an uploaded
# document submitted to a pharmacy, while this model is the doctor's authored
# Medicare prescription and its structured medicine rows.
class Prescription(admin_db.Model):
    __tablename__ = "prescriptions"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    prescription_number = admin_db.Column(admin_db.String(40), unique=True, nullable=False)
    doctor_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("doctors.id"), nullable=False)
    patient_id = admin_db.Column(admin_db.Integer, nullable=False)
    appointment_id = admin_db.Column(
        admin_db.Integer, admin_db.ForeignKey("appointments.id"), nullable=True
    )
    chief_complaint = admin_db.Column(admin_db.Text, nullable=True)
    present_illness = admin_db.Column(admin_db.Text, nullable=True)
    clinical_findings = admin_db.Column(admin_db.Text, nullable=True)
    diagnosis = admin_db.Column(admin_db.Text, nullable=True)
    treatment_plan = admin_db.Column(admin_db.Text, nullable=True)
    clinical_notes = admin_db.Column(admin_db.Text, nullable=True)
    followup_date = admin_db.Column(admin_db.Date, nullable=True)
    followup_instructions = admin_db.Column(admin_db.Text, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = admin_db.Column(
        admin_db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    doctor = admin_db.relationship(
        "Doctor", backref=admin_db.backref("prescriptions", lazy=True)
    )
    appointment = admin_db.relationship(
        "Appointment", backref=admin_db.backref("prescriptions", lazy=True)
    )
    medicines = admin_db.relationship(
        "PrescriptionMedicine",
        backref="prescription",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="PrescriptionMedicine.position",
    )


class PrescriptionMedicine(admin_db.Model):
    __tablename__ = "prescription_medicines"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    prescription_id = admin_db.Column(
        admin_db.Integer, admin_db.ForeignKey("prescriptions.id", ondelete="CASCADE"),
        nullable=False
    )
    position = admin_db.Column(admin_db.Integer, nullable=False, default=0)
    medicine_name = admin_db.Column(admin_db.String(200), nullable=False)
    generic_name = admin_db.Column(admin_db.String(200), nullable=True)
    strength = admin_db.Column(admin_db.String(100), nullable=True)
    dosage = admin_db.Column(admin_db.String(120), nullable=True)
    time_of_taking = admin_db.Column(admin_db.String(160), nullable=True)
    duration = admin_db.Column(admin_db.String(100), nullable=True)
    instructions = admin_db.Column(admin_db.Text, nullable=True)
    prescription_required = admin_db.Column(admin_db.Boolean, default=False, nullable=False)


# ── Wellness education ────────────────────────────────────────────────────────
class WellnessCategory(admin_db.Model):
    __tablename__ = "wellness_categories"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    name = admin_db.Column(admin_db.String(80), unique=True, nullable=False)
    slug = admin_db.Column(admin_db.String(90), unique=True, nullable=False)
    icon = admin_db.Column(admin_db.String(12), nullable=False, default="📚")
    articles = admin_db.relationship("WellnessArticle", backref="wellness_category", lazy=True)


class WellnessArticle(admin_db.Model):
    __tablename__ = "wellness_articles"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    category_id = admin_db.Column(
        admin_db.Integer, admin_db.ForeignKey("wellness_categories.id"), nullable=False
    )
    title = admin_db.Column(admin_db.String(180), nullable=False)
    summary = admin_db.Column(admin_db.String(360), nullable=False)
    body = admin_db.Column(admin_db.Text, nullable=False)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = admin_db.Column(
        admin_db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class WellnessQuizQuestion(admin_db.Model):
    __tablename__ = "wellness_quiz_questions"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    quiz_category = admin_db.Column(admin_db.String(50), nullable=False, index=True)
    question = admin_db.Column(admin_db.Text, nullable=False)
    options = admin_db.Column(admin_db.JSON, nullable=False)
    correct_index = admin_db.Column(admin_db.Integer, nullable=False)
    explanation = admin_db.Column(admin_db.Text, nullable=False)
    is_active = admin_db.Column(admin_db.Boolean, default=True, nullable=False)


class WellnessSeedState(admin_db.Model):
    __tablename__ = "wellness_seed_state"
    key = admin_db.Column(admin_db.String(80), primary_key=True)


# ── Medicine Marketplace / Pharmacy Portal Models ─────────────────────────────
# These models intentionally live in the existing SQLAlchemy database so the
# marketplace shares the current admin authentication and database lifecycle.

class PharmacyCompany(admin_db.Model):
    __tablename__ = "pharmacy_companies"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    company_name = admin_db.Column(admin_db.String(180), nullable=False)
    business_type = admin_db.Column(admin_db.String(80), nullable=False)
    owner_name = admin_db.Column(admin_db.String(150), nullable=False)
    address = admin_db.Column(admin_db.Text, nullable=False)
    state = admin_db.Column(admin_db.String(100), nullable=False)
    district = admin_db.Column(admin_db.String(100), nullable=False)
    city = admin_db.Column(admin_db.String(100), nullable=False)
    pincode = admin_db.Column(admin_db.String(10), nullable=False)
    contact_number = admin_db.Column(admin_db.String(20), nullable=False)
    email = admin_db.Column(admin_db.String(150), nullable=False)
    username = admin_db.Column(admin_db.String(120), unique=True, nullable=True)
    website = admin_db.Column(admin_db.String(255), nullable=True)
    drug_license_number = admin_db.Column(admin_db.String(120), nullable=False)
    drug_license_type = admin_db.Column(admin_db.String(100), nullable=True)
    license_authority = admin_db.Column(admin_db.String(180), nullable=True)
    license_valid_from = admin_db.Column(admin_db.Date, nullable=True)
    license_expiry_date = admin_db.Column(admin_db.Date, nullable=True)
    gst_number = admin_db.Column(admin_db.String(40), nullable=True)
    business_registration_number = admin_db.Column(admin_db.String(120), nullable=True)
    password_hash = admin_db.Column(admin_db.String(255), nullable=False)
    status = admin_db.Column(admin_db.String(30), default="pending", nullable=False)
    verification_method = admin_db.Column(admin_db.String(30), default="self_registered", nullable=False)
    ai_verification_status = admin_db.Column(admin_db.String(30), default="pending", nullable=False)
    review_note = admin_db.Column(admin_db.Text, nullable=True)
    verified_at = admin_db.Column(admin_db.DateTime, nullable=True)
    verified_by = admin_db.Column(admin_db.Integer, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)
    documents = admin_db.relationship("PharmacyDocument", backref="pharmacy", lazy=True, cascade="all, delete-orphan")
    pharmacists = admin_db.relationship("Pharmacist", backref="pharmacy", lazy=True, cascade="all, delete-orphan")
    products = admin_db.relationship("MedicineProduct", backref="seller", lazy=True)

    def check_password(self, password):
        return _bcrypt.checkpw(password.encode(), self.password_hash.encode())

    @property
    def is_active_verified(self):
        return self.status == "approved" and not (
            self.license_expiry_date and self.license_expiry_date < datetime.utcnow().date()
        )

    @property
    def status_label(self):
        return {"pending": "Pending Verification", "under_review": "Under Review",
                "approved": "Approved", "rejected": "Rejected",
                "suspended": "Suspended"}.get(self.status, self.status.title())


class PharmacyDocument(admin_db.Model):
    __tablename__ = "pharmacy_documents"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    pharmacy_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("pharmacy_companies.id"), nullable=False)
    document_type = admin_db.Column(admin_db.String(100), nullable=False)
    document_number = admin_db.Column(admin_db.String(120), nullable=True)
    filename = admin_db.Column(admin_db.String(300), nullable=False)
    file_path = admin_db.Column(admin_db.String(500), nullable=False)
    expiry_date = admin_db.Column(admin_db.Date, nullable=True)
    verification_status = admin_db.Column(admin_db.String(20), default="pending", nullable=False)
    ai_status = admin_db.Column(admin_db.String(30), default="pending_ai_review", nullable=False)
    ai_flags = admin_db.Column(admin_db.Text, nullable=True)
    verified_by = admin_db.Column(admin_db.Integer, nullable=True)
    verified_at = admin_db.Column(admin_db.DateTime, nullable=True)
    uploaded_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


class Pharmacist(admin_db.Model):
    __tablename__ = "pharmacists"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    pharmacy_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("pharmacy_companies.id"), nullable=False)
    full_name = admin_db.Column(admin_db.String(150), nullable=False)
    qualification = admin_db.Column(admin_db.String(180), nullable=True)
    registration_number = admin_db.Column(admin_db.String(120), nullable=True)
    registration_authority = admin_db.Column(admin_db.String(180), nullable=True)
    contact_number = admin_db.Column(admin_db.String(20), nullable=True)
    expiry_date = admin_db.Column(admin_db.Date, nullable=True)
    verification_status = admin_db.Column(admin_db.String(20), default="pending", nullable=False)
    review_note = admin_db.Column(admin_db.Text, nullable=True)
    verified_by = admin_db.Column(admin_db.Integer, nullable=True)
    verified_at = admin_db.Column(admin_db.DateTime, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)
    documents = admin_db.relationship("PharmacistDocument", backref="pharmacist", lazy=True, cascade="all, delete-orphan")

    @property
    def is_verified(self):
        return self.verification_status == "verified" and not (
            self.expiry_date and self.expiry_date < datetime.utcnow().date()
        )


class PharmacistDocument(admin_db.Model):
    __tablename__ = "pharmacist_documents"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    pharmacist_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("pharmacists.id"), nullable=False)
    document_type = admin_db.Column(admin_db.String(100), nullable=False)
    filename = admin_db.Column(admin_db.String(300), nullable=False)
    file_path = admin_db.Column(admin_db.String(500), nullable=False)
    expiry_date = admin_db.Column(admin_db.Date, nullable=True)
    verification_status = admin_db.Column(admin_db.String(20), default="pending", nullable=False)
    ai_status = admin_db.Column(admin_db.String(30), default="pending_ai_review", nullable=False)
    ai_flags = admin_db.Column(admin_db.Text, nullable=True)
    verified_by = admin_db.Column(admin_db.Integer, nullable=True)
    verified_at = admin_db.Column(admin_db.DateTime, nullable=True)
    uploaded_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


class MedicineProduct(admin_db.Model):
    __tablename__ = "medicine_products"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    seller_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("pharmacy_companies.id"), nullable=False)
    medicine_name = admin_db.Column(admin_db.String(180), nullable=False)
    generic_name = admin_db.Column(admin_db.String(180), nullable=True)
    active_ingredient = admin_db.Column(admin_db.String(180), nullable=True)
    brand_name = admin_db.Column(admin_db.String(150), nullable=True)
    manufacturer = admin_db.Column(admin_db.String(180), nullable=True)
    strength = admin_db.Column(admin_db.String(100), nullable=True)
    dosage_form = admin_db.Column(admin_db.String(60), nullable=True)
    pack_size = admin_db.Column(admin_db.String(80), nullable=True)
    price = admin_db.Column(admin_db.Numeric(10, 2), nullable=False)
    stock = admin_db.Column(admin_db.Integer, default=0, nullable=False)
    low_stock_threshold = admin_db.Column(admin_db.Integer, default=5, nullable=False)
    manufacturing_date = admin_db.Column(admin_db.Date, nullable=True)
    expiry_date = admin_db.Column(admin_db.Date, nullable=False)
    batch_number = admin_db.Column(admin_db.String(100), nullable=True)
    prescription_required = admin_db.Column(admin_db.Boolean, default=False, nullable=False)
    product_information = admin_db.Column(admin_db.Text, nullable=True)
    storage_information = admin_db.Column(admin_db.Text, nullable=True)
    photo_path = admin_db.Column(admin_db.String(500), nullable=False, default="")
    status = admin_db.Column(admin_db.String(30), default="pending", nullable=False)
    safety_flag = admin_db.Column(admin_db.Text, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)
    updated_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)
    order_items = admin_db.relationship("MedicineOrderItem", backref="product", lazy=True)
    reports = admin_db.relationship("ProductReport", backref="product", lazy=True)
    recalls = admin_db.relationship("Recall", backref="product", lazy=True)

    @property
    def is_expired(self):
        return bool(self.expiry_date and self.expiry_date < datetime.utcnow().date())

    @property
    def can_order(self):
        return self.status == "approved" and self.stock > 0 and not self.is_expired and not self.recalls

    @property
    def availability_label(self):
        if self.is_expired or self.status == "expired":
            return "Expired"
        if self.status == "recalled" or self.recalls:
            return "Recalled"
        if self.stock <= 0:
            return "Out of stock"
        if self.stock <= self.low_stock_threshold:
            return "Low stock"
        return "In stock"


class MedicineOrder(admin_db.Model):
    __tablename__ = "medicine_orders"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    order_number = admin_db.Column(admin_db.String(40), unique=True, nullable=False)
    patient_id = admin_db.Column(admin_db.Integer, nullable=False)
    seller_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("pharmacy_companies.id"), nullable=False)
    prescription_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("prescriptions.id"), nullable=True)
    prescription_submission_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("marketplace_prescriptions.id"), nullable=True)
    order_status = admin_db.Column(admin_db.String(35), default="placed", nullable=False)
    prescription_verification_status = admin_db.Column(admin_db.String(25), default="not_required", nullable=False)
    total_amount = admin_db.Column(admin_db.Numeric(10, 2), nullable=False)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)
    items = admin_db.relationship("MedicineOrderItem", backref="order", lazy=True, cascade="all, delete-orphan")
    seller = admin_db.relationship("PharmacyCompany", backref=admin_db.backref("orders", lazy=True))
    prescription = admin_db.relationship("Prescription", foreign_keys=[prescription_id])


class MedicineOrderItem(admin_db.Model):
    __tablename__ = "medicine_order_items"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    order_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("medicine_orders.id"), nullable=False)
    product_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("medicine_products.id"), nullable=False)
    quantity = admin_db.Column(admin_db.Integer, nullable=False)
    price = admin_db.Column(admin_db.Numeric(10, 2), nullable=False)


class MarketplacePrescription(admin_db.Model):
    __tablename__ = "marketplace_prescriptions"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    patient_id = admin_db.Column(admin_db.Integer, nullable=False)
    seller_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("pharmacy_companies.id"), nullable=False)
    product_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("medicine_products.id"), nullable=False)
    filename = admin_db.Column(admin_db.String(300), nullable=False)
    file_path = admin_db.Column(admin_db.String(500), nullable=False)
    verification_status = admin_db.Column(admin_db.String(25), default="pending", nullable=False)
    pharmacist_note = admin_db.Column(admin_db.Text, nullable=True)
    reviewed_by = admin_db.Column(admin_db.Integer, nullable=True)
    reviewed_at = admin_db.Column(admin_db.DateTime, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)
    orders = admin_db.relationship("MedicineOrder", backref="prescription_submission", lazy=True)


class PrescriptionOrderProof(admin_db.Model):
    """Minimal, order-scoped proof linking an authored prescription to a sale."""
    __tablename__ = "prescription_order_proofs"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    prescription_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("prescriptions.id"), nullable=False)
    patient_id = admin_db.Column(admin_db.Integer, nullable=False)
    seller_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("pharmacy_companies.id"), nullable=False)
    product_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("medicine_products.id"), nullable=False)
    order_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("medicine_orders.id"), nullable=False, unique=True)
    prescription_reference = admin_db.Column(admin_db.String(40), nullable=False)
    submitted_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow, nullable=False)
    prescription = admin_db.relationship("Prescription")
    order = admin_db.relationship("MedicineOrder", backref=admin_db.backref("authored_prescription_proof", uselist=False))


class ProductReport(admin_db.Model):
    __tablename__ = "product_reports"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    product_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("medicine_products.id"), nullable=False)
    reported_by = admin_db.Column(admin_db.Integer, nullable=False)
    reason = admin_db.Column(admin_db.String(100), nullable=False)
    description = admin_db.Column(admin_db.Text, nullable=True)
    status = admin_db.Column(admin_db.String(20), default="open", nullable=False)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)
    resolved_at = admin_db.Column(admin_db.DateTime, nullable=True)


class Recall(admin_db.Model):
    __tablename__ = "medicine_recalls"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    product_id = admin_db.Column(admin_db.Integer, admin_db.ForeignKey("medicine_products.id"), nullable=False)
    batch_number = admin_db.Column(admin_db.String(100), nullable=True)
    reason = admin_db.Column(admin_db.Text, nullable=False)
    status = admin_db.Column(admin_db.String(20), default="active", nullable=False)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


class MarketplaceAuditLog(admin_db.Model):
    __tablename__ = "marketplace_audit_logs"
    id = admin_db.Column(admin_db.Integer, primary_key=True)
    action = admin_db.Column(admin_db.String(100), nullable=False)
    admin_id = admin_db.Column(admin_db.Integer, nullable=True)
    object_type = admin_db.Column(admin_db.String(50), nullable=False)
    object_id = admin_db.Column(admin_db.Integer, nullable=False)
    reason = admin_db.Column(admin_db.Text, nullable=True)
    created_at = admin_db.Column(admin_db.DateTime, default=datetime.utcnow)


# ─── Slot helpers ─────────────────────────────────────────────────────────────

def _parse_hhmm(t_str):
    """Return datetime.time from 'HH:MM', 'H:MM AM/PM', or similar. Returns None on failure."""
    if not t_str:
        return None
    t_str = t_str.strip()
    for fmt in ("%H:%M", "%I:%M %p", "%I:%M%p", "%I %p"):
        try:
            return datetime.strptime(t_str, fmt).time()
        except Exception:
            pass
    return None


# Mapping from 3-letter abbreviations to full weekday names
_DAY_SHORT_TO_FULL = {
    "Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday",
    "Thu": "Thursday", "Fri": "Friday", "Sat": "Saturday", "Sun": "Sunday",
}

def _normalize_day(d):
    """Return full weekday name regardless of whether input is abbreviated or full."""
    d = d.strip()
    return _DAY_SHORT_TO_FULL.get(d, d)


def generate_auto_slots(doctor):
    """
    Re-generate 30-min recurring slots from doctor.available_time for every
    day in doctor.available_days.  Handles both '09:00-17:00' (24 h) and
    '9:00 AM - 5:00 PM' (12 h) formats.  Day abbreviations ('Mon') are
    normalised to full names ('Monday') before storing.
    Deletes existing auto-slots first.
    """
    # Delete old auto slots
    admin_db.session.query(DoctorSlot).filter_by(
        doctor_id=doctor.id, slot_type="auto"
    ).delete()

    avail_time = (doctor.available_time or "").strip()
    if not avail_time:
        return

    # Support both "HH:MM-HH:MM" and "H:MM AM - H:MM PM" separators
    if " - " in avail_time:
        parts = avail_time.split(" - ", 1)
    elif "-" in avail_time:
        # Careful: "09:00-17:00" — split only on the dash that is NOT inside a time
        # There is exactly one such dash in a valid 24-h range string.
        parts = avail_time.split("-", 1)
    else:
        return

    if len(parts) != 2:
        return
    from_t = _parse_hhmm(parts[0])
    to_t = _parse_hhmm(parts[1])
    if not from_t or not to_t or from_t >= to_t:
        return

    days = [_normalize_day(d) for d in (doctor.available_days or "").split(",") if d.strip()]
    if not days:
        return

    from datetime import timedelta as _td
    from datetime import datetime as _dt
    base = _dt(2000, 1, 1, from_t.hour, from_t.minute)
    end = _dt(2000, 1, 1, to_t.hour, to_t.minute)
    times = []
    cur = base
    while cur <= end:
        times.append(cur.strftime("%H:%M"))
        cur += _td(minutes=30)

    for day in days:
        for t in times:
            slot = DoctorSlot(
                doctor_id=doctor.id,
                day_of_week=day,
                slot_time=t,
                slot_type="auto",
                status="available",
            )
            admin_db.session.add(slot)


def get_slots_for_date(doctor_id, target_date, patient_username=None):
    """
    Return list of slot dicts for a specific date.
    Filters private slots to only the assigned username.
    Marks each slot with 'booked' if an active appointment exists.
    """
    day_name = target_date.strftime("%A")

    # Recurring slots matching the weekday
    recurring = admin_db.session.query(DoctorSlot).filter_by(
        doctor_id=doctor_id, day_of_week=day_name, slot_date=None
    ).filter(DoctorSlot.status != "disabled").all()

    # Date-specific slots
    specific = admin_db.session.query(DoctorSlot).filter_by(
        doctor_id=doctor_id, slot_date=target_date
    ).filter(DoctorSlot.status != "disabled").all()

    all_slots = list(recurring) + list(specific)

    # Get booked times for this date
    booked_times = set(
        r[0] for r in admin_db.session.query(Appointment.appointment_time)
        .filter_by(doctor_id=doctor_id, appointment_date=target_date)
        .filter(Appointment.status.notin_(["Rejected", "Cancelled"]))
        .all()
    )

    result = []
    seen_times = set()
    for s in sorted(all_slots, key=lambda x: x.slot_time):
        # Skip duplicate times (custom overrides auto for same time)
        if s.slot_time in seen_times:
            continue
        seen_times.add(s.slot_time)

        # Private slot visibility
        if s.is_private:
            if not patient_username or s.assigned_username != patient_username:
                continue

        state = "booked" if s.slot_time in booked_times else "available"
        if s.status == "disabled":
            state = "disabled"

        # Display label: convert HH:MM → 12-hr
        try:
            display = datetime.strptime(s.slot_time, "%H:%M").strftime("%I:%M %p").lstrip("0")
        except Exception:
            display = s.slot_time

        result.append({
            "id": s.id,
            "time": s.slot_time,
            "display": display,
            "state": state,
            "is_private": s.is_private,
            "assigned_username": s.assigned_username,
        })

    return result


ADMIN_PANEL_ACCOUNTS = [
    {
        "username": "shauryagadekar_admin2026",
        "display_name": "Shaurya Nitin Gadekar",
        "role": "admin",
        "password": "nsrshauryagadekar2014",
    },
    {
        "username": "harshthakre_admin2026",
        "display_name": "Harsh Sanjay Thakre",
        "role": "admin",
        "password": "smrharshthakre2013",
    },
    {
        "username": "gadekarshaurya2014",
        "display_name": "Shaurya Nitin Gadekar (Super Admin)",
        "role": "superadmin",
        "password": "shauryagadekar@27052014",
    },
    {
        "username": "thakreharsh2014",
        "display_name": "Harsh Sanjay Thakre  (Super Admin)",
        "role": "superadmin",
        "password": "harshthakre@09112013",
    }
]


def seed_admin_panel():
    for acc in ADMIN_PANEL_ACCOUNTS:
        existing = admin_db.session.query(AdminAccount).filter_by(username=acc["username"]).first()
        if existing:
            if not existing.display_name:
                existing.display_name = acc["display_name"]
        else:
            pw = _bcrypt.hashpw(acc["password"].encode(), _bcrypt.gensalt()).decode()
            admin_db.session.add(
                AdminAccount(
                    username=acc["username"],
                    display_name=acc["display_name"],
                    role=acc["role"],
                    password_hash=pw,
                )
            )
    if admin_db.session.query(AdminAppUser).count() == 0:
        import random as _random
        _random.seed(42)
        cats = ["health","education","medication","symptoms","treatment","diagnosis","nutrition","fitness","mental-health","general"]
        qs = ["diabetes symptoms","blood pressure medication","covid vaccine","headache relief","flu treatment","vitamin D benefits","anxiety management","cancer screening","diet plan","exercise routine","sleep disorders","allergy medicine","heart disease prevention","weight loss tips","prenatal care","physical therapy","online courses","math tutoring","science experiments","history lessons","language learning"]
        for i in range(1, 51):
            pw = _bcrypt.hashpw(f"user{i}pass".encode(), _bcrypt.gensalt()).decode()
            u = AdminAppUser(
                username=f"user{i:03d}",
                email=f"user{i}@example.com",
                password_hash=pw,
                role="admin" if i % 10 == 0 else "user",
                status="inactive" if i % 7 == 0 else "active",
                created_at=datetime.now(timezone.utc) - timedelta(days=_random.randint(1, 365)),
            )
            admin_db.session.add(u)
            admin_db.session.flush()
            for _ in range(_random.randint(0, 30)):
                admin_db.session.add(
                    AdminSearchHistory(
                        user_id=u.id,
                        problem=_random.choice(qs),
                        category=_random.choice(cats),
                        results_count=_random.randint(1, 50),
                        searched_at=datetime.now(timezone.utc) - timedelta(days=_random.randint(0, 60), hours=_random.randint(0, 23)),
                    )
                )
    admin_db.session.commit()


def seed_wellness_content():
    """Add educational starter content without replacing administrator edits."""
    seed_key = "wellness-starter-content-v1"
    if admin_db.session.get(WellnessSeedState, seed_key):
        return
    categories_by_slug = {}
    for name, slug, icon in WELLNESS_CATEGORIES:
        category = WellnessCategory.query.filter_by(slug=slug).first()
        if category is None:
            category = WellnessCategory(name=name, slug=slug, icon=icon)
            admin_db.session.add(category)
            admin_db.session.flush()
        categories_by_slug[slug] = category

    for title, category_slug, summary, body in WELLNESS_ARTICLES:
        existing = WellnessArticle.query.filter_by(title=title).first()
        if existing is None:
            category = categories_by_slug.get(category_slug)
            if category:
                admin_db.session.add(WellnessArticle(
                    category_id=category.id, title=title, summary=summary, body=body
                ))

    for quiz_category, questions in QUIZ_QUESTIONS.items():
        for question_index, (question, options, correct_index, explanation) in enumerate(questions):
            existing = WellnessQuizQuestion.query.filter_by(
                quiz_category=quiz_category, question=question
            ).first()
            if existing is None:
                seeded_options = list(options)
                answer = seeded_options.pop(correct_index)
                seeded_answer_index = question_index % len(options)
                seeded_options.insert(seeded_answer_index, answer)
                admin_db.session.add(WellnessQuizQuestion(
                    quiz_category=quiz_category,
                    question=question,
                    options=seeded_options,
                    correct_index=seeded_answer_index,
                    explanation=explanation,
                ))
    admin_db.session.add(WellnessSeedState(key=seed_key))
    admin_db.session.commit()


class AdminPaginator:
    def __init__(self, items, page, per_page, total):
        self.items = items
        self.page = page
        self.per_page = per_page
        self.total = total
        self.pages = max(1, (total + per_page - 1) // per_page)
        self.has_prev = page > 1
        self.has_next = page < self.pages
        self.prev_num = page - 1
        self.next_num = page + 1

    def iter_pages(self, left_edge=1, right_edge=1, left_current=2, right_current=2):
        last = 0
        for num in range(1, self.pages + 1):
            if (num <= left_edge or self.page - left_current - 1 < num < self.page + right_current or num > self.pages - right_edge):
                if last + 1 != num:
                    yield None
                yield num
                last = num


def admin_panel_login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "admin_id" not in session:
            return redirect(url_for("signin"))
        if session.get("auth_stage") != "complete":
            return redirect(url_for("admin_verify_2fa"))
        return f(*args, **kwargs)
    return decorated


def admin_superadmin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "admin_id" not in session:
            return redirect(url_for("signin"))
        if session.get("auth_stage") != "complete":
            return redirect(url_for("admin_verify_2fa"))
        if session.get("admin_role") != "superadmin":
            flash("Superadmin access required.", "error")
            return redirect(url_for("admin_dashboard"))
        return f(*args, **kwargs)
    return decorated


def get_admin_account():
    if "admin_id" not in session:
        return None
    return admin_db.session.get(AdminAccount, session["admin_id"])


def get_rp_id():
    return request.host.split(":")[0]


def get_origin():
    return request.host_url.rstrip("/")


# ── Migrate existing tables with new columns ──────────────────────────────────

def migrate_db():
    """Safely add new columns to existing PostgreSQL tables."""
    conn = get_db()
    cur = conn.cursor()
    migrations = [
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS regulatory_verification_status VARCHAR(30)",
        """UPDATE doctors SET regulatory_verification_status = 'Pending Verification'
           WHERE regulatory_verification_status IS NULL""",
        "ALTER TABLE doctors ALTER COLUMN regulatory_verification_status SET DEFAULT 'Pending Verification'",
        "ALTER TABLE doctors ALTER COLUMN regulatory_verification_status SET NOT NULL",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS emergency_available BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS emergency_latitude NUMERIC(10,7)",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS emergency_longitude NUMERIC(10,7)",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS emergency_duty_opt_in BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS emergency_duty_consent_at TIMESTAMP",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS emergency_phone_share BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS emergency_phone_share_consent_at TIMESTAMP",
        "ALTER TABLE emergency_requests ADD COLUMN IF NOT EXISTS patient_location_updated_at TIMESTAMP",
        "ALTER TABLE emergency_requests ADD COLUMN IF NOT EXISTS patient_data_redacted_at TIMESTAMP",
        "ALTER TABLE emergency_requests ALTER COLUMN patient_latitude DROP NOT NULL",
        "ALTER TABLE emergency_requests ALTER COLUMN patient_longitude DROP NOT NULL",
        "ALTER TABLE emergency_request_events ADD COLUMN IF NOT EXISTS actor_type VARCHAR(24)",
        "ALTER TABLE emergency_request_events ADD COLUMN IF NOT EXISTS actor_id INTEGER",
        "CREATE INDEX IF NOT EXISTS ix_emergency_requests_status ON emergency_requests (status)",
        "ALTER TABLE appointments ADD COLUMN IF NOT EXISTS completed_at TIMESTAMP",
        "CREATE INDEX IF NOT EXISTS ix_appointments_completed_at ON appointments (completed_at)",
        "ALTER TABLE notifications ADD COLUMN IF NOT EXISTS emergency_request_id INTEGER REFERENCES emergency_requests(id) ON DELETE SET NULL",
        "CREATE INDEX IF NOT EXISTS ix_emergency_requests_status ON emergency_requests (status)",
        "UPDATE doctor_reviews SET status = 'published' WHERE status = 'pending'",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS dob DATE",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS upi_id VARCHAR(100)",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS bank_account_holder VARCHAR(150)",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS profession VARCHAR(120)",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS national_regulatory_authority VARCHAR(160)",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS state_or_ut VARCHAR(100)",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS state_registration_council VARCHAR(180)",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS professional_registration_number VARCHAR(150)",
        "ALTER TABLE doctors DROP CONSTRAINT IF EXISTS doctors_registration_number_key",
        "DROP INDEX IF EXISTS doctors_registration_number_key",
        "ALTER TABLE doctors ALTER COLUMN registration_number TYPE VARCHAR(150)",
        """UPDATE doctors
           SET professional_registration_number = registration_number
           WHERE professional_registration_number IS NULL AND registration_number IS NOT NULL""",
        """CREATE UNIQUE INDEX IF NOT EXISTS doctors_regulatory_registration_unique
           ON doctors (
               lower(btrim(national_regulatory_authority)),
               lower(btrim(state_or_ut)),
               lower(btrim(state_registration_council)),
               lower(btrim(professional_registration_number))
           )
           WHERE national_regulatory_authority IS NOT NULL
             AND btrim(national_regulatory_authority) <> ''
             AND state_or_ut IS NOT NULL
             AND btrim(state_or_ut) <> ''
             AND state_registration_council IS NOT NULL
             AND btrim(state_registration_council) <> ''
             AND professional_registration_number IS NOT NULL
             AND btrim(professional_registration_number) <> ''""",
        "ALTER TABLE appointments ADD COLUMN IF NOT EXISTS payment_status VARCHAR(20) DEFAULT 'Pending'",
        "ALTER TABLE appointments ADD COLUMN IF NOT EXISTS accepted_at TIMESTAMP",
        "ALTER TABLE appointments ADD COLUMN IF NOT EXISTS reason_for_visit TEXT",
        # Cancellation policy columns
        "ALTER TABLE appointments ALTER COLUMN status TYPE VARCHAR(50)",
        "ALTER TABLE appointments ADD COLUMN IF NOT EXISTS payment_completed BOOLEAN DEFAULT FALSE",
        "ALTER TABLE appointments ADD COLUMN IF NOT EXISTS cancelled_by VARCHAR(50)",
        "ALTER TABLE appointments ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMP",
        "ALTER TABLE appointments ADD COLUMN IF NOT EXISTS cancellation_reason TEXT",
        # ── Patient profile columns on users table ────────────────────────────
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS reg_number VARCHAR(20)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS dob DATE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS gender VARCHAR(20)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS mobile VARCHAR(20)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS address TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS blood_group VARCHAR(10)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS emergency_contact VARCHAR(100)",
        # ── Extended patient profile (v2) ─────────────────────────────────────
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS state VARCHAR(100)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS district VARCHAR(100)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS city VARCHAR(100)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS pincode VARCHAR(10)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS emergency_contact_name VARCHAR(100)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS emergency_contact_relationship VARCHAR(60)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS emergency_contact_number VARCHAR(20)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS verification_method VARCHAR(30) DEFAULT 'self_registered'",
        "ALTER TABLE medicine_orders ADD COLUMN IF NOT EXISTS prescription_id INTEGER REFERENCES prescriptions(id)",
        "ALTER TABLE users DROP CONSTRAINT IF EXISTS users_email_key",
        "ALTER TABLE doctors DROP CONSTRAINT IF EXISTS doctors_email_key",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS username VARCHAR(120)",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS verification_method VARCHAR(30) DEFAULT 'self_registered'",
        "ALTER TABLE doctor_documents ADD COLUMN IF NOT EXISTS verification_status VARCHAR(30) DEFAULT 'pending'",
        "ALTER TABLE doctor_documents ADD COLUMN IF NOT EXISTS ai_status VARCHAR(30) DEFAULT 'pending_ai_review'",
        "ALTER TABLE doctor_documents ADD COLUMN IF NOT EXISTS ai_flags TEXT",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS ai_verification_status VARCHAR(30) DEFAULT 'pending'",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS ai_verification_note TEXT",
        "ALTER TABLE doctors ADD COLUMN IF NOT EXISTS verification_completed_at TIMESTAMP",
        "ALTER TABLE pharmacy_companies DROP CONSTRAINT IF EXISTS pharmacy_companies_email_key",
        "ALTER TABLE pharmacy_companies ADD COLUMN IF NOT EXISTS username VARCHAR(120)",
        "ALTER TABLE pharmacy_companies ADD COLUMN IF NOT EXISTS verification_method VARCHAR(30) DEFAULT 'self_registered'",
        "ALTER TABLE pharmacy_companies ADD COLUMN IF NOT EXISTS ai_verification_status VARCHAR(30) DEFAULT 'pending'",
        "ALTER TABLE pharmacy_documents ADD COLUMN IF NOT EXISTS ai_status VARCHAR(30) DEFAULT 'pending_ai_review'",
        "ALTER TABLE pharmacy_documents ADD COLUMN IF NOT EXISTS ai_flags TEXT",
        "ALTER TABLE pharmacist_documents ADD COLUMN IF NOT EXISTS ai_status VARCHAR(30) DEFAULT 'pending_ai_review'",
        "ALTER TABLE pharmacist_documents ADD COLUMN IF NOT EXISTS ai_flags TEXT",
        "ALTER TABLE document_verifications ADD COLUMN IF NOT EXISTS admin_note TEXT",
        "ALTER TABLE document_verifications ADD COLUMN IF NOT EXISTS email_sent BOOLEAN DEFAULT FALSE",
        "ALTER TABLE document_verifications ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",
        "ALTER TABLE medicine_products ADD COLUMN IF NOT EXISTS photo_path VARCHAR(500) DEFAULT ''",
        # Backfill reg_number for users registered before this migration
        "UPDATE users SET reg_number = 'MED' || LPAD(id::text, 6, '0') WHERE reg_number IS NULL",
    ]
    for sql in migrations:
        try:
            cur.execute(sql)
        except Exception as e:
            print(f"Migration warning: {e}")
            # Keep one unavailable legacy table from aborting every later,
            # independent migration in PostgreSQL's current transaction.
            conn.rollback()
    conn.commit()
    cur.close()
    conn.close()


# ── Initialize admin panel DB at startup ──────────────────────────────────────
with app.app_context():
    admin_db.create_all()
    seed_admin_panel()
    seed_wellness_content()



# ══════════════════════════════════════════════════════════════════════════════
# ADMIN USERNAMES & PASSWORDS — EDIT THIS SECTION TO CHANGE ADMIN CREDENTIALS
# Add or remove admins by editing the dictionary below.
# Format: "username": "password"
# ══════════════════════════════════════════════════════════════════════════════
ADMIN_USERS = {
    "shauryagadekar_admin2026": "scrypt:32768:8:1$LySTU8ASTVbrVPzb$7e87b299dc3424f9bab5d4873f7e0cb1f2e3506f79da4506662b509fc095072c98cc318c6e2fff630cebb47e370e6744104191792f3560f05cb485acb77e5e0f",   # Admin 1: Shaurya Nitin Gadekar
    "harshthakre_admin2026": "scrypt:32768:8:1$By2rvIE051bnaZIw$4ddddcaf3597bf8d2cfa866c8a215c45dd6c4a17de1783f713b27b939be43d62a0895564a7eec27415391f782de1e9dad841aab17eab8488ed35795f7412345e",      # Admin 2: Harsh Sanjay Thakre
}
# Admin display names (shown in the hidden admin panel)
ADMIN_DISPLAY = {
    "shauryagadekar_admin2026": "Shaurya Nitin Gadekar",
    "harshthakre_admin2026":    "Harsh Sanjay Thakre",
}
def get_db():
    return psycopg2.connect(
        host="dpg-dbi0fsjbc2fs739o41f0-a.virginia-postgres.render.com",
        database="medicare_user_kcjn",
        user="medicare_user",
        password="me1FtnbBxkrVhvNWsnmZUdhgdLAa0ilm",
        port="5432",
        sslmode="require"
    )


def _username_exists_globally(username):
    """Return whether a username is already used by any account type.

    Email intentionally has no uniqueness rule. Usernames are the shared
    account identifier, so check every authentication/profile table before
    inserting into one of the separate account tables.
    """
    normalized = (username or "").strip().lower()
    if not normalized:
        return False

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT 1 FROM users WHERE LOWER(username)=LOWER(%s) LIMIT 1",
            (normalized,),
        )
        if cur.fetchone():
            return True
    finally:
        cur.close()
        conn.close()

    for model in (Doctor, PharmacyCompany, AdminAccount, AdminAppUser):
        if admin_db.session.query(model.id).filter(
            admin_db.func.lower(model.username) == normalized
        ).first():
            return True

    configured_admin_usernames = [
        account.get("username")
        for account in globals().get("ADMIN_PANEL_ACCOUNTS", [])
    ]
    configured_admin_usernames.extend(
        globals().get("ADMIN_USERS", {}).keys()
    )
    return any(
        configured and configured.strip().lower() == normalized
        for configured in configured_admin_usernames
    )


def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username VARCHAR(100) UNIQUE NOT NULL,
                email VARCHAR(255) NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
    cur.execute("""
            CREATE TABLE IF NOT EXISTS history (
                id SERIAL PRIMARY KEY,
                user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                username VARCHAR(100),
                problem VARCHAR(255),
                suggestions TEXT,
                symptoms TEXT,
                searched_at TIMESTAMP DEFAULT NOW()
            )
        """)
    cur.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'fk_doctor_reviews_user_id_users'
            ) THEN
                ALTER TABLE doctor_reviews
                ADD CONSTRAINT fk_doctor_reviews_user_id_users
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE;
            END IF;
        END $$;
    """)
    conn.commit()
    cur.close()
    conn.close()


try:
    migrate_db()
except Exception as _me:
    print(f"DB migration skipped: {_me}")


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Please sign in to access this page.", "warning")
            return redirect(url_for("signin"))
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    """Protects hidden admin routes — redirects to signin if not admin."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("signin"))
        return f(*args, **kwargs)
    return decorated


def load_medicines():
    data_path = os.path.join(os.path.dirname(__file__), "data", "medicines.json")
    with open(data_path, "r") as f:
        return json.load(f)


HEALTH_TIPS = [
    "Drink at least 8 glasses of water daily to stay hydrated.",
    "Eat a balanced diet rich in fruits, vegetables, and whole grains.",
    "Exercise for at least 30 minutes a day, 5 days a week.",
    "Get 7–9 hours of quality sleep every night.",
    "Avoid smoking and limit alcohol consumption.",
    "Wash your hands frequently to prevent infections.",
    "Schedule regular health check-ups with your doctor.",
    "Maintain a healthy body weight through diet and exercise.",
    "Reduce stress through meditation, yoga, or deep breathing.",
    "Limit processed foods, sugar, and saturated fats.",
    "Include omega-3 fatty acids in your diet (fish, walnuts, flaxseeds).",
    "Take vitamin D supplements if you have limited sun exposure.",
    "Practice good posture to avoid back and neck pain.",
    "Protect your skin from UV rays with sunscreen (SPF 30+).",
    "Eat breakfast every day to fuel your metabolism.",
    "Limit screen time and take breaks every hour.",
    "Keep a consistent daily routine for better mental health.",
    "Stay socially connected with friends and family.",
    "Learn to recognize signs of mental health issues and seek help.",
    "Avoid skipping meals — eat small portions throughout the day.",
    "Choose stairs over elevators whenever possible.",
    "Stretch for 5–10 minutes every morning.",
    "Eat more fiber to improve digestive health.",
    "Limit sodium intake to reduce blood pressure risk.",
    "Have your blood pressure checked regularly.",
    "Monitor your blood sugar if you have diabetes risk factors.",
    "Keep cholesterol levels in check with a heart-healthy diet.",
    "Use a helmet when riding a bicycle or motorcycle.",
    "Always wear a seatbelt when in a vehicle.",
    "Stay up to date with all recommended vaccinations.",
    "Avoid self-medicating — always consult a doctor.",
    "Learn basic first aid and CPR techniques.",
    "Keep a well-stocked first aid kit at home.",
    "Reduce caffeine intake if you have trouble sleeping.",
    "Practice mindfulness to reduce anxiety and stress.",
    "Limit sugary drinks and replace them with water or herbal tea.",
    "Read food labels to understand what you are consuming.",
    "Avoid eating late at night — stop eating 2–3 hours before bed.",
    "Keep your living environment clean and dust-free.",
    "Use air purifiers if you live in a high-pollution area.",
    "Get your eyes checked every 1–2 years.",
    "Visit the dentist every 6 months for cleaning and check-ups.",
    "Floss your teeth daily to prevent gum disease.",
    "Protect your hearing — avoid prolonged exposure to loud noise.",
    "Stay active during pregnancy with doctor-approved exercises.",
    "Breastfeed your baby if possible for at least 6 months.",
    "Track your menstrual cycle for early detection of irregularities.",
    "Perform monthly breast self-exams.",
    "Men over 50 should get a prostate screening.",
    "Women over 40 should get regular mammograms.",
    "Get a colorectal cancer screening starting at age 45.",
    "Avoid prolonged sitting — stand and walk every 30 minutes.",
    "Try intermittent fasting to improve metabolic health.",
    "Include probiotic-rich foods like yogurt and kefir in your diet.",
    "Eat slowly and chew thoroughly to improve digestion.",
    "Stay positive — a positive mindset boosts immunity.",
    "Laugh often — laughter is proven to reduce stress hormones.",
    "Spend time in nature to improve mental well-being.",
    "Garden or do outdoor activities to get fresh air and sunlight.",
    "Practice gratitude — write 3 things you are grateful for daily.",
    "Keep a health journal to track your diet, sleep, and exercise.",
    "Do strength training at least 2 days per week.",
    "Include cardio exercises like walking, running, or cycling.",
    "Try swimming — it is excellent for full-body fitness.",
    "Yoga improves flexibility, balance, and mental clarity.",
    "Pilates strengthens your core and improves posture.",
    "Dancing is a fun and effective cardio workout.",
    "Avoid sitting with crossed legs for long periods.",
    "Elevate your legs when resting to improve blood circulation.",
    "Cold showers can boost immunity and improve alertness.",
    "Steam inhalation helps with respiratory issues.",
    "Ginger tea is effective for nausea and inflammation.",
    "Turmeric has powerful anti-inflammatory properties.",
    "Honey is a natural antibiotic and soothes sore throats.",
    "Apple cider vinegar can help with digestion and blood sugar.",
    "Garlic is a natural immune booster.",
    "Lemon water in the morning supports detoxification.",
    "Green tea is rich in antioxidants and supports heart health.",
    "Chamomile tea promotes relaxation and better sleep.",
    "Peppermint tea relieves headaches and digestive issues.",
    "Eat more leafy greens like spinach, kale, and broccoli.",
    "Include colorful vegetables — the more color, the more nutrients.",
    "Nuts and seeds are excellent sources of healthy fats.",
    "Avocados provide heart-healthy monounsaturated fats.",
    "Berries are among the highest-antioxidant foods available.",
    "Legumes like beans and lentils are high in protein and fiber.",
    "Whole grain bread is healthier than white refined bread.",
    "Sweet potatoes are rich in beta-carotene and fiber.",
    "Eggs are a complete protein source with essential nutrients.",
    "Salmon is one of the best sources of omega-3 fatty acids.",
    "Drink warm milk before bed to promote better sleep.",
    "Keep your bedroom cool and dark for better sleep quality.",
    "Avoid checking your phone first thing in the morning.",
    "Spend the first 30 minutes of your day without screens.",
    "Set boundaries around work to maintain work-life balance.",
    "Take mental health days when needed — rest is productive.",
    "Talk to a therapist or counselor when feeling overwhelmed.",
    "Practice deep diaphragmatic breathing for 5 minutes daily.",
    "Cold therapy (ice baths) reduces muscle soreness after workouts.",
    "Massage therapy can reduce muscle tension and stress.",
    "Acupuncture may help with chronic pain and stress.",
    "Tai Chi is gentle and effective for balance and flexibility.",
    "Foam rolling helps release tight muscles.",
    "Wear supportive footwear to prevent foot and back problems.",
    "Stretch your hip flexors if you sit all day.",
    "Do neck stretches to prevent computer-related neck pain.",
    "Rest your eyes with the 20-20-20 rule: every 20 minutes, look 20 feet away for 20 seconds.",
    "Blue light glasses can reduce eye strain from screens.",
    "Maintain proper hydration during exercise.",
    "Replace electrolytes after intense sweating.",
    "Eat protein within 30 minutes after a workout.",
    "Warm up before exercise to prevent injury.",
    "Cool down and stretch after every workout.",
    "Do not exercise on an empty stomach — eat a light snack.",
    "Listen to your body and rest when you feel pain.",
    "Overtraining can be harmful — rest days are essential.",
    "Track your steps — aim for 10,000 steps per day.",
    "Stand desks can help reduce the impact of prolonged sitting.",
    "Keep your workspace ergonomically organized.",
    "Wear a back brace if you have chronic lower back pain.",
    "Orthotics can correct gait issues and prevent joint pain.",
    "Do pelvic floor exercises to prevent incontinence.",
    "Kegel exercises are beneficial for both men and women.",
    "Avoid drinking too much liquid before bed to prevent nighttime waking.",
    "Practice progressive muscle relaxation for better sleep.",
    "Visualize calming scenes when you cannot fall asleep.",
    "Journaling before bed helps clear your mind.",
    "Consistent wake times are more important than consistent bedtimes.",
    "Nap for no more than 20–30 minutes to avoid grogginess.",
    "Spend time with pets — they reduce stress and loneliness.",
    "Volunteering and helping others improves mental health.",
    "Learn a new skill — mental stimulation protects brain health.",
    "Read for at least 20 minutes daily.",
    "Play brain games like puzzles and chess to stay mentally sharp.",
    "Travel and new experiences create lasting happiness.",
    "Music therapy can reduce anxiety and improve mood.",
    "Art therapy is effective for trauma and emotional healing.",
    "Writing therapy helps process difficult emotions.",
    "Support groups can be invaluable for chronic illness management.",
    "Track your moods using an app or journal.",
    "Recognize burnout early: fatigue, cynicism, reduced effectiveness.",
    "Set realistic goals to avoid feeling overwhelmed.",
    "Practice saying no — boundaries protect your energy.",
    "Spend time alone to recharge if you are introverted.",
    "Extroverts should seek social activities for energy.",
    "Forgiveness reduces stress and improves heart health.",
    "Compassion toward yourself and others reduces cortisol.",
    "Altruism and giving increase happiness hormones.",
    "Connect with your sense of purpose and meaning in life.",
    "Regular spiritual or religious practice improves mental health.",
    "Nature walks lower cortisol and blood pressure.",
    "Gardening reduces depression and anxiety.",
    "Pet therapy is used clinically for depression and PTSD.",
    "Volunteering extends lifespan and reduces depression.",
    "Strong social ties are the #1 predictor of longevity.",
    "Marriage and committed relationships correlate with better health.",
    "Loneliness has the same health impact as smoking 15 cigarettes a day.",
    "Keep in touch with old friends — social capital is health capital.",
    "Cook at home more often — restaurant food is higher in calories and sodium.",
    "Meal prep on weekends to make healthy eating easier during the week.",
    "Avoid eating while distracted — mindful eating reduces overeating.",
    "Use smaller plates to naturally control portion sizes.",
    "Eat the rainbow — each color represents different phytonutrients.",
    "Avoid crash diets — they slow metabolism and cause muscle loss.",
    "Intermittent fasting (16:8) is effective for weight management.",
    "Stay consistent — health is built through daily habits, not perfection.",
    "Small changes add up — you do not need a dramatic overhaul.",
    "Celebrate non-scale victories: energy, mood, and strength.",
    "Progress over perfection is the key to long-term health.",
    "Make health fun — find activities you genuinely enjoy.",
    "Health is wealth — invest in it daily.",
    "Prevention is always better than cure.",
    "Your body is your most important asset — treat it accordingly.",
    "Aging gracefully is possible with consistent healthy habits.",
    "It is never too late to start living a healthier life.",
    "Even 5 minutes of exercise is better than none.",
    "Start small and build gradually — consistency beats intensity.",
    "Find an accountability partner for fitness goals.",
    "Join a class or club to make exercise social.",
    "Set specific, measurable, achievable health goals.",
    "Review your health goals monthly and adjust as needed.",
    "Reward yourself (non-food rewards) when you reach milestones.",
    "Document your health journey with photos and notes.",
    "Use a fitness tracker to stay motivated.",
    "Apps like MyFitnessPal can help track nutrition.",
    "Headspace or Calm apps can guide meditation practice.",
    "Sleep tracking apps can identify poor sleep patterns.",
    "Regular health apps help manage chronic conditions.",
    "Telemedicine makes access to doctors easier than ever.",
    "Do not delay seeking medical care — early detection saves lives.",
    "Know your family health history — it affects your risk factors.",
    "Get genetic testing if you have a strong family history of disease.",
    "Ask your doctor about age-appropriate cancer screenings.",
    "Know the warning signs of a heart attack and stroke.",
    "FAST: Face drooping, Arm weakness, Speech difficulty, Time to call 911.",
    "Signs of a heart attack: chest pain, shortness of breath, left arm pain.",
    "Carry nitroglycerin if prescribed for heart conditions.",
    "Always carry a list of your medications.",
    "Wear a medical ID bracelet if you have serious conditions.",
    "Learn the Heimlich maneuver — it can save a life.",
    "Know your blood type in case of emergency.",
    "Keep an emergency contact list accessible on your phone.",
    "Inform loved ones about your medical conditions.",
    "Have a healthcare proxy or advance directive in place.",
    "Mental health is just as important as physical health.",
    "Seek help without shame — there is no weakness in asking for support.",
    "Depression and anxiety are medical conditions, not character flaws.",
    "ADHD, autism, and other neurodivergences deserve understanding.",
    "Check in on your friends — mental health crises often go unnoticed.",
    "Suicide hotlines are available 24/7 — you are not alone.",
    "Recovery is possible — do not give up on yourself or others.",
    "Self-care is not selfish — it enables you to care for others.",
    "Prioritize your health — everything else depends on it.",
    "Drink herbal tea instead of sugary beverages.",
    "Fermented foods improve gut microbiome health.",
    "Prebiotic foods (onions, garlic, bananas) feed good bacteria.",
    "A healthy gut supports immunity and mental health.",
    "The gut-brain axis connects your digestive and nervous systems.",
    "Chronic inflammation is linked to most modern diseases.",
    "Anti-inflammatory foods include berries, fatty fish, and olive oil.",
    "Reduce inflammatory foods: processed meats, refined carbs, sugar.",
    "Fasting can trigger cellular autophagy (cellular cleanup).",
    "Cold exposure activates brown fat and boosts metabolism.",
    "Sauna use is linked to lower cardiovascular disease risk.",
    "Breathwork techniques like Wim Hof improve stress response.",
    "Time in nature (green spaces) measurably improves mood.",
    "Forest bathing (Shinrin-yoku) lowers cortisol and blood pressure.",
    "Adequate magnesium supports sleep, mood, and muscle function.",
    "Most people are deficient in vitamin D, magnesium, and zinc.",
    "B12 deficiency is common in vegetarians and vegans — supplement it.",
    "Iron deficiency is the most common nutritional deficiency worldwide.",
    "Calcium and vitamin D together support bone density.",
    "Potassium-rich foods (bananas, potatoes) support heart and muscle health.",
    "Antioxidants protect your cells from oxidative stress.",
    "Polyphenols in dark chocolate have cardioprotective effects.",
    "Curcumin in turmeric is one of the most powerful natural anti-inflammatories.",
    "Quercetin in apples and onions reduces allergy symptoms.",
    "Lycopene in tomatoes is linked to reduced prostate cancer risk.",
    "Sulforaphane in broccoli is a powerful cancer-fighting compound.",
    "Collagen supports skin elasticity and joint health.",
    "Hyaluronic acid supports joint lubrication and skin moisture.",
    "CoQ10 supports mitochondrial energy production and heart health.",
    "Alpha-lipoic acid is a potent antioxidant that supports nerve health.",
    "Ashwagandha is an adaptogen that reduces cortisol and stress.",
    "Rhodiola helps with mental fatigue and resilience under stress.",
    "Lion's mane mushroom supports cognitive function and nerve growth.",
    "Melatonin supplementation helps reset circadian rhythm.",
    "L-theanine (in tea) promotes calm focus without drowsiness.",
    "5-HTP supports serotonin production and mood stability.",
    "Milk thistle supports liver detoxification.",
    "Elderberry is a powerful antiviral and immune booster.",
    "Zinc lozenges can reduce cold duration if taken at onset.",
    "Vitamin C in high doses can reduce the severity of infections.",
    "Probiotics reduce antibiotic-associated diarrhea.",
    "Digestive enzymes improve nutrient absorption after meals.",
    "Apple cider vinegar before meals may improve digestion.",
    "Psyllium husk is an excellent soluble fiber for gut health.",
    "Aloe vera juice supports gut health and acid reflux.",
    "Berberine has powerful blood sugar and cholesterol-lowering effects.",
    "Cinnamon improves insulin sensitivity.",
    "Chromium picolinate supports blood sugar regulation.",
    "Bitter melon is used traditionally to manage blood sugar.",
    "Fenugreek seeds slow sugar absorption in digestion.",
    "Hawthorn berry supports cardiovascular health.",
    "Aged garlic extract significantly reduces blood pressure.",
    "Hibiscus tea lowers blood pressure naturally.",
    "Regular sauna use mimics cardio benefits.",
    "Zone 2 cardio training is optimal for mitochondrial health.",
    "VO2 max is the best predictor of long-term health and longevity.",
    "Grip strength is a surprising predictor of overall health.",
    "Balance training reduces fall risk in older adults.",
    "Flexibility training prevents injury and improves mobility.",
    "Compound movements (squats, deadlifts) maximize hormonal response.",
    "Heavy resistance training protects bone density as we age.",
    "Muscle mass is strongly correlated with longevity.",
    "Protein intake should be 1.6–2.2g per kg body weight for active people.",
    "Creatine monohydrate is the most researched and effective supplement.",
    "Caffeine is effective for improving athletic performance.",
    "Beetroot juice improves endurance through nitrate conversion.",
    "Tart cherry juice reduces exercise-induced muscle soreness.",
    "Adequate sleep is the most powerful recovery tool available.",
    "Growth hormone is primarily released during deep sleep.",
    "Sleep deprivation increases cortisol and decreases testosterone.",
    "Alcohol disrupts REM sleep and impairs recovery.",
    "Smoking significantly increases the risk of lung cancer and heart disease.",
    "Secondhand smoke is harmful to children and non-smokers.",
    "Sugary drinks increase diabetes risk independent of weight.",
    "Processed meats are classified as Group 1 carcinogens by WHO.",
    "Air fresheners and candles release volatile organic compounds (VOCs).",
    "BPA and phthalates in plastics are endocrine disruptors — use glass or stainless.",
    "Fluoride in toothpaste prevents cavities — but do not swallow it.",
    "Oil pulling (swishing coconut oil) may reduce oral bacteria.",
    "Water flossers are more effective than string floss for some people.",
    "Brush your teeth for 2 minutes, twice a day.",
    "Replace your toothbrush every 3 months.",
    "Regular flossing reduces the risk of heart disease.",
    "Gum disease bacteria can travel to the heart and brain.",
    "The health of your mouth reflects the health of your entire body.",
]

YOGA_POSES = [
    {"name": "Mountain Pose (Tadasana)", "image": "https://images.unsplash.com/photo-1544367567-0f2fcb009e0b?w=400&q=80", "benefits": "Improves posture, strengthens thighs and ankles, increases body awareness and steadiness.", "difficulty": "Beginner", "duration": "30–60 seconds"},
    {"name": "Downward Dog (Adho Mukha Svanasana)", "image": "https://images.unsplash.com/photo-1506126613408-eca07ce68773?w=400&q=80", "benefits": "Stretches hamstrings, calves, and spine. Builds arm and shoulder strength. Energizes the body.", "difficulty": "Beginner", "duration": "1–3 minutes"},
    {"name": "Warrior I (Virabhadrasana I)", "image": "https://images.unsplash.com/photo-1599901860904-17e6ed7083a0?w=400&q=80", "benefits": "Builds strength in legs and core, improves balance, opens hips and chest.", "difficulty": "Beginner", "duration": "30–60 seconds each side"},
    {"name": "Warrior II (Virabhadrasana II)", "image": "https://images.unsplash.com/photo-1575052814086-f385e2e2ad1b?w=400&q=80", "benefits": "Strengthens legs and arms, improves focus and stamina, stretches hips and groin.", "difficulty": "Beginner", "duration": "30–60 seconds each side"},
    {"name": "Tree Pose (Vrksasana)", "image": "https://images.unsplash.com/photo-1510894347713-fc3ed6fdf539?w=400&q=80", "benefits": "Improves balance and concentration, strengthens legs, opens hips.", "difficulty": "Beginner", "duration": "30–60 seconds each side"},
    {"name": "Child's Pose (Balasana)", "image": "https://images.unsplash.com/photo-1552196563-55cd4e45efb3?w=400&q=80", "benefits": "Gently stretches hips, thighs, and ankles. Relieves stress and calms the mind.", "difficulty": "Beginner", "duration": "1–3 minutes"},
    {"name": "Cobra Pose (Bhujangasana)", "image": "https://images.unsplash.com/photo-1544367567-0f2fcb009e0b?w=400&q=80", "benefits": "Strengthens spine, opens chest, stimulates abdominal organs, relieves back pain.", "difficulty": "Beginner", "duration": "15–30 seconds"},
    {"name": "Bridge Pose (Setu Bandha Sarvangasana)", "image": "https://images.unsplash.com/photo-1506126613408-eca07ce68773?w=400&q=80", "benefits": "Strengthens glutes, hamstrings, and back. Opens chest. Calms the nervous system.", "difficulty": "Beginner", "duration": "30–60 seconds"},
    {"name": "Seated Forward Bend (Paschimottanasana)", "image": "https://images.unsplash.com/photo-1599901860904-17e6ed7083a0?w=400&q=80", "benefits": "Stretches hamstrings and spine, calms the brain, relieves stress and mild depression.", "difficulty": "Intermediate", "duration": "1–3 minutes"},
    {"name": "Pigeon Pose (Eka Pada Rajakapotasana)", "image": "https://images.unsplash.com/photo-1575052814086-f385e2e2ad1b?w=400&q=80", "benefits": "Opens hips deeply, stretches hip flexors and rotators, relieves lower back pain.", "difficulty": "Intermediate", "duration": "1–3 minutes each side"},
    {"name": "Triangle Pose (Trikonasana)", "image": "https://images.unsplash.com/photo-1510894347713-fc3ed6fdf539?w=400&q=80", "benefits": "Stretches legs, hips, and spine. Strengthens core. Improves digestion and balance.", "difficulty": "Beginner", "duration": "30–60 seconds each side"},
    {"name": "Plank Pose (Phalakasana)", "image": "https://images.unsplash.com/photo-1552196563-55cd4e45efb3?w=400&q=80", "benefits": "Builds core, arm, and shoulder strength. Tones the abdomen. Improves posture.", "difficulty": "Beginner", "duration": "30–60 seconds"},
    {"name": "Camel Pose (Ustrasana)", "image": "https://images.unsplash.com/photo-1506126613408-eca07ce68773?w=400&q=80", "benefits": "Opens chest and throat, stretches front body, stimulates kidneys and adrenal glands.", "difficulty": "Intermediate", "duration": "20–30 seconds"},
    {"name": "Boat Pose (Navasana)", "image": "https://images.unsplash.com/photo-1599901860904-17e6ed7083a0?w=400&q=80", "benefits": "Strengthens core and hip flexors, tones abdominal muscles, improves balance.", "difficulty": "Intermediate", "duration": "30–60 seconds"},
    {"name": "Headstand (Sirsasana)", "image": "https://images.unsplash.com/photo-1575052814086-f385e2e2ad1b?w=400&q=80", "benefits": "Increases blood flow to brain, builds shoulder and arm strength, calms the nervous system.", "difficulty": "Advanced", "duration": "30 seconds to 3 minutes"},
    {"name": "Shoulder Stand (Sarvangasana)", "image": "https://images.unsplash.com/photo-1510894347713-fc3ed6fdf539?w=400&q=80", "benefits": "Stimulates thyroid gland, improves blood circulation, calms the nervous system.", "difficulty": "Advanced", "duration": "1–5 minutes"},
    {"name": "Lotus Pose (Padmasana)", "image": "https://images.unsplash.com/photo-1552196563-55cd4e45efb3?w=400&q=80", "benefits": "Opens hips and knees, improves posture for meditation, calms the mind.", "difficulty": "Advanced", "duration": "5–30 minutes"},
    {"name": "Corpse Pose (Savasana)", "image": "https://images.unsplash.com/photo-1544367567-0f2fcb009e0b?w=400&q=80", "benefits": "Promotes deep relaxation, reduces stress and fatigue, integrates benefits of practice.", "difficulty": "Beginner", "duration": "5–15 minutes"},
    {"name": "Extended Side Angle (Utthita Parsvakonasana)", "image": "https://images.unsplash.com/photo-1506126613408-eca07ce68773?w=400&q=80", "benefits": "Strengthens legs, stretches sides, improves endurance and stability.", "difficulty": "Beginner", "duration": "30–60 seconds each side"},
    {"name": "Happy Baby (Ananda Balasana)", "image": "https://images.unsplash.com/photo-1599901860904-17e6ed7083a0?w=400&q=80", "benefits": "Releases lower back, stretches inner groin, calms the nervous system.", "difficulty": "Beginner", "duration": "1–2 minutes"},
    {"name": "Crow Pose (Bakasana)", "image": "https://images.unsplash.com/photo-1575052814086-f385e2e2ad1b?w=400&q=80", "benefits": "Builds arm and wrist strength, tones core, improves balance and concentration.", "difficulty": "Advanced", "duration": "10–30 seconds"},
    {"name": "Half Moon Pose (Ardha Chandrasana)", "image": "https://images.unsplash.com/photo-1510894347713-fc3ed6fdf539?w=400&q=80", "benefits": "Strengthens legs and core, improves balance, stretches hamstrings and spine.", "difficulty": "Intermediate", "duration": "30–60 seconds each side"},
    {"name": "Supine Twist (Supta Matsyendrasana)", "image": "https://images.unsplash.com/photo-1552196563-55cd4e45efb3?w=400&q=80", "benefits": "Releases spine, massages abdominal organs, reduces stress and tension.", "difficulty": "Beginner", "duration": "1–2 minutes each side"},
    {"name": "Half Pigeon (Ardha Kapotasana)", "image": "https://images.unsplash.com/photo-1544367567-0f2fcb009e0b?w=400&q=80", "benefits": "Releases hip tension, stretches piriformis, reduces sciatic nerve pain.", "difficulty": "Intermediate", "duration": "1–2 minutes each side"},
]


# ─── Public Routes ─────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


def _emergency_public_request():
    if not request.is_json:
        abort(415)
    data = request.get_json(silent=True) or {}
    token = str(data.get("token", "")).strip()
    if len(token) < 32:
        return None
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return admin_db.session.query(EmergencyRequest).filter_by(
        public_token_hash=digest
    ).first()


def _emergency_patient_tracking(emergency):
    patient_location = None
    patient_updated = emergency.patient_location_updated_at
    if (
        not emergency.patient_data_redacted_at
        and emergency.patient_latitude is not None
        and emergency.patient_longitude is not None
    ):
        patient_location = {
            "latitude": float(emergency.patient_latitude),
            "longitude": float(emergency.patient_longitude),
            "updated_at": local_datetime(patient_updated),
        }
    patient_location_stale = True
    if patient_updated:
        updated = patient_updated
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        patient_location_stale = (
            0 <= (datetime.now(timezone.utc) - updated).total_seconds()
            <= EMERGENCY_LOCATION_STALE_SECONDS
        )
    payload = {
        "doctor": None,
        "doctor_location": None,
        "patient_location": patient_location,
        "patient_location_stale": patient_location_stale,
        "patient_data_redacted": bool(emergency.patient_data_redacted_at),
        "location_stale": True,
    }
    if emergency.status not in ACTIVE_EMERGENCY_STATUSES or not emergency.current_doctor_id:
        return payload

    doctor = admin_db.session.get(Doctor, emergency.current_doctor_id)
    if not doctor:
        return payload
    location = admin_db.session.get(DoctorLiveLocation, doctor.id)
    on_duty, _reason = _doctor_is_on_emergency_duty(doctor)
    if not on_duty:
        return payload

    payload["doctor"] = _emergency_doctor_public_details(doctor, None)
    if _doctor_location_is_fresh(location):
        payload["doctor_location"] = {
            "latitude": float(location.latitude),
            "longitude": float(location.longitude),
            "accuracy_meters": (
                float(location.accuracy_meters)
                if location.accuracy_meters is not None else None
            ),
            "updated_at": local_datetime(location.updated_at),
        }
        payload["location_stale"] = False
    return payload


def _emergency_status_message(status, emergency=None):
    if status == "notified":
        return (
            "A verified doctor has been assigned and notified. This does not mean they have "
            "acknowledged the request or are travelling."
        )
    if status == "responded":
        return "The doctor acknowledged the request. This does not confirm travel or arrival."
    if status == "en_route":
        return "The doctor reported that they are en route. Medicare cannot verify physical travel."
    if status == "arrived":
        return "The doctor reported arrival. Medicare cannot independently verify physical attendance."
    if status == "escalated":
        if emergency and emergency.patient_data_redacted_at:
            return (
                "Patient contact details and coordinates were redacted after 30 days. "
                "The request remains in the de-identified audit trail. For a life-threatening "
                "emergency in India, call 112."
            )
        return (
            "This request was handed to emergency coordination because the assigned doctor "
            "is no longer on duty. For a life-threatening emergency in India, call 112."
        )
    if status == "no_doctor_available":
        if emergency and emergency.patient_data_redacted_at:
            return (
                "No doctor is assigned. Patient coordinates were redacted after 30 days, "
                "so this request cannot be reassigned using location. For a life-threatening "
                "emergency in India, call 112."
            )
        return (
            "No verified, opted-in doctor with a recent on-duty location was found within "
            f"{EMERGENCY_SEARCH_MAX_RADIUS_KM:g} km. For a life-threatening emergency in India, call 112."
        )
    if status == "closed":
        return "This request is closed. For a life-threatening emergency in India, call 112."
    if status == "cancelled":
        return "This emergency request was cancelled. For a life-threatening emergency in India, call 112."
    return "Searching for verified, opted-in doctors currently on duty with recent locations."


def _doctor_is_on_emergency_duty(doctor, now=None):
    """Check explicit consent, credential verification, weekday and saved work hours."""
    if not doctor or not doctor.emergency_duty_opt_in:
        return False, "Emergency duty is not enabled."
    if doctor.status != "approved" or doctor.regulatory_verification_status != "Verified":
        return False, "Doctor verification is not complete."

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local_now = now.astimezone(APP_TIMEZONE)
    days = {
        _normalize_day(day.strip()).casefold()
        for day in (doctor.available_days or "").split(",")
        if day.strip()
    }
    if local_now.strftime("%A").casefold() not in days:
        return False, "Outside the saved working days."

    time_range = re.split(r"\s*-\s*", (doctor.available_time or "").strip(), maxsplit=1)
    if len(time_range) != 2:
        return False, "Working hours are not configured."
    start_time, end_time = _parse_hhmm(time_range[0]), _parse_hhmm(time_range[1])
    if not start_time or not end_time or start_time >= end_time:
        return False, "Saved working hours are invalid."
    if not (start_time <= local_now.time().replace(tzinfo=None) < end_time):
        return False, "Outside the saved working hours."
    return True, "On duty"


def _doctor_schedule_is_configured(doctor):
    days = {
        _normalize_day(day.strip()).casefold()
        for day in (doctor.available_days or "").split(",")
        if day.strip()
    }
    time_range = re.split(r"\s*-\s*", (doctor.available_time or "").strip(), maxsplit=1)
    if not days or len(time_range) != 2:
        return False
    start_time, end_time = _parse_hhmm(time_range[0]), _parse_hhmm(time_range[1])
    return bool(start_time and end_time and start_time < end_time)


def _doctor_location_is_fresh(location, now=None):
    if not location or not location.updated_at:
        return False
    try:
        latitude = float(location.latitude)
        longitude = float(location.longitude)
        accuracy = float(location.accuracy_meters)
    except (TypeError, ValueError):
        return False
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not (-90 <= latitude <= 90 and -180 <= longitude <= 180)
        or not math.isfinite(accuracy)
        or accuracy <= 0
        or accuracy > EMERGENCY_MAX_LOCATION_ACCURACY_METERS
    ):
        return False
    now = now or datetime.now(timezone.utc)
    updated = location.updated_at
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    age_seconds = (now - updated).total_seconds()
    return 0 <= age_seconds <= EMERGENCY_LOCATION_STALE_SECONDS


@app.route("/emergency/request", methods=["POST"])
def create_emergency_request():
    if not request.is_json:
        abort(415)
    data = request.get_json(silent=True) or {}
    raw_token = data.get("token")
    if raw_token is None:
        raw_token = secrets.token_urlsafe(32)
    elif (
        not isinstance(raw_token, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{43}", raw_token)
    ):
        return jsonify(error="A secure emergency request key is required."), 400
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    existing = admin_db.session.query(EmergencyRequest).filter_by(
        public_token_hash=token_hash
    ).first()
    if existing:
        tracking = _emergency_patient_tracking(existing)
        return jsonify(
            token=raw_token,
            status=existing.status,
            message=_emergency_status_message(existing.status, existing),
            doctor=tracking["doctor"],
            doctor_location=tracking["doctor_location"],
            patient_location=tracking["patient_location"],
        patient_location_stale=tracking["patient_location_stale"],
        patient_data_redacted=tracking["patient_data_redacted"],
            location_stale=tracking["location_stale"],
            escalation_after_minutes=EMERGENCY_ESCALATION_MINUTES,
        ), 200

    name_value = data.get("name", "")
    mobile_value = data.get("mobile", "")
    name = re.sub(
        r"[\x00-\x1f\x7f]", "", name_value.strip()
    ) if isinstance(name_value, str) else ""
    raw_mobile = mobile_value.strip() if isinstance(mobile_value, str) else ""
    mobile_digits = re.sub(r"\D", "", raw_mobile)
    try:
        latitude = float(data.get("latitude"))
        longitude = float(data.get("longitude"))
    except (TypeError, ValueError):
        return jsonify(error="Share your current location to search for nearby verified doctors."), 400
    if (
        not name or len(name) > 120
        or not 10 <= len(mobile_digits) <= 15
        or not (-90 <= latitude <= 90 and -180 <= longitude <= 180)
    ):
        return jsonify(error="Enter a valid name and mobile number and share your location."), 400

    emergency = EmergencyRequest(
        patient_name=name,
        patient_mobile=raw_mobile[:20],
        patient_latitude=latitude,
        patient_longitude=longitude,
        patient_location_updated_at=utcnow_naive(),
        public_token_hash=token_hash,
        status="searching",
        created_at=utcnow_naive(),
        updated_at=utcnow_naive(),
    )
    admin_db.session.add(emergency)
    try:
        admin_db.session.flush()
    except IntegrityError:
        # The same client request key can arrive concurrently from a retry or
        # a second tab. The unique token hash keeps this to one emergency case.
        admin_db.session.rollback()
        existing = admin_db.session.query(EmergencyRequest).filter_by(
            public_token_hash=token_hash
        ).first()
        if not existing:
            raise
        tracking = _emergency_patient_tracking(existing)
        return jsonify(
            token=raw_token,
            status=existing.status,
            message=_emergency_status_message(existing.status, existing),
            doctor=tracking["doctor"],
            doctor_location=tracking["doctor_location"],
            patient_location=tracking["patient_location"],
            patient_location_stale=tracking["patient_location_stale"],
            patient_data_redacted=tracking["patient_data_redacted"],
            location_stale=tracking["location_stale"],
            escalation_after_minutes=EMERGENCY_ESCALATION_MINUTES,
        ), 200
    _record_emergency_event(emergency, "searching", "Request created.")
    nearby_doctors, search_radius_km = _find_nearby_doctors(latitude, longitude)
    _dispatch_emergency_request(emergency, candidates=nearby_doctors)
    admin_db.session.commit()
    assigned_doctor = next(
        (
            (doctor, distance_km)
            for doctor, distance_km in nearby_doctors
            if doctor.id == emergency.current_doctor_id
        ),
        (None, None),
    )
    tracking = _emergency_patient_tracking(emergency)
    return jsonify(
        token=raw_token,
        status=emergency.status,
        message=_emergency_status_message(emergency.status, emergency),
        search_radius_km=search_radius_km,
        doctor=(
            _emergency_doctor_public_details(*assigned_doctor)
            if assigned_doctor[0] else None
        ),
        doctor_location=tracking["doctor_location"],
        patient_location=tracking["patient_location"],
        patient_location_stale=tracking["patient_location_stale"],
        patient_data_redacted=tracking["patient_data_redacted"],
        location_stale=tracking["location_stale"],
        escalation_after_minutes=EMERGENCY_ESCALATION_MINUTES,
    ), 201


@app.route("/emergency/status", methods=["POST"])
def emergency_request_status():
    emergency = _emergency_public_request()
    if not emergency:
        return jsonify(error="Emergency request not found."), 404
    tracking = _emergency_patient_tracking(emergency)
    return jsonify(
        status=emergency.status,
        message=_emergency_status_message(emergency.status, emergency),
        updated_at=local_datetime(emergency.updated_at),
        doctor=tracking["doctor"],
        doctor_location=tracking["doctor_location"],
        patient_location=tracking["patient_location"],
        patient_location_stale=tracking["patient_location_stale"],
        patient_data_redacted=tracking["patient_data_redacted"],
        location_stale=tracking["location_stale"],
    )


@app.route("/emergency/location", methods=["POST"])
def update_emergency_location():
    emergency = _emergency_public_request()
    if not emergency:
        return jsonify(error="Emergency request not found."), 404
    if emergency.status not in ACTIVE_EMERGENCY_STATUSES:
        return jsonify(error="This emergency request is no longer active."), 409
    if emergency.patient_data_redacted_at:
        return jsonify(error="Patient location sharing has ended under the 30-day retention policy."), 410
    data = request.get_json(silent=True) or {}
    try:
        latitude = float(data.get("latitude"))
        longitude = float(data.get("longitude"))
    except (TypeError, ValueError):
        return jsonify(error="Valid coordinates are required."), 400
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return jsonify(error="Coordinates are out of range."), 400
    emergency.patient_latitude = latitude
    emergency.patient_longitude = longitude
    emergency.patient_location_updated_at = utcnow_naive()
    emergency.updated_at = utcnow_naive()
    admin_db.session.commit()
    return jsonify(ok=True)


@app.route("/emergency/cancel", methods=["POST"])
def cancel_emergency_request():
    emergency = _emergency_public_request()
    if not emergency:
        return jsonify(error="Emergency request not found."), 404
    emergency = admin_db.session.query(EmergencyRequest).filter_by(
        id=emergency.id
    ).with_for_update().first()
    if not emergency:
        return jsonify(error="Emergency request not found."), 404
    if emergency.status == "cancelled":
        return jsonify(
            status="cancelled",
            message=_emergency_status_message("cancelled", emergency),
        )
    if emergency.status == "closed":
        return jsonify(error="This emergency request is already closed."), 409
    if emergency.status not in (
        "searching", "notified", "responded", "en_route", "arrived",
        "escalated", "no_doctor_available",
    ):
        return jsonify(error="This emergency request can no longer be cancelled."), 409

    now = utcnow_naive()
    assigned_doctor_id = emergency.current_doctor_id
    if assigned_doctor_id:
        attempt = admin_db.session.query(EmergencyNotificationAttempt).filter_by(
            emergency_request_id=emergency.id,
            doctor_id=assigned_doctor_id,
        ).order_by(EmergencyNotificationAttempt.attempt_number.desc()).first()
        if attempt and attempt.status in (
            "notified", "responded", "en_route", "arrived",
        ):
            attempt.status = "cancelled"
        add_notification(
            "doctor",
            assigned_doctor_id,
            f"The patient cancelled emergency case #{emergency.id}.",
            notif_type="emergency_cancelled",
        )

    emergency.current_doctor_id = None
    emergency.status = "cancelled"
    emergency.closed_at = now
    emergency.updated_at = now
    _record_emergency_event(
        emergency,
        "cancelled",
        "Patient cancelled the emergency request.",
        actor_type="patient",
    )
    admin_db.session.commit()
    return jsonify(
        status=emergency.status,
        message=_emergency_status_message(emergency.status, emergency),
        updated_at=local_datetime(emergency.updated_at),
    )


@app.route("/favicon.ico")
def favicon():
    return send_file(
        os.path.join(app.static_folder, "images", "logo2.jpg"),
        mimetype="image/jpeg",
    )


def _is_profile_complete(user_row):
    """Return True if all mandatory profile fields are filled."""
    if not user_row:
        return False
    required = ["dob", "gender", "mobile", "blood_group", "state", "city",
                "emergency_contact_name", "emergency_contact_number"]
    return all(user_row.get(f) for f in required)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        # ── Personal ────────────────────────────────────────────────────────
        full_name = request.form.get("full_name", "").strip()
        username  = request.form.get("username", "").strip()
        email     = request.form.get("email", "").strip()
        dob_str   = request.form.get("dob", "").strip()
        gender    = request.form.get("gender", "").strip()
        mobile    = request.form.get("mobile", "").strip()

        # ── Address ─────────────────────────────────────────────────────────
        address   = request.form.get("address", "").strip()
        state     = request.form.get("state", "").strip()
        district  = request.form.get("district", "").strip()
        city      = request.form.get("city", "").strip()
        pincode   = request.form.get("pincode", "").strip()

        # ── Medical ─────────────────────────────────────────────────────────
        blood_group = request.form.get("blood_group", "").strip()

        # ── Emergency Contact ────────────────────────────────────────────────
        ec_name         = request.form.get("emergency_contact_name", "").strip()
        ec_relationship = request.form.get("emergency_contact_relationship", "").strip()
        ec_number       = request.form.get("emergency_contact_number", "").strip()

        # ── Auth ─────────────────────────────────────────────────────────────
        password        = request.form.get("password", "")
        confirm         = request.form.get("confirm_password", "")
        captcha_answer  = request.form.get("captcha_answer", "").strip()
        captcha_expected= session.get("captcha_answer")

        # ── Server-side validation ───────────────────────────────────────────
        errors = []
        if not username:
            errors.append("Full name is required.")
        if not email or not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
            errors.append("A valid email address is required.")
        if not dob_str:
            errors.append("Date of birth is required.")
        else:
            try:
                from datetime import date as _date
                dob_parsed = datetime.strptime(dob_str, "%Y-%m-%d").date()
                if dob_parsed >= _date.today():
                    errors.append("Date of birth must be in the past.")
            except ValueError:
                errors.append("Invalid date of birth format.")
        if not gender:
            errors.append("Gender is required.")
        if not mobile or not re.match(r'^\+?[0-9]{10,15}$', mobile):
            errors.append("A valid mobile number (10–15 digits) is required.")
        if not address:
            errors.append("Residential address is required.")
        if not state:
            errors.append("State is required.")
        if not district:
            errors.append("District is required.")
        if not city:
            errors.append("City is required.")
        if not pincode or not re.match(r'^[0-9]{6}$', pincode):
            errors.append("PIN Code must be exactly 6 digits.")
        if not blood_group:
            errors.append("Blood group is required.")
        if not ec_name:
            errors.append("Emergency contact name is required.")
        if not ec_relationship:
            errors.append("Emergency contact relationship is required.")
        if not ec_number or not re.match(r'^\+?[0-9]{10,15}$', ec_number):
            errors.append("A valid emergency contact number (10–15 digits) is required.")
        if not password:
            errors.append("Password is required.")
        elif len(password) < 8:
            errors.append("Password must be at least 8 characters.")
        elif not re.search(r'[A-Z]', password):
            errors.append("Password must contain at least one uppercase letter.")
        elif not re.search(r'[0-9]', password):
            errors.append("Password must contain at least one number.")
        if password != confirm:
            errors.append("Passwords do not match.")
        if not captcha_expected or captcha_answer != str(captcha_expected):
            errors.append("Incorrect CAPTCHA answer. Please try again.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return redirect(url_for("signup"))

        if _username_exists_globally(username):
            flash("Username is already taken. Please choose another username.", "danger")
            return redirect(url_for("signup"))

        # ── Hash password ────────────────────────────────────────────────────
        password_hash = generate_password_hash(password)

        # ── Database insert ──────────────────────────────────────────────────
        conn = get_db()
        cur  = conn.cursor()
        try:
            cur.execute(
                """INSERT INTO users (
                       username, full_name, email, password_hash,
                       dob, gender, mobile, address, state, district, city, pincode,
                       blood_group,
                       emergency_contact_name, emergency_contact_relationship, emergency_contact_number
                   ) VALUES (%s,%s,%s,%s, %s,%s,%s,%s,%s,%s,%s,%s, %s, %s,%s,%s)
                   RETURNING id""",
                (username, full_name, email, password_hash,
                 dob_str, gender, mobile, address, state, district, city, pincode,
                 blood_group,
                 ec_name, ec_relationship, ec_number)
            )
            new_id = cur.fetchone()[0]
            cur.execute(
                "UPDATE users SET reg_number = %s WHERE id = %s",
                (f"MED{new_id:06d}", new_id)
            )
            conn.commit()
            flash("Account created successfully. You can now sign in.", "success")
            return redirect(url_for("signin"))

        except Exception as e:
            conn.rollback()
            app.logger.error("SIGNUP ERROR: %s", repr(e))
            flash("Username or email already exists. Please try again.", "danger")
            return redirect(url_for("signup"))

        finally:
            cur.close()
            conn.close()

    # ── GET — generate captcha ────────────────────────────────────────────────
    a, b = random.randint(1, 9), random.randint(1, 9)
    session["captcha_answer"]  = a + b
    session["captcha_question"] = f"{a} + {b}"
    from datetime import date as _date
    return render_template("signup.html",
                           captcha=session["captcha_question"],
                           now_date=_date.today().isoformat())

@app.route("/signin", methods=["GET", "POST"])
def signin():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        captcha_answer = request.form.get("captcha_answer", "").strip()
        captcha_expected = session.get("captcha_answer")

        if not username or not password:
            flash("Username and password are required.", "danger")
            return redirect(url_for("signin"))
        if captcha_answer != str(captcha_expected):
            flash("Incorrect CAPTCHA answer.", "danger")
            return redirect(url_for("signin"))

        # ── Check if admin username exists → redirect to admin login page ────
        admin_check = admin_db.session.query(AdminAccount).filter_by(username=username).first()
        if admin_check:
            session["admin_prefill"] = username
            return redirect(url_for("admin_login"))
        # ───────────────────────────────────────────────────────────────────

        try:
            conn = get_db()
            cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
            cur.execute("SELECT * FROM users WHERE username = %s", (username,))
            user = cur.fetchone()
            cur.close()
            conn.close()
        except Exception:
            flash("Database error. Please try again.", "danger")
            return redirect(url_for("signin"))

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["email"] = user["email"]
            session["is_admin"] = False
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("dashboard"))
        else:
            flash("Invalid username or password.", "danger")
            return redirect(url_for("signin"))

    a, b = random.randint(1, 9), random.randint(1, 9)
    session["captcha_answer"] = a + b
    session["captcha_question"] = f"{a} + {b}"
    return render_template("signin.html", captcha=session["captcha_question"])


def _change_email_for_session(owner_type, owner_id, new_email):
    new_email = new_email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", new_email):
        return "Enter a valid email address."
    account = _account_for_type(owner_type, owner_id)
    if not account:
        return "Account not found."
    if owner_type == "user":
        conn = get_db()
        cur = conn.cursor()
        cur.execute("UPDATE users SET email=%s WHERE id=%s", (new_email, owner_id))
        conn.commit()
        cur.close()
        conn.close()
    else:
        account.email = new_email
    return None


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        username = request.form.get("username", "").strip()
        account_type = request.form.get("account_type", "").strip() or None
        owner_type, account = (
            _find_account_by_username_and_email(username, email, account_type)
            if email and username else (None, None)
        )
        if account:
            owner_id = account["id"] if owner_type == "user" else account.id
            raw = _issue_account_token(owner_type, owner_id, email, "password_reset", minutes=30)
            link = url_for("reset_password", token=raw, _external=True)
            _send_account_email(
                email, "Reset your Medicare password", "password_reset",
                f'<p>Use the secure button below to choose a new password.</p><p><a href="{link}">Reset Password</a></p><p>This link expires in 30 minutes and can only be used once.</p>',
                f"Reset Password: {link}",
            )
            admin_db.session.commit()
        flash("If an account exists for this email, a password reset link has been sent.", "success")
        return redirect(url_for("forgot_password"))
    return render_template("forgot_password.html")


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    record = admin_db.session.query(AccountToken).filter_by(
        token_hash=_token_digest(token), purpose="password_reset", used_at=None
    ).first()
    if not record or record.expires_at < datetime.utcnow():
        flash("This password reset link is invalid or has expired.", "danger")
        return redirect(url_for("forgot_password"))
    if request.method == "POST":
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if len(password) < 8 or password != confirm:
            flash("Passwords must match and be at least 8 characters.", "danger")
            return render_template("reset_password.html", token=token)
        account = _account_for_type(record.owner_type, record.owner_id)
        if not account:
            flash("This password reset link is no longer valid.", "danger")
            return redirect(url_for("forgot_password"))
        hashed = generate_password_hash(password) if record.owner_type == "user" else _bcrypt.hashpw(password.encode(), _bcrypt.gensalt()).decode()
        if record.owner_type == "user":
            conn = get_db(); cur = conn.cursor()
            cur.execute("UPDATE users SET password_hash=%s WHERE id=%s", (hashed, record.owner_id))
            conn.commit(); cur.close(); conn.close()
        else:
            account.password_hash = hashed
        record.used_at = datetime.utcnow()
        admin_db.session.commit()
        flash("Password changed successfully. Please sign in.", "success")
        return redirect({"doctor": "doctor_login", "seller": "seller_login", "admin": "admin_login"}.get(record.owner_type, "signin"))
    return render_template("reset_password.html", token=token)


@app.route("/profile/change-email", methods=["GET", "POST"])
@login_required
def user_change_email():
    if request.method == "POST":
        error = _change_email_for_session("user", session["user_id"], request.form.get("new_email", ""))
        if error:
            flash(error, "danger")
        else:
            admin_db.session.commit()
            flash("Email updated successfully.", "success")
            return redirect(url_for("patient_profile"))
    return render_template("change_email.html", account_type="user")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


# ─── User Routes ───────────────────────────────────────────────────────────────

@app.route("/dashboard")
@login_required
def dashboard():
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)

        # COUNT SEARCHES
        cur.execute("""
            SELECT COUNT(*) 
            FROM history 
            WHERE username = %s
        """, (session["username"],))

        history_count = cur.fetchone()[0]

        # RECENT SEARCHES
        cur.execute("""
            SELECT * 
            FROM history 
            WHERE username = %s 
            ORDER BY searched_at DESC 
            LIMIT 3
        """, (session["username"],))

        recent = cur.fetchall()

        cur.close()
        conn.close()

    except Exception as e:
        print("DASHBOARD ERROR:", e)
        history_count = 0
        recent = []

    # Count appointments for this patient
    try:
        appointment_count = admin_db.session.query(Appointment).filter_by(
            patient_id=session["user_id"]
        ).count()
    except Exception:
        appointment_count = 0

    # Check if profile is complete (show banner if not)
    profile_complete = True
    try:
        pu_conn = get_db()
        pu_cur  = pu_conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        pu_cur.execute("SELECT * FROM users WHERE id = %s", (session["user_id"],))
        pu_row = pu_cur.fetchone()
        pu_cur.close()
        pu_conn.close()
        profile_complete = _is_profile_complete(pu_row)
    except Exception:
        pass

    # ✅ IMPORTANT: THIS MUST ALWAYS RUN
    return render_template(
        "dashboard.html",
        username=session["username"],
        history_count=history_count,
        recent=recent,
        tips_count=len(HEALTH_TIPS),
        yoga_count=len(YOGA_POSES),
        appointment_count=appointment_count,
        profile_complete=profile_complete,
    )

@app.route("/health-tips")
@login_required
def health_tips():
    return render_template("health_tips.html", tips=HEALTH_TIPS, total=len(HEALTH_TIPS))


@app.route("/yoga")
@login_required
def yoga():
    return render_template("yoga.html", poses=YOGA_POSES)


@app.route("/medicine", methods=["GET", "POST"])
@login_required
def medicine():
    medicines = [
    {
        "problem": "Stress / Anxiety",
        "symptoms": ["Restlessness", "Fast heartbeat", "Poor sleep"],
        "suggestions": ["Breathing exercises", "Meditation", "Talk to someone"]
    },
        {"problem": "Cold / Flu",
         "symptoms": ["Runny nose", "Cough", "Fever"],
         "suggestions": ["Rest", "Warm fluids", "Steam inhalation"]
         },
        {
            "problem": "Headache",
            "symptoms": ["Head pain", "Sensitivity to light", "Tiredness"],
            "suggestions": ["Rest in dark room", "Hydration", "Pain relief medicine"]
        },
        {
            "problem": "Stomach Issues",
            "symptoms": ["Stomach pain", "Bloating", "Nausea"],
            "suggestions": ["Light diet", "ORS", "Avoid spicy food"]
        },
        {
            "problem": "Fatigue",
            "symptoms": ["Tiredness", "Low energy", "Sleepiness"],
            "suggestions": ["Proper sleep", "Balanced diet", "Hydration"]
        },
        {
            "problem": "Allergy",
            "symptoms": ["Sneezing", "Itchy eyes", "Skin rash"],
            "suggestions": ["Avoid allergens", "Antihistamines", "Clean environment"]
        },
        {
            "problem": "Diabetes Symptoms",
            "symptoms": ["Frequent urination", "Thirst", "Fatigue"],
            "suggestions": ["Healthy diet", "Exercise", "Sugar control"]
        },
        {
            "problem": "Blood Pressure",
            "symptoms": ["Dizziness", "Headache", "Chest discomfort"],
            "suggestions": ["Reduce salt", "Exercise", "Medication"]
        },
        {
            "problem": "Migraine",
            "symptoms": ["Severe headache", "Nausea", "Light sensitivity"],
            "suggestions": ["Rest", "Cold compress", "Medication"]
        },
        {
            "problem": "Skin Infection",
            "symptoms": ["Redness", "Itching", "Swelling"],
            "suggestions": ["Clean area", "Antiseptic cream", "Doctor consultation"]
        },
        {
            "problem": "gout",
            "symptoms": ["Intense joint pain (often big toe)", "Lingering discomfort", "Inflammation and redness",
                         "Limited range of motion"],
            "suggestions": ["Colchicine (0.6mg)", "Allopurinol (100mg)", "Indomethacin (50mg)", "Naproxen (500mg)"]
        },
        {
            "problem": "vertigo",
            "symptoms": ["Spinning sensation", "Dizziness", "Balance problems", "Nausea", "Vomiting",
                         "Lightheadedness"],
            "suggestions": ["Meclizine (25mg)", "Betahistine (8-16mg)", "Dimenhydrinate (50mg)"]
        },
        {
            "problem": "hemorrhoids",
            "symptoms": ["Rectal bleeding", "Itching or irritation", "Pain or discomfort", "Swelling around the anus"],
            "suggestions": ["Hydrocortisone suppository", "Witch hazel pads", "Lidocaine cream",
                            "Stool softeners (Docusate sodium)"]
        },
        {
            "problem": "sinusitis",
            "symptoms": ["Facial pressure and pain", "Congestion", "Thick nasal discharge", "Reduced sense of smell",
                         "Ear pressure"],
            "suggestions": ["Fluticasone nasal spray", "Pseudoephedrine (60mg)", "Saline nasal irrigation",
                            "Guaifenesin"]
        },
        {
            "problem": "anemia",
            "symptoms": ["Fatigue", "Weakness", "Pale skin", "Chest pain", "Cold hands and feet",
                         "Shortness of breath"],
            "suggestions": ["Ferrous Sulfate (325mg)", "Ferrous Gluconate", "Vitamin B12 supplements", "Folic Acid"]
        },
        {
            "problem": "tinnitus",
            "symptoms": ["Ringing in ears", "Buzzing, hissing, or roaring sound", "Hearing loss (sometimes)"],
            "suggestions": ["Ginkgo Biloba (natural)", "Magnesium supplements", "Zinc supplements"]
        },
        {
            "problem": "sciatica",
            "symptoms": ["Pain radiating from lower back to leg", "Numbness or tingling in foot", "Muscle weakness"],
            "suggestions": ["Ibuprofen (400mg)", "Gabapentin (300mg - prescription)", "Diclofenac topical"]
        },
        {
            "problem": "heartburn",
            "symptoms": ["Burning chest pain", "Sour taste in mouth", "Difficulty swallowing", "Regurgitation"],
            "suggestions": ["Famotidine (20mg)", "Magnesium Hydroxide", "Calcium Carbonate", "Esomeprazole"]
        },
        {
            "problem": "conjunctivitis",
            "symptoms": ["Redness in white of eye", "Increased tears", "Thick yellow discharge",
                         "Gritty feeling in eyes"],
            "suggestions": ["Antibiotic eye drops (as prescribed)", "Lubricating eye drops", "Antihistamine drops"]
        },
        {
            "problem": "canker sores",
            "symptoms": ["Small painful ulcers inside mouth", "Red border around white/yellow center",
                         "Tingling sensation before sore appears"],
            "suggestions": ["Benzocaine oral gel", "Hydrogen peroxide rinse", "Saltwater gargle",
                            "Triamcinolone dental paste"]
        },
        {
            "problem": "heat exhaustion",
            "symptoms": ["Heavy sweating", "Rapid pulse", "Muscle cramps", "Headache", "Nausea", "Dizziness"],
            "suggestions": ["Electrolyte replenishment fluids", "Cool water"]
        },
        {
            "problem": "ingrown toenail",
            "symptoms": ["Pain and tenderness at nail edge", "Swelling", "Redness", "Possible infection/pus"],
            "suggestions": ["Topical antibiotic ointment", "Pain relief (Ibuprofen)"]
        },
        {
            "problem": "tinea pedis (athlete's foot)",
            "symptoms": ["Itchy, scaly rash between toes", "Cracked skin", "Blisters", "Burning sensation"],
            "suggestions": ["Terbinafine cream", "Clotrimazole cream", "Miconazole powder"]
        },
        {
            "problem": "dysmenorrhea (menstrual cramps)",
            "symptoms": ["Throbbing/cramping pain in lower abdomen", "Lower back pain", "Radiating pain to thighs",
                         "Nausea"],
            "suggestions": ["Ibuprofen (400mg)", "Naproxen (250mg)", "Heat patch"]
        },
        {
            "problem": "frostbite",
            "symptoms": ["Cold, prickling feeling", "Numbness", "Red, white, or gray skin", "Hard or waxy skin"],
            "suggestions": ["Pain relief (Ibuprofen)"]
        },
        {
            "problem": "laryngitis",
            "symptoms": ["Hoarseness", "Weak voice", "Tickling throat", "Dry throat", "Sore throat"],
            "suggestions": ["Throat lozenges", "Acetaminophen"]
        },
        {
            "problem": "scabies",
            "symptoms": ["Intense itching (worse at night)", "Thin burrow tracks on skin", "Small blisters or bumps",
                         "Rash"],
            "suggestions": ["Permethrin cream (5%)", "Crotamiton cream", "Antihistamines (for itching)"]
        },
        {
            "problem": "otitis media (ear infection)",
            "symptoms": ["Ear pain", "Difficulty hearing", "Fluid drainage from ear", "Fever",
                         "Irritability in children"],
            "suggestions": ["Amoxicillin (if bacterial)", "Acetaminophen (for pain)", "Decongestants"]
        },
        {
            "problem": "hemiplegia",
            "symptoms": ["Paralysis on one side of the body", "Muscle stiffness", "Difficulty walking",
                         "Loss of fine motor skills"],
            "suggestions": ["Physical therapy", "Occupational therapy", "Muscle relaxants (Baclofen)"]
        },
        {
            "problem": "epistaxis (nosebleed)",
            "symptoms": ["Bleeding from one or both nostrils", "Blood in the back of the throat"],
            "suggestions": ["Topical decongestant spray (short term)", "Saline nasal spray"]
        },
        {
            "problem": "celiac disease",
            "symptoms": ["Chronic diarrhea", "Abdominal pain", "Bloating", "Fatigue", "Weight loss", "Anemia"],
            "suggestions": ["Strict gluten-free diet", "Vitamin/Mineral supplements"]
        },
        {
            "problem": "plantar fasciitis",
            "symptoms": ["Stabbing heel pain (usually first steps in morning)", "Stiffness in the arch of the foot"],
            "suggestions": ["Ibuprofen", "Orthotic shoe inserts", "Night splints"]
        },
        {
            "problem": "hypoglycemia",
            "symptoms": ["Shakiness", "Sweating", "Hunger", "Confusion", "Fast heartbeat", "Dizziness"],
            "suggestions": ["Glucose tablets", "Fruit juice or regular soda (fast-acting sugar)"]
        },
        {
            "problem": "tendonitis",
            "symptoms": ["Dull ache in the area of a tendon", "Mild swelling", "Tenderness", "Pain with movement"],
            "suggestions": ["Naproxen", "Diclofenac topical gel"]
        },
        {
            "problem": "bronchitis",
            "symptoms": ["Persistent cough (mucus-producing)", "Shortness of breath", "Chest soreness",
                         "Low-grade fever", "Chills"],
            "suggestions": ["Guaifenesin (expectorant)", "Dextromethorphan (cough suppressant)", "Hydration"]
        },
        {
            "problem": "osteoporosis",
            "symptoms": ["Back pain", "Loss of height over time", "Stooped posture",
                         "Bone fractures occurring more easily than expected"],
            "suggestions": ["Calcium supplements", "Vitamin D3", "Bisphosphonates (e.g., Alendronate)"]
        },
        {
            "problem": "urinary incontinence",
            "symptoms": ["Leaking urine during physical activity (stress)", "Sudden, strong urge to urinate",
                         "Frequent nocturnal urination"],
            "suggestions": ["Oxybutynin (anticholinergic)", "Mirabegron"]
        },
        {
            "problem": "gastritis",
            "symptoms": ["Gnawing or burning ache in upper abdomen", "Nausea", "Vomiting", "Feeling of fullness"],
            "suggestions": ["Antacids", "H2 blockers (Famotidine)", "Proton pump inhibitors (Omeprazole)"]
        },
        {
            "problem": "shingles",
            "symptoms": ["Painful burning or tingling skin", "Red rash appearing a few days later",
                         "Fluid-filled blisters", "Fever", "Headache"],
            "suggestions": ["Acyclovir (antiviral)", "Valacyclovir", "Calamine lotion", "Lidocaine patches"]
        },
        {
            "problem": "hypothyroidism",
            "symptoms": ["Fatigue", "Increased sensitivity to cold", "Weight gain", "Dry skin", "Thinning hair",
                         "Muscle weakness"],
            "suggestions": ["Levothyroxine (synthetic hormone)"]
        },
        {
            "problem": "angina",
            "symptoms": ["Chest pain/pressure", "Discomfort spreading to arms, neck, or jaw", "Shortness of breath",
                         "Sweating"],
            "suggestions": ["Nitroglycerin (sublingual tablets or spray)", "Aspirin"]
        },
        {
            "problem": "psoriasis",
            "symptoms": ["Red patches of skin covered with thick, silvery scales", "Small scaling spots",
                         "Dry, cracked skin that may bleed", "Itching or burning"],
            "suggestions": ["Topical corticosteroids", "Salicylic acid", "Vitamin D analogues", "Phototherapy"]
        },
        {
            "problem": "adenitis",
            "symptoms": ["Swollen lymph nodes", "Tenderness in the neck or armpit", "Fever", "Redness"],
            "suggestions": ["Warm compress", "Ibuprofen", "Antibiotics (if bacterial)"]
        },
        {
            "problem": "appendicitis",
            "symptoms": ["Sudden pain in lower right abdomen", "Nausea", "Vomiting", "Loss of appetite", "Low fever"],
            "suggestions": ["Surgery (Appendectomy)"]
        },
        {
            "problem": "bursitis",
            "symptoms": ["Joint pain and stiffness", "Swelling", "Redness", "Warmth"],
            "suggestions": ["Rest", "Ice", "Ibuprofen", "Naproxen"]
        },
        {
            "problem": "cataracts",
            "symptoms": ["Cloudy or blurry vision", "Difficulty seeing at night", "Sensitivity to light/glare",
                         "Halos around lights"],
            "suggestions": ["Prescription glasses (early)", "Surgery (later stage)"]
        },
        {
            "problem": "dementia",
            "symptoms": ["Memory loss", "Difficulty communicating", "Disorientation", "Changes in personality"],
            "suggestions": ["Donepezil", "Memantine", "Cognitive therapy"]
        },
        {
            "problem": "eczema",
            "symptoms": ["Itchy skin", "Dry, cracked patches", "Small, raised bumps", "Skin thickening"],
            "suggestions": ["Topical corticosteroids", "Moisturizers", "Antihistamines"]
        },
        {
            "problem": "fibromyalgia",
            "symptoms": ["Widespread musculoskeletal pain", "Fatigue", "Sleep disturbances",
                         "Cognitive difficulties (fibro fog)"],
            "suggestions": ["Duloxetine", "Pregabalin", "Low-impact exercise"]
        },
        {
            "problem": "glaucoma",
            "symptoms": ["Gradual loss of peripheral vision", "Tunnel vision", "Severe eye pain (acute)",
                         "Blurred vision"],
            "suggestions": ["Prostaglandin analogs (eye drops)", "Beta-blocker eye drops"]
        },
        {
            "problem": "hernia",
            "symptoms": ["Bulge in abdominal wall or groin", "Pain when lifting", "Dull ache", "Feeling of fullness"],
            "suggestions": ["Support garments", "Surgery (for repair)"]
        },
        {
            "problem": "influenza",
            "symptoms": ["High fever", "Body aches", "Exhaustion", "Dry cough", "Sore throat", "Runny nose"],
            "suggestions": ["Oseltamivir (if early)", "Paracetamol", "Fluids"]
        },
        {
            "problem": "jaundice",
            "symptoms": ["Yellowing of skin and eyes", "Dark urine", "Pale stools", "Fatigue"],
            "suggestions": ["Treat the underlying liver condition"]
        },
        {
            "problem": "kidney stones",
            "symptoms": ["Severe pain in back/side", "Pain during urination", "Blood in urine", "Nausea"],
            "suggestions": ["Tamsulosin", "Painkillers (NSAIDs)", "Increased fluid intake"]
        },
        {
            "problem": "lupus",
            "symptoms": ["Butterfly-shaped rash on face", "Joint pain", "Fatigue", "Fever", "Sensitivity to sun"],
            "suggestions": ["Hydroxychloroquine", "Corticosteroids", "Immunosuppressants"]
        },
        {
            "problem": "meningitis",
            "symptoms": ["Sudden high fever", "Stiff neck", "Severe headache", "Sensitivity to light", "Confusion"],
            "suggestions": ["Antibiotics (urgent)", "IV fluids"]
        },
        {
            "problem": "narcolepsy",
            "symptoms": ["Excessive daytime sleepiness", "Sudden muscle weakness (cataplexy)", "Sleep paralysis"],
            "suggestions": ["Modafinil", "Stimulants", "Antidepressants"]
        },
        {
            "problem": "obesity",
            "symptoms": ["Excessive body fat", "Difficulty breathing", "Joint pain", "Sleep apnea"],
            "suggestions": ["Orlistat", "Liraglutide", "Lifestyle counseling"]
        },
        {
            "problem": "pharyngitis",
            "symptoms": ["Sore throat", "Difficulty swallowing", "Swollen glands", "Red tonsils"],
            "suggestions": ["Salt water gargle", "Lozenges", "Antibiotics (only if bacterial)"]
        },
        {
            "problem": "quinsy",
            "symptoms": ["Severe throat pain (one-sided)", "Muffled voice", "Swelling", "Difficulty opening mouth"],
            "suggestions": ["Surgical drainage", "Antibiotics (IV)"]
        },
        {
            "problem": "rhinitis",
            "symptoms": ["Sneezing", "Runny nose", "Congestion", "Itchy throat/nose"],
            "suggestions": ["Intranasal corticosteroids", "Antihistamines"]
        },
        {
            "problem": "scoliosis",
            "symptoms": ["Uneven shoulders", "Prominent shoulder blade", "Uneven waist", "Leaning to one side"],
            "suggestions": ["Bracing", "Physical therapy", "Surgery (severe cases)"]
        },
        {
            "problem": "alopecia",
            "symptoms": ["Patchy hair loss", "Sudden thinning", "Smooth, coin-sized patches"],
            "suggestions": ["Minoxidil", "Corticosteroid injections", "Anthralin"]
        },
        {
            "problem": "blepharitis",
            "symptoms": ["Red, swollen eyelids", "Crusty debris at base of eyelashes", "Itchy eyes",
                         "Gritty sensation"],
            "suggestions": ["Warm compresses", "Eyelid scrubs", "Antibiotic ointment"]
        },
        {
            "problem": "carpal tunnel syndrome",
            "symptoms": ["Numbness in thumb and fingers", "Tingling", "Weakness in hand", "Shock-like sensations"],
            "suggestions": ["Wrist splinting", "NSAIDs", "Corticosteroid injections"]
        },
        {
            "problem": "diverticulitis",
            "symptoms": ["Severe abdominal pain (lower left)", "Fever", "Nausea", "Change in bowel habits"],
            "suggestions": ["Antibiotics (oral)", "Liquid diet (acute phase)", "Pain management"]
        },
        {
            "problem": "emphysema",
            "symptoms": ["Shortness of breath", "Chronic cough", "Wheezing", "Chest tightness"],
            "suggestions": ["Inhaled bronchodilators", "Inhaled steroids", "Supplemental oxygen"]
        },
        {
            "problem": "folliculitis",
            "symptoms": ["Small red bumps around hair follicles", "Pus-filled blisters", "Itching", "Tenderness"],
            "suggestions": ["Antibacterial soap", "Warm compresses", "Topical mupirocin"]
        },
        {
            "problem": "gingivitis",
            "symptoms": ["Swollen gums", "Gums that bleed easily", "Bad breath", "Receding gums"],
            "suggestions": ["Antiseptic mouthwash", "Professional dental cleaning"]
        },
        {
            "problem": "hyperthyroidism",
            "symptoms": ["Unexplained weight loss", "Rapid heartbeat (tachycardia)", "Anxiety",
                         "Increased sensitivity to heat"],
            "suggestions": ["Methimazole", "Propylthiouracil", "Beta-blockers"]
        },
        {
            "problem": "impetigo",
            "symptoms": ["Red sores that break open", "Yellow-brown crusts", "Itchy rash", "Fluid-filled blisters"],
            "suggestions": ["Topical antibiotic cream (e.g., Mupirocin)", "Oral antibiotics"]
        },
        {
            "problem": "keratosis pilaris",
            "symptoms": ["Small, rough bumps (chicken skin)", "Dry, sandpaper-like skin", "Minor redness"],
            "suggestions": ["Exfoliating creams (lactic acid)", "Urea-based lotions"]
        },
        {
            "problem": "lichen planus",
            "symptoms": ["Purple, itchy, flat-topped bumps", "Lacy white patches in mouth", "Ridged nails"],
            "suggestions": ["Topical steroids", "Oral antihistamines", "Light therapy"]
        },
        {
            "problem": "myasthenia gravis",
            "symptoms": ["Drooping eyelids", "Double vision", "Difficulty swallowing", "Fatigue in limb muscles"],
            "suggestions": ["Pyridostigmine", "Immunosuppressants"]
        },
        {
            "problem": "nephritis",
            "symptoms": ["Blood in urine", "Swelling (edema) in face/legs", "High blood pressure", "Foamy urine"],
            "suggestions": ["Blood pressure medication (ACE inhibitors)", "Diuretics"]
        },
        {
            "problem": "osteomyelitis",
            "symptoms": ["Bone pain", "Fever", "Swelling/redness over the bone", "Fatigue"],
            "suggestions": ["Long-term IV antibiotics", "Surgical debridement"]
        },
        {
            "problem": "polycystic ovary syndrome (PCOS)",
            "symptoms": ["Irregular periods", "Excess hair growth (hirsutism)", "Acne", "Weight gain"],
            "suggestions": ["Metformin", "Birth control pills", "Anti-androgens"]
        },
        {
            "problem": "raynaud's disease",
            "symptoms": ["Cold fingers/toes", "Color changes in response to cold/stress", "Numbness", "Throbbing pain"],
            "suggestions": ["Calcium channel blockers", "Vasodilator creams"]
        },
        {
            "problem": "sarcoidosis",
            "symptoms": ["Persistent dry cough", "Shortness of breath", "Swollen lymph nodes", "Fatigue",
                         "Skin lesions"],
            "suggestions": ["Corticosteroids", "Immunosuppressants"]
        },
        {
            "problem": "trigeminal neuralgia",
            "symptoms": ["Sudden, severe, electric-shock-like face pain", "Triggered by touch or chewing"],
            "suggestions": ["Carbamazepine", "Gabapentin", "Phenytoin"]
        },
        {
            "problem": "ulcerative colitis",
            "symptoms": ["Bloody diarrhea", "Abdominal pain", "Urgent bowel movements", "Weight loss"],
            "suggestions": ["Aminosalicylates", "Corticosteroids", "Immunomodulators"]
        },
        {
            "problem": "vitiligo",
            "symptoms": ["Loss of skin color in blotches", "Premature whitening of hair",
                         "Loss of color in mouth tissues"],
            "suggestions": ["Topical corticosteroids", "Light therapy (PUVA)", "Depigmentation"]
        },
        {
            "problem": "amyotrophic lateral sclerosis (ALS)",
            "symptoms": ["Muscle weakness", "Twitching (fasciculations)", "Difficulty speaking or swallowing",
                         "Progressive loss of motor control"],
            "suggestions": ["Riluzole", "Edaravone", "Physical therapy"]
        },
        {
            "problem": "babesiosis",
            "symptoms": ["Fever", "Fatigue", "Hemolytic anemia", "Muscle aches"],
            "suggestions": ["Atovaquone", "Azithromycin"]
        },
        {
            "problem": "colitis (microscopic)",
            "symptoms": ["Chronic watery diarrhea", "Abdominal pain", "Weight loss"],
            "suggestions": ["Budesonide", "Antidiarrheal medications"]
        },
        {
            "problem": "delirium",
            "symptoms": ["Sudden confusion", "Disorientation", "Inability to focus", "Altered sleep-wake cycle"],
            "suggestions": ["Treat underlying cause (e.g., infection/medication review)",
                            "Low-dose antipsychotics (if necessary)"]
        },
        {
            "problem": "epididymitis",
            "symptoms": ["Pain and swelling in the scrotum", "Fever", "Discharge from penis", "Painful urination"],
            "suggestions": ["Ceftriaxone", "Doxycycline", "Scrotal support"]
        },
        {
            "problem": "fracture (stress)",
            "symptoms": ["Localized bone pain", "Swelling", "Pain during activity that stops with rest"],
            "suggestions": ["Rest (no weight-bearing)", "Crutches", "Analgesics"]
        },
        {
            "problem": "moebius syndrome",
            "symptoms": ["Facial paralysis", "Inability to move eyes laterally"],
            "suggestions": ["Speech therapy", "Reconstructive surgery"]
        },
        {
            "problem": "noonan syndrome",
            "symptoms": ["Short stature", "Heart defects", "Distinctive facial features"],
            "suggestions": ["Growth hormone", "Cardiac monitoring"]
        },
        {
            "problem": "osmotic demyelination syndrome",
            "symptoms": ["Confusion", "Difficulty speaking", "Motor impairment"],
            "suggestions": ["Correction of electrolyte balance"]
        },
        {
            "problem": "paroxysmal nocturnal hemoglobinuria",
            "symptoms": ["Dark urine", "Anemia", "Thrombosis"],
            "suggestions": ["Eculizumab", "Blood transfusions"]
        },
        {
            "problem": "quer'vain disease (thyroid)",
            "symptoms": ["Painful, tender thyroid gland"],
            "suggestions": ["NSAIDs", "Beta-blockers"]
        },
        {
            "problem": "reye syndrome",
            "symptoms": ["Confusion", "Seizures", "Vomiting"],
            "suggestions": ["Intravenous fluids", "Glucose (Emergency)"]
        },
        {
            "problem": "stiff-man syndrome",
            "symptoms": ["Progressive muscle rigidity"],
            "suggestions": ["Diazepam", "Physical therapy"]
        },
        {
            "problem": "thalamic pain syndrome",
            "symptoms": ["Severe pain", "Temperature sensitivity"],
            "suggestions": ["Antidepressants", "Anticonvulsants"]
        },
        {
            "problem": "uncharacterized inflammatory bowel disease",
            "symptoms": ["Abdominal pain", "Diarrhea", "Bleeding"],
            "suggestions": ["Mesalamine", "Immunomodulators"]
        },
        {
            "problem": "vici syndrome",
            "symptoms": ["Callosal agenesis", "Cataracts", "Cardiomyopathy"],
            "suggestions": ["Multidisciplinary supportive care"]
        },
        {
            "problem": "wiskott-aldrich syndrome",
            "symptoms": ["Eczema", "Low platelets", "Immunodeficiency"],
            "suggestions": ["Stem cell transplant", "IVIG"]
        },
        {
            "problem": "x-linked adrenoleukodystrophy",
            "symptoms": ["Behavioral changes", "Vision loss", "Muscle weakness"],
            "suggestions": ["Lorenzo's oil", "Hematopoietic cell transplant"]
        },
        {
            "problem": "yellow nail syndrome",
            "symptoms": ["Yellow nails", "Lymphedema", "Respiratory issues"],
            "suggestions": ["Diuretics", "Vitamin E"]
        },
        {
            "problem": "zieve syndrome",
            "symptoms": ["Hemolytic anemia", "Jaundice", "Hyperlipidemia"],
            "suggestions": ["Abstinence from alcohol"]
        },
        {
            "problem": "alport syndrome",
            "symptoms": ["Kidney failure", "Hearing loss", "Eye issues"],
            "suggestions": ["ACE inhibitors", "Kidney transplant"]
        },
        {
            "problem": "boutonneuse fever",
            "symptoms": ["Fever", "Rash", "Black spot at bite site"],
            "suggestions": ["Doxycycline"]
        },
        {
            "problem": "capillaritis",
            "symptoms": ["Reddish-brown pinpoint rash"],
            "suggestions": ["Topical steroids", "Compression stockings"]
        },
        {
            "problem": "dhat syndrome",
            "symptoms": ["Anxiety", "Fatigue", "Sexual preoccupation"],
            "suggestions": ["Counseling", "Psychotherapy"]
        },
        {
            "problem": "adenoid hypertrophy",
            "symptoms": ["Mouth breathing", "Snoring", "Recurrent ear infections"],
            "suggestions": ["Adenoidectomy", "Nasal steroid sprays"]
        },
        {
            "problem": "bicornuate uterus",
            "symptoms": ["Recurrent miscarriage", "Preterm labor"],
            "suggestions": ["Surgical correction (if indicated)", "Close monitoring"]
        },
        {
            "problem": "campomelic dysplasia",
            "symptoms": ["Bowed long bones", "Bell-shaped chest", "Respiratory distress"],
            "suggestions": ["Supportive respiratory care"]
        },
        {
            "problem": "duane retraction syndrome",
            "symptoms": ["Limited eye movement", "Eyeball retraction"],
            "suggestions": ["Strabismus surgery"]
        },
        {
            "problem": "erwinia infection",
            "symptoms": ["Rare opportunistic infection", "Localized inflammation"],
            "suggestions": ["Appropriate antibiotic therapy"]
        },
        {
            "problem": "filarial lymphedema",
            "symptoms": ["Severe swelling of limbs (elephantiasis)"],
            "suggestions": ["Antiparasitic meds", "Compression therapy"]
        },
        {
            "problem": "gardner syndrome",
            "symptoms": ["Multiple intestinal polyps", "Osteomas", "Skin tumors"],
            "suggestions": ["Regular colonoscopy", "Prophylactic surgery"]
        },
        {
            "problem": "hereditary spherocytosis",
            "symptoms": ["Anemia", "Jaundice", "Enlarged spleen"],
            "suggestions": ["Folic acid", "Splenectomy"]
        },
        {
            "problem": "icthyosis vulgaris",
            "symptoms": ["Dry, scaly skin on extremities"],
            "suggestions": ["Moisturizing creams", "Keratolytic agents"]
        },
        {
            "problem": "junctural tachycardia",
            "symptoms": ["Palpitations", "Lightheadedness", "Rapid heart rate"],
            "suggestions": ["Ablation", "Anti-arrhythmic drugs"]
        },
        {
            "problem": "keratoacanthoma",
            "symptoms": ["Rapidly growing, dome-shaped skin lesion"],
            "suggestions": ["Surgical excision", "Cryotherapy"]
        },
        {
            "problem": "loiasis",
            "symptoms": ["Eye worm migration", "Localized swelling (Calabar swellings)"],
            "suggestions": ["Diethylcarbamazine"]
        },
        {
            "problem": "macrodactyly",
            "symptoms": ["Abnormally large fingers or toes"],
            "suggestions": ["Epiphysiodesis", "Reconstructive surgery"]
        },
        {
            "problem": "necrotizing fasciitis",
            "symptoms": ["Severe pain", "Rapidly spreading skin discoloration"],
            "suggestions": ["Surgical debridement", "IV antibiotics (Emergency)"]
        },
        {
            "problem": "oculopharyngeal muscular dystrophy",
            "symptoms": ["Drooping eyelids", "Swallowing difficulties"],
            "suggestions": ["Eyelid surgery", "Swallowing therapy"]
        },
        {
            "problem": "pentalogy of cantrell",
            "symptoms": ["Congenital defects of heart/diaphragm/abdominal wall"],
            "suggestions": ["Complex surgical reconstruction"]
        },
        {
            "problem": "quer'vain syndrome (de Quervain's)",
            "symptoms": ["Pain at the base of the thumb and wrist"],
            "suggestions": ["Splinting", "Corticosteroid injections"]
        },
        {
            "problem": "rachischisis",
            "symptoms": ["Severe neural tube defect involving exposed spinal cord"],
            "suggestions": ["Surgical closure", "Supportive care"]
        },
        {
            "problem": "sotos syndrome",
            "symptoms": ["Rapid childhood growth", "Large head", "Learning delay"],
            "suggestions": ["Developmental support"]
        },
        {
            "problem": "trench mouth (Vincent's angina)",
            "symptoms": ["Painful, bleeding gums", "Foul breath"],
            "suggestions": ["Professional cleaning", "Antibiotics"]
        },
        {
            "problem": "urorectal septum malformation sequence",
            "symptoms": ["Incomplete separation of urogenital and anorectal tracts"],
            "suggestions": ["Multiple staged surgical corrections"]
        },
        {
            "problem": "van der woude syndrome",
            "symptoms": ["Cleft lip/palate", "Lip pits"],
            "suggestions": ["Surgical repair"]
        },
        {
            "problem": "weill-marchesani syndrome",
            "symptoms": ["Short stature", "Small spherical lenses (eyes)"],
            "suggestions": ["Lens surgery", "Regular eye exams"]
        },
        {
            "problem": "x-linked agammaglobulinemia",
            "symptoms": ["Recurrent severe bacterial infections"],
            "suggestions": ["Lifelong antibody replacement therapy"]
        },
        {
            "problem": "y-linked deafness",
            "symptoms": ["Hearing loss specifically passed through paternal line"],
            "suggestions": ["Hearing aids", "Cochlear implants"]
        },
        {
            "problem": "zuckerkandl organ tumor (Pheochromocytoma)",
            "symptoms": ["High blood pressure", "Headache", "Palpitations"],
            "suggestions": ["Surgical resection"]
        },
        {
            "problem": "apoplexy",
            "symptoms": ["Sudden loss of consciousness or paralysis"],
            "suggestions": ["Acute stroke management protocols"]
        },
        {
            "problem": "bronchiectasis",
            "symptoms": ["Chronic cough", "Thick mucus", "Recurrent infections"],
            "suggestions": ["Airway clearance", "Antibiotics"]
        },
        {
            "problem": "chorioretinitis",
            "symptoms": ["Inflammation of the choroid and retina", "Vision impairment"],
            "suggestions": ["Corticosteroids", "Antivirals (if applicable)"]
        },
        {
            "problem": "dermatitis herpetiformis",
            "symptoms": ["Extremely itchy, blister-like rash"],
            "suggestions": ["Dapsone", "Gluten-free diet"]
        },
        {
            "problem": "gangrene",
            "symptoms": ["Discoloration (black/blue)", "Loss of sensation", "Foul-smelling discharge",
                         "Severe pain followed by numbness"],
            "suggestions": ["Surgical debridement", "Intravenous antibiotics"]
        },
        {
            "problem": "hyperhidrosis",
            "symptoms": ["Excessive sweating (palms, soles, underarms) without heat or exercise"],
            "suggestions": ["Prescription antiperspirants (aluminum chloride)", "Iontophoresis", "Botox injections"]
        },
        {
            "problem": "ichthyosis",
            "symptoms": ["Dry, scaly skin", "Fish-scale appearance", "Cracked skin"],
            "suggestions": ["Keratolytic creams (lactic acid)", "Moisturizers (petrolatum)"]
        },
        {
            "problem": "kikuchi disease",
            "symptoms": ["Fever", "Swollen neck lymph nodes", "Night sweats", "Skin rash"],
            "suggestions": ["NSAIDs (for symptoms)", "Supportive care"]
        },
        {
            "problem": "leukemia",
            "symptoms": ["Fatigue", "Frequent infections", "Easy bruising or bleeding", "Bone pain"],
            "suggestions": ["Chemotherapy", "Targeted therapy", "Stem cell transplant"]
        },
        {
            "problem": "mastitis",
            "symptoms": ["Breast pain/redness", "Warmth", "Flu-like symptoms (fever/chills)"],
            "suggestions": ["Dicloxacillin (if infection)", "Warm compresses", "Frequent nursing/pumping"]
        },
        {
            "problem": "narcolepsy (type 2)",
            "symptoms": ["Excessive daytime sleepiness without cataplexy", "Sleep attacks"],
            "suggestions": ["Modafinil", "Armodafinil"]
        },
        {
            "problem": "optic neuritis",
            "symptoms": ["Sudden vision loss in one eye", "Pain with eye movement", "Color vision deficiency"],
            "suggestions": ["Intravenous corticosteroids"]
        },
        {
            "problem": "prostatitis",
            "symptoms": ["Painful ejaculation", "Pelvic pain", "Frequent urination", "Flu-like symptoms"],
            "suggestions": ["Antibiotics (e.g., Ciprofloxacin)", "Alpha-blockers"]
        },
        {
            "problem": "quadrantanopia",
            "symptoms": ["Loss of vision in one-quarter of the visual field", "Difficulty reading"],
            "suggestions": ["Treat underlying brain injury/stroke", "Vision therapy"]
        },
        {
            "problem": "rhabdomyolysis",
            "symptoms": ["Muscle pain", "Weakness", "Dark/tea-colored urine"],
            "suggestions": ["Aggressive IV fluids"]
        },
        {
            "problem": "syphilis",
            "symptoms": ["Painless sores (chancres)", "Skin rashes", "Swollen lymph nodes"],
            "suggestions": ["Penicillin G (intramuscular)"]
        },
        {
            "problem": "torticollis",
            "symptoms": ["Twisting of the neck", "Chin tilted to one side", "Headache", "Stiffness"],
            "suggestions": ["Physical therapy", "Botulinum toxin (Botox)", "Muscle relaxants"]
        },
        {
            "problem": "ulcer (peptic)",
            "symptoms": ["Burning stomach pain", "Feeling of fullness/bloating", "Intolerance to fatty foods"],
            "suggestions": ["PPIs (e.g., Omeprazole)", "Antibiotics (for H. pylori)"]
        },
        {
            "problem": "actinic keratosis",
            "symptoms": ["Rough, scaly patches on skin", "Small, crusty bump", "Itching or burning"],
            "suggestions": ["Cryotherapy", "Topical 5-fluorouracil", "Imiquimod cream"]
        },
        {
            "problem": "bacterial vaginosis",
            "symptoms": ["Thin gray or white discharge", "Fishy odor", "Itching", "Burning during urination"],
            "suggestions": ["Metronidazole (oral or gel)", "Clindamycin cream"]
        },
        {
            "problem": "capsulitis",
            "symptoms": ["Pain at base of toe/finger", "Swelling", "Feeling like walking on a pebble"],
            "suggestions": ["Taping", "Orthotic inserts", "NSAIDs"]
        },
        {
            "problem": "dermatomyositis",
            "symptoms": ["Violet-colored rash on eyelids/knuckles", "Muscle weakness", "Difficulty swallowing"],
            "suggestions": ["Corticosteroids", "Immunosuppressants (e.g., Methotrexate)"]
        },
        {
            "problem": "erysipelas",
            "symptoms": ["Red, swollen, painful rash", "Shiny skin", "Fever", "Chills"],
            "suggestions": ["Penicillin or other antibiotics"]
        },
        {
            "problem": "gastroparesis",
            "symptoms": ["Nausea", "Vomiting", "Early fullness after eating", "Abdominal pain"],
            "suggestions": ["Metoclopramide", "Erythromycin", "Dietary adjustments"]
        },
        {
            "problem": "hemophilia",
            "symptoms": ["Excessive bleeding from cuts", "Easy bruising", "Painful, swollen joints"],
            "suggestions": ["Clotting factor replacement therapy", "Desmopressin"]
        },
        {
            "problem": "interstitial cystitis",
            "symptoms": ["Chronic pelvic pain", "Frequent urge to urinate", "Pain during intercourse"],
            "suggestions": ["Pentosan polysulfate", "Antihistamines", "Bladder instillations"]
        },
        {
            "problem": "juvenile rheumatoid arthritis",
            "symptoms": ["Joint stiffness (especially morning)", "Joint swelling", "Fever", "Rash"],
            "suggestions": ["NSAIDs", "DMARDs (e.g., Methotrexate)", "Biologic agents"]
        },
        {
            "problem": "keloids",
            "symptoms": ["Raised, rubbery scars", "Itchiness", "Tenderness over scar tissue"],
            "suggestions": ["Silicone gel sheets", "Steroid injections", "Cryotherapy"]
        },
        {
            "problem": "listeriosis",
            "symptoms": ["Fever", "Muscle aches", "Nausea", "Diarrhea", "Stiff neck (in severe cases)"],
            "suggestions": ["Intravenous antibiotics (e.g., Ampicillin)"]
        },
        {
            "problem": "melanoma",
            "symptoms": ["New or changing skin spot", "Asymmetrical border", "Irregular color", "Increasing size"],
            "suggestions": ["Surgical excision", "Immunotherapy", "Targeted therapy"]
        },
        {
            "problem": "neutropenia",
            "symptoms": ["Frequent infections", "Mouth ulcers", "Skin abscesses", "Fever"],
            "suggestions": ["G-CSF (Granulocyte-colony stimulating factor)", "Antibiotics"]
        },
        {
            "problem": "orthostatic hypotension",
            "symptoms": ["Dizziness upon standing", "Blurred vision", "Fainting"],
            "suggestions": ["Fludrocortisone", "Midodrine"]
        },
        {
            "problem": "polymyalgia rheumatica",
            "symptoms": ["Pain and stiffness in shoulders/hips", "Morning stiffness >45 mins", "Weight loss"],
            "suggestions": ["Low-dose corticosteroids"]
        },
        {
            "problem": "q fever",
            "symptoms": ["High fever", "Severe headache", "Fatigue", "Muscle pain", "Dry cough"],
            "suggestions": ["Doxycycline"]
        },
        {
            "problem": "restless legs syndrome",
            "symptoms": ["Unpleasant crawling sensation in legs", "Urge to move legs", "Worse at night"],
            "suggestions": ["Dopamine agonists", "Gabapentin", "Iron supplements"]
        },
        {
            "problem": "scleroderma",
            "symptoms": ["Hardening/tightening of skin", "Cold sensitivity (Raynaud's)", "Heartburn"],
            "suggestions": ["Vasodilators", "Immunosuppressants", "PPIs for reflux"]
        },
        {
            "problem": "tachyarrhythmia",
            "symptoms": ["Rapid, irregular heartbeat", "Dizziness", "Shortness of breath", "Fainting"],
            "suggestions": ["Beta-blockers", "Anti-arrhythmic drugs", "Catheter ablation"]
        },
        {
            "problem": "urethritis",
            "symptoms": ["Burning sensation when urinating", "Discharge from urethra", "Itching/irritation"],
            "suggestions": ["Antibiotics (e.g., Azithromycin or Doxycycline)"]
        },
        {
            "problem": "aphasia",
            "symptoms": ["Difficulty speaking", "Trouble understanding speech", "Difficulty with reading/writing"],
            "suggestions": ["Speech-language therapy", "Augmentative communication devices"]
        },
        {
            "problem": "brucellosis",
            "symptoms": ["Fever", "Sweating", "Malaise", "Joint pain", "Fatigue"],
            "suggestions": ["Doxycycline", "Rifampin"]
        },
        {
            "problem": "cryoglobulinemia",
            "symptoms": ["Fatigue", "Joint pain", "Skin rashes", "Numbness in hands/feet"],
            "suggestions": ["Immunosuppressants", "Plasmapheresis", "Treat underlying Hepatitis C"]
        },
        {
            "problem": "dyshidrotic eczema",
            "symptoms": ["Small, itchy blisters on palms/soles", "Scaling", "Cracking"],
            "suggestions": ["High-potency topical steroids", "Moisturizers", "Cool compresses"]
        },
        {
            "problem": "epiglottitis",
            "symptoms": ["High fever", "Sore throat", "Difficulty swallowing", "Drooling", "Labored breathing"],
            "suggestions": ["Intravenous antibiotics", "Airway management (Emergency)"]
        },
        {
            "problem": "follicular lymphoma",
            "symptoms": ["Painless swollen lymph nodes", "Fatigue", "Night sweats", "Weight loss"],
            "suggestions": ["Rituximab", "Chemotherapy", "Radiation therapy"]
        },
        {
            "problem": "granulomatosis with polyangiitis",
            "symptoms": ["Sinus congestion", "Bloody nasal discharge", "Shortness of breath", "Joint pain"],
            "suggestions": ["Cyclophosphamide", "Corticosteroids", "Rituximab"]
        },
        {
            "problem": "hidradenitis suppurativa",
            "symptoms": ["Painful lumps under skin", "Abscesses", "Tunneling (sinus tracts)", "Scarring"],
            "suggestions": ["Adalimumab", "Topical antibiotics", "Surgical drainage"]
        },
        {
            "problem": "idiopathic thrombocytopenic purpura (ITP)",
            "symptoms": ["Easy bruising", "Petechiae (tiny red spots)", "Prolonged bleeding", "Nosebleeds"],
            "suggestions": ["Corticosteroids", "IVIG", "Splenectomy"]
        },
        {
            "problem": "juvenile dermatomyositis",
            "symptoms": ["Rash on eyelids/knuckles", "Proximal muscle weakness", "Abdominal pain"],
            "suggestions": ["Corticosteroids", "Methotrexate", "Physical therapy"]
        },
        {
            "problem": "kearns-sayre syndrome",
            "symptoms": ["Drooping eyelids", "Limited eye movement", "Hearing loss", "Muscle weakness"],
            "suggestions": ["Coenzyme Q10", "Supportive cardiac/endocrine management"]
        },
        {
            "problem": "leprosy (Hansen's disease)",
            "symptoms": ["Discolored skin patches", "Numbness in affected areas", "Muscle weakness"],
            "suggestions": ["Multi-drug therapy (Dapsone, Rifampicin, Clofazimine)"]
        },
        {
            "problem": "myositis",
            "symptoms": ["Muscle weakness", "Muscle pain", "Fatigue", "Difficulty climbing stairs"],
            "suggestions": ["Corticosteroids", "Immunosuppressants"]
        },
        {
            "problem": "nodular scleritis",
            "symptoms": ["Severe eye pain", "Red, raised nodules on the eye", "Blurred vision"],
            "suggestions": ["Topical steroids", "Oral NSAIDs", "Systemic immunosuppressants"]
        },
        {
            "problem": "orchitis",
            "symptoms": ["Testicular pain/swelling", "Fever", "Nausea", "Discharge"],
            "suggestions": ["Antibiotics (if bacterial)", "Pain relievers", "Scrotal support"]
        },
        {
            "problem": "pyoderma gangrenosum",
            "symptoms": ["Painful, rapidly expanding ulcers with purple borders"],
            "suggestions": ["Corticosteroids", "Cyclosporine", "Wound care"]
        },
        {
            "problem": "q fever endocarditis",
            "symptoms": ["Prolonged fever", "Fatigue", "Heart murmur", "Night sweats"],
            "suggestions": ["Long-term antibiotic therapy (Doxycycline + Hydroxychloroquine)"]
        },
        {
            "problem": "reflex sympathetic dystrophy (CRPS)",
            "symptoms": ["Intense burning pain", "Swelling", "Color changes in skin", "Sensitivity to touch"],
            "suggestions": ["Gabapentin", "Physical therapy", "Nerve blocks"]
        },
        {
            "problem": "stiff-person syndrome",
            "symptoms": ["Muscle stiffness", "Painful muscle spasms", "Heightened sensitivity to stimuli"],
            "suggestions": ["Benzodiazepines (e.g., Diazepam)", "Baclofen", "IVIG"]
        },
        {
            "problem": "toxic epidermal necrolysis (TEN)",
            "symptoms": ["Widespread skin redness", "Blistering", "Skin sloughing off", "Fever"],
            "suggestions": ["Hospitalization (ICU/Burn unit)", "Discontinuation of causative drugs"]
        },
        {
            "problem": "amyloidosis",
            "symptoms": ["Fatigue", "Swelling in legs/ankles", "Shortness of breath", "Numbness in hands"],
            "suggestions": ["Chemotherapy", "Stem cell transplant", "Targeted protein stabilizers"]
        },
        {
            "problem": "bartonellosis",
            "symptoms": ["Fever", "Fatigue", "Swollen lymph nodes", "Skin lesions"],
            "suggestions": ["Azithromycin", "Doxycycline"]
        },
        {
            "problem": "candidiasis (invasive)",
            "symptoms": ["High fever", "Chills", "Fatigue", "Organ-specific symptoms (if systemic)"],
            "suggestions": ["Fluconazole", "Echinocandins (IV)"]
        },
        {
            "problem": "dermatomyositis (amyopathic)",
            "symptoms": ["Skin rash characteristic of dermatomyositis without significant muscle weakness"],
            "suggestions": ["Sun protection", "Hydroxychloroquine", "Topical corticosteroids"]
        },
        {
            "problem": "empyema",
            "symptoms": ["Chest pain", "Fever", "Shortness of breath", "Cough"],
            "suggestions": ["Antibiotics", "Chest tube drainage (thoracostomy)"]
        },
        {
            "problem": "foamy virus infection (simian)",
            "symptoms": ["Often asymptomatic in humans", "Potential for mild respiratory illness"],
            "suggestions": ["Monitoring", "Supportive care"]
        },
        {
            "problem": "goodpasture syndrome",
            "symptoms": ["Coughing up blood", "Shortness of breath", "Dark urine", "Fatigue"],
            "suggestions": ["Plasmapheresis", "Corticosteroids", "Cyclophosphamide"]
        },
        {
            "problem": "histoplasmosis",
            "symptoms": ["Fever", "Dry cough", "Chest pain", "Joint pain"],
            "suggestions": ["Itraconazole", "Amphotericin B (severe)"]
        },
        {
            "problem": "inclusion body myositis",
            "symptoms": ["Progressive weakness in quadriceps and finger flexors", "Muscle atrophy",
                         "Difficulty falling"],
            "suggestions": ["Physical therapy", "Occupational therapy"]
        },
        {
            "problem": "jeune syndrome",
            "symptoms": ["Narrow chest", "Short ribs", "Respiratory distress in infancy"],
            "suggestions": ["Supportive respiratory care", "Chest surgery (in some cases)"]
        },
        {
            "problem": "kawasaki disease",
            "symptoms": ["High fever (>5 days)", "Red eyes", "Strawberry tongue", "Swollen hands/feet", "Rash"],
            "suggestions": ["IVIG", "High-dose Aspirin"]
        },
        {
            "problem": "leukodystrophy",
            "symptoms": ["Loss of motor skills", "Difficulty walking", "Vision/hearing loss", "Speech delay"],
            "suggestions": ["Physical therapy", "Bone marrow transplant (if early)"]
        },
        {
            "problem": "mononeuritis multiplex",
            "symptoms": ["Sudden onset of weakness/numbness in two or more nerve areas"],
            "suggestions": ["Treat the underlying vasculitis or autoimmune cause"]
        },
        {
            "problem": "niemann-pick disease",
            "symptoms": ["Enlarged liver/spleen", "Developmental delay", "Poor motor coordination"],
            "suggestions": ["Supportive care", "Miglustat (for some types)"]
        },
        {
            "problem": "osteogenesis imperfecta",
            "symptoms": ["Brittle bones (frequent fractures)", "Blue sclera (eyes)", "Hearing loss"],
            "suggestions": ["Bisphosphonates", "Physical therapy", "Surgical rod placement"]
        },
        {
            "problem": "pemphigus vulgaris",
            "symptoms": ["Painful blisters on skin and mucous membranes"],
            "suggestions": ["Corticosteroids", "Rituximab", "Mycophenolate"]
        },
        {
            "problem": "q fever (chronic)",
            "symptoms": ["Persistent fatigue", "Weight loss", "Heart valve inflammation"],
            "suggestions": ["Long-term combination antibiotics (years)"]
        },
        {
            "problem": "renal tubular acidosis",
            "symptoms": ["Muscle weakness", "Bone pain", "Kidney stones", "Growth retardation (in children)"],
            "suggestions": ["Bicarbonate supplements", "Potassium citrate"]
        },
        {
            "problem": "sturge-weber syndrome",
            "symptoms": ["Port-wine birthmark on face", "Seizures", "Glaucoma"],
            "suggestions": ["Anticonvulsants", "Laser therapy for birthmark", "Glaucoma drops"]
        },
        {
            "problem": "thrombotic thrombocytopenic purpura (TTP)",
            "symptoms": ["Fever", "Confusion", "Purpura", "Anemia symptoms"],
            "suggestions": ["Plasma exchange (Plasmapheresis)", "Corticosteroids"]
        },
        {
            "problem": "acanthosis nigricans",
            "symptoms": ["Dark, velvety skin in body folds"],
            "suggestions": ["Treat underlying insulin resistance", "Topical retinoids"]
        },
        {
            "problem": "ankyloglossia",
            "symptoms": ["Short or tight lingual frenulum (tongue-tie)"],
            "suggestions": ["Frenotomy (minor surgery)", "Speech therapy"]
        },
        {
            "problem": "barrett's esophagus",
            "symptoms": ["Heartburn, acid regurgitation"],
            "suggestions": ["PPI therapy", "Endoscopic monitoring"]
        },
        {
            "problem": "cataplexy",
            "symptoms": ["Sudden muscle weakness triggered by emotion"],
            "suggestions": ["Sodium oxybate", "Antidepressants"]
        },
        {
            "problem": "diabetic retinopathy",
            "symptoms": ["Blurred vision, floaters, vision loss"],
            "suggestions": ["Blood sugar control", "Laser surgery"]
        },
        {
            "problem": "epiphyseal dysplasia",
            "symptoms": ["Joint pain, short stature, early arthritis"],
            "suggestions": ["Pain management", "Orthopedic monitoring"]
        },
        {
            "problem": "fibrodysplasia ossificans progressiva",
            "symptoms": ["Soft tissue turning to bone"],
            "suggestions": ["Pain management", "Prevent trauma"]
        },
        {
            "problem": "galactosemia",
            "symptoms": ["Jaundice, vomiting, failure to thrive"],
            "suggestions": ["Strict galactose-free diet"]
        },
        {
            "problem": "hemosiderosis",
            "symptoms": ["Organ dysfunction due to iron buildup"],
            "suggestions": ["Chelation therapy", "Phlebotomy"]
        },
        {
            "problem": "ileocolitis",
            "symptoms": ["Diarrhea, abdominal pain (Crohn's related)"],
            "suggestions": ["Corticosteroids", "Immunomodulators"]
        },
        {
            "problem": "jejunitis",
            "symptoms": ["Abdominal pain, nausea, weight loss"],
            "suggestions": ["Antibiotics (if bacterial)", "Dietary adjustment"]
        },
        {
            "problem": "kuru",
            "symptoms": ["Tremors, loss of coordination, dementia"],
            "suggestions": ["Supportive care"]
        },
        {
            "problem": "leukoplakia",
            "symptoms": ["White patches in mouth"],
            "suggestions": ["Biopsy", "Cessation of tobacco/alcohol"]
        },
        {
            "problem": "myositis ossificans",
            "symptoms": ["Hard lump in muscle, pain"],
            "suggestions": ["Physical therapy", "Avoid overexertion"]
        },
        {
            "problem": "nystagmus",
            "symptoms": ["Involuntary rhythmic eye movement"],
            "suggestions": ["Corrective lenses", "Surgery on eye muscles"]
        },
        {
            "problem": "osteochondritis dissecans",
            "symptoms": ["Joint pain, locking or catching in joint"],
            "suggestions": ["Rest, physical therapy, surgery"]
        },
        {
            "problem": "polymyositis",
            "symptoms": ["Weakness in proximal muscles"],
            "suggestions": ["Corticosteroids", "Immunosuppressants"]
        },
        {
            "problem": "quer'vain tenosynovitis",
            "symptoms": ["Pain near base of thumb"],
            "suggestions": ["Thumb spica splint", "NSAIDs"]
        },
        {
            "problem": "rhabdomyoma",
            "symptoms": ["Often asymptomatic, or obstructive symptoms"],
            "suggestions": ["Surgical removal"]
        },
        {
            "problem": "syringomyelia",
            "symptoms": ["Back pain, weakness, loss of pain sensation"],
            "suggestions": ["Surgery to drain cyst"]
        },
        {
            "problem": "trichotillomania",
            "symptoms": ["Recurrent urge to pull out hair"],
            "suggestions": ["Cognitive behavioral therapy"]
        },
        {
            "problem": "uveitis",
            "symptoms": ["Eye redness, pain, light sensitivity"],
            "suggestions": ["Steroid eye drops"]
        },
        {
            "problem": "vasculitis",
            "symptoms": ["Fever, fatigue, weight loss, organ-specific pain"],
            "suggestions": ["Corticosteroids", "Immunosuppressants"]
        },
        {
            "problem": "wernicke encephalopathy",
            "symptoms": ["Confusion, eye movement issues, ataxia"],
            "suggestions": ["Thiamine (Vitamin B1) injection"]
        },
        {
            "problem": "xeroderma pigmentosum",
            "symptoms": ["Extreme sensitivity to UV light"],
            "suggestions": ["Strict sun avoidance", "Protective clothing"]
        },
        {
            "problem": "yaws",
            "symptoms": ["Skin sores, bone pain"],
            "suggestions": ["Single-dose Azithromycin"]
        },
        {
            "problem": "zika virus",
            "symptoms": ["Fever, rash, joint pain, conjunctivitis"],
            "suggestions": ["Rest, fluids, acetaminophen"]
        },
        {
            "problem": "adenomyosis",
            "symptoms": ["Heavy, painful menstruation"],
            "suggestions": ["Hormonal IUDs", "Pain relievers"]
        },
        {
            "problem": "bunion",
            "symptoms": ["Bony bump at base of big toe"],
            "suggestions": ["Roomy shoes, orthotics, surgery"]
        },
        {
            "problem": "croup",
            "symptoms": ["Barking cough, hoarseness"],
            "suggestions": ["Humidified air, corticosteroids"]
        },
        {
            "problem": "amyoplasia",
            "symptoms": ["Congenital joint contractures, muscle weakness"],
            "suggestions": ["Physical therapy, serial casting"]
        },
        {
            "problem": "beriberi",
            "symptoms": ["Muscle wasting, loss of sensation, heart failure"],
            "suggestions": ["Thiamine supplementation"]
        },
        {
            "problem": "choreoathetosis",
            "symptoms": ["Involuntary dance-like movements"],
            "suggestions": ["Dopamine-depleting agents"]
        },
        {
            "problem": "dyskeratosis congenita",
            "symptoms": ["Abnormal skin pigmentation, nail dystrophy"],
            "suggestions": ["Bone marrow stimulants, stem cell transplant"]
        },
        {
            "problem": "ebstein anomaly",
            "symptoms": ["Cyanosis, fatigue, heart murmur"],
            "suggestions": ["Surgical repair, arrhythmia management"]
        },
        {
            "problem": "fanconi anemia",
            "symptoms": ["Bone marrow failure, physical abnormalities"],
            "suggestions": ["Stem cell transplant, androgen therapy"]
        },
        {
            "problem": "glycogen storage disease",
            "symptoms": ["Enlarged liver, low blood sugar, muscle weakness"],
            "suggestions": ["Frequent feedings, cornstarch regimen"]
        },
        {
            "problem": "homocystinuria",
            "symptoms": ["Vision problems, skeletal abnormalities, developmental delay"],
            "suggestions": ["Vitamin B6, B12, and folate supplements"]
        },
        {
            "problem": "insuloma",
            "symptoms": ["Severe hypoglycemia, dizziness, confusion"],
            "suggestions": ["Surgical resection"]
        },
        {
            "problem": "jansen metaphyseal chondrodysplasia",
            "symptoms": ["Short stature, bowed limbs, hypercalcemia"],
            "suggestions": ["Bisphosphonates, orthopedic surgery"]
        },
        {
            "problem": "kikuchi-fujimoto disease",
            "symptoms": ["Fever, tender lymphadenopathy"],
            "suggestions": ["Supportive care, NSAIDs"]
        },
        {
            "problem": "leber congenital amaurosis",
            "symptoms": ["Severe vision loss at birth, nystagmus"],
            "suggestions": ["Gene therapy"]
        }
]



    result = None
    searched_problem = ""

    available_conditions = [
        item["problem"]
        for item in medicines
    ]

    if request.method == "POST":

        searched_problem = request.form.get("problem", "").strip()
        result = None

        for item in medicines:

            if searched_problem.lower() in item["problem"].lower():
                result = {
                    "symptoms": item.get("symptoms", []),
                    "suggestions": item.get("suggestions", [])
                }

                # 🔥 SAVE TO DATABASE
                conn = get_db()
                cur = conn.cursor()

                cur.execute("""
                                    INSERT INTO history (
                                        user_id,
                                        username,
                                        problem,
                                        symptoms,
                                        suggestions,
                                        searched_at
                                    )
                                    VALUES (%s, %s, %s, %s, %s, NOW())
                                """, (
                    session.get("user_id"),
                    session["username"],
                    searched_problem,
                    json.dumps(result["symptoms"]),
                    json.dumps(result["suggestions"])
                ))

                conn.commit()
                cur.close()
                conn.close()

                break

    return render_template(
        "medicine.html",
        result=result,
        searched_problem=searched_problem,
        available_conditions=available_conditions
    )

@app.route("/history")
@login_required
def history():
    conn = get_db()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)

    cur.execute("""
        SELECT * FROM history 
        WHERE username = %s 
        ORDER BY searched_at DESC
    """, (session["username"],))

    records = cur.fetchall()

    cur.close()
    conn.close()

    return render_template("history.html", records=records)

@app.route("/download-history")
@login_required
def download_history():
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cur.execute( "SELECT problem, suggestions, symptoms, searched_at FROM history WHERE user_id = %s ORDER BY searched_at DESC", (session["user_id"],) )
        records = cur.fetchall()
        cur.close()
        conn.close()
    except Exception:
        records = []
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Problem", "Suggestions", "Symptoms", "Searched At"])
    for r in records:
        writer.writerow([r["problem"], r["suggestions"], r["symptoms"], r["searched_at"]])
    output.seek(0)
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment;filename=my_health_history.csv"}
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN PANEL ROUTES
# ═══════════════════════════════════════════════════════════════════════════════

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if session.get("auth_stage") == "complete" and "admin_id" in session:
        return redirect(url_for("admin_dashboard"))

    prefill = session.get("admin_prefill", "")
    is_superadmin = False
    if prefill:
        acc = admin_db.session.query(AdminAccount).filter_by(username=prefill).first()
        is_superadmin = acc.role == "superadmin" if acc else False

    from flask import get_flashed_messages as _gfm
    messages = _gfm(with_categories=True)

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        admin_account = admin_db.session.query(AdminAccount).filter_by(username=username).first()
        if admin_account and admin_account.check_password(password):
            session.pop("admin_prefill", None)
            session["admin_id"] = admin_account.id
            session["admin_username"] = admin_account.username
            session["admin_display"] = admin_account.display_name
            session["admin_role"] = admin_account.role
            if admin_account.has_2fa():
                session["auth_stage"] = "password_ok"
                return redirect(url_for("admin_verify_2fa"))
            else:
                session["auth_stage"] = "complete"
                return redirect(url_for("admin_dashboard"))
        flash("Invalid username or password.", "error")
        messages = [("error", "Invalid username or password.")]

    return render_template(
        "admin/login.html",
        prefill_username=prefill,
        is_superadmin=is_superadmin,
        messages=messages,
    )


@app.route("/admin/verify-2fa")
def admin_verify_2fa():
    if "admin_id" not in session:
        return redirect(url_for("signin"))
    if session.get("auth_stage") == "complete":
        return redirect(url_for("admin_dashboard"))
    admin = get_admin_account()
    has_pin = bool(admin and admin.pin_hash)
    has_webauthn = bool(admin and admin.webauthn_credential_id)
    return render_template(
        "admin/verify_2fa.html",
        has_pin=has_pin,
        has_webauthn=has_webauthn,
        webauthn_available=WEBAUTHN_AVAILABLE,
    )


@app.route("/admin/verify-pin", methods=["POST"])
def admin_verify_pin():
    if "admin_id" not in session:
        return redirect(url_for("signin"))
    admin = get_admin_account()
    pin = request.form.get("pin", "")
    if admin and admin.check_pin(pin):
        session["auth_stage"] = "complete"
        return redirect(url_for("admin_dashboard"))
    flash("Incorrect PIN. Please try again.", "error")
    return redirect(url_for("admin_verify_2fa"))


@app.route("/admin/logout")
def admin_logout():
    session.pop("admin_id", None)
    session.pop("admin_username", None)
    session.pop("admin_display", None)
    session.pop("admin_role", None)
    session.pop("auth_stage", None)
    return redirect(url_for("signin"))


# ── Security (own account) ─────────────────────────────────────────────────────

@app.route("/admin/security", methods=["GET"])
@admin_panel_login_required
def admin_security():
    admin = get_admin_account()
    return render_template(
        "admin/security.html", admin=admin, webauthn_available=WEBAUTHN_AVAILABLE
    )


@app.route("/admin/setup-pin", methods=["POST"])
@admin_panel_login_required
def admin_setup_pin():
    admin = get_admin_account()
    pin = request.form.get("pin", "")
    confirm = request.form.get("confirm_pin", "")
    if len(pin) < 4 or len(pin) > 8:
        flash("PIN must be 4–8 digits.", "error")
        return redirect(url_for("admin_security"))
    if pin != confirm:
        flash("PINs do not match.", "error")
        return redirect(url_for("admin_security"))
    if not pin.isdigit():
        flash("PIN must contain digits only.", "error")
        return redirect(url_for("admin_security"))
    admin.pin_hash = _bcrypt.hashpw(pin.encode(), _bcrypt.gensalt()).decode()
    admin_db.session.commit()
    flash("PIN set up successfully.", "success")
    return redirect(url_for("admin_security"))


@app.route("/admin/remove-pin", methods=["POST"])
@admin_panel_login_required
def admin_remove_pin():
    admin = get_admin_account()
    admin.pin_hash = None
    admin_db.session.commit()
    flash("PIN removed.", "success")
    return redirect(url_for("admin_security"))


# ── WebAuthn ───────────────────────────────────────────────────────────────────

@app.route("/admin/webauthn/register-options", methods=["POST"])
@admin_panel_login_required
def admin_webauthn_register_options():
    if not WEBAUTHN_AVAILABLE:
        return jsonify({"error": "WebAuthn not available"}), 500
    admin = get_admin_account()
    opts = generate_registration_options(
        rp_id=get_rp_id(),
        rp_name="AdminPanel",
        user_id=str(admin.id).encode(),
        user_name=admin.username,
        user_display_name=admin.display_name or admin.username,
        authenticator_selection=AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.PLATFORM,
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        supported_pub_key_algs=[COSEAlgorithmIdentifier.ECDSA_SHA_256],
    )
    session["webauthn_reg_challenge"] = bytes_to_base64url(opts.challenge)
    import webauthn as _wa
    return jsonify(json.loads(_wa.options_to_json(opts)))


@app.route("/admin/webauthn/register-verify", methods=["POST"])
@admin_panel_login_required
def admin_webauthn_register_verify():
    if not WEBAUTHN_AVAILABLE:
        return jsonify({"error": "WebAuthn not available"}), 500
    admin = get_admin_account()
    try:
        challenge = base64url_to_bytes(session.get("webauthn_reg_challenge", ""))
        credential = request.json
        verification = verify_registration_response(
            credential=credential,
            expected_rp_id=get_rp_id(),
            expected_origin=get_origin(),
            expected_challenge=challenge,
            require_user_verification=True,
        )
        admin.webauthn_credential_id = bytes_to_base64url(verification.credential_id)
        admin.webauthn_public_key = bytes_to_base64url(verification.credential_public_key)
        admin.webauthn_sign_count = verification.sign_count
        admin_db.session.commit()
        return jsonify({"verified": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/admin/webauthn/auth-options", methods=["POST"])
def admin_webauthn_auth_options():
    if not WEBAUTHN_AVAILABLE:
        return jsonify({"error": "WebAuthn not available"}), 500
    admin_id = session.get("admin_id")
    if not admin_id:
        return jsonify({"error": "Not authenticated"}), 401
    admin = admin_db.session.get(AdminAccount, admin_id)
    if not admin or not admin.webauthn_credential_id:
        return jsonify({"error": "No credential registered"}), 400
    opts = generate_authentication_options(
        rp_id=get_rp_id(),
        allow_credentials=[
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(admin.webauthn_credential_id))
        ],
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    session["webauthn_auth_challenge"] = bytes_to_base64url(opts.challenge)
    import webauthn as _wa
    return jsonify(json.loads(_wa.options_to_json(opts)))


@app.route("/admin/webauthn/auth-verify", methods=["POST"])
def admin_webauthn_auth_verify():
    if not WEBAUTHN_AVAILABLE:
        return jsonify({"error": "WebAuthn not available"}), 500
    admin_id = session.get("admin_id")
    if not admin_id:
        return jsonify({"error": "Not authenticated"}), 401
    admin = admin_db.session.get(AdminAccount, admin_id)
    try:
        challenge = base64url_to_bytes(session.get("webauthn_auth_challenge", ""))
        credential = request.json
        verification = verify_authentication_response(
            credential=credential,
            expected_rp_id=get_rp_id(),
            expected_origin=get_origin(),
            expected_challenge=challenge,
            credential_public_key=base64url_to_bytes(admin.webauthn_public_key),
            credential_current_sign_count=admin.webauthn_sign_count,
            require_user_verification=True,
        )
        admin.webauthn_sign_count = verification.new_sign_count
        admin_db.session.commit()
        session["auth_stage"] = "complete"
        return jsonify({"verified": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/admin/webauthn/remove", methods=["POST"])
@admin_panel_login_required
def admin_webauthn_remove():
    admin = get_admin_account()
    admin.webauthn_credential_id = None
    admin.webauthn_public_key = None
    admin.webauthn_sign_count = 0
    admin_db.session.commit()
    flash("Biometric credential removed.", "success")
    return redirect(url_for("admin_security"))


# ── Superadmin panel ───────────────────────────────────────────────────────────

def _render_admin_create_account_form(form):
    return render_template(
        "admin/create_account.html",
        form=form,
        regulatory_authority_options=NATIONAL_REGULATORY_AUTHORITY_OPTIONS,
        state_or_ut_options=STATE_OR_UT_OPTIONS,
    )


@app.route("/admin/accounts/create", methods=["GET", "POST"])
@admin_panel_login_required
def admin_create_account():
    if request.method == "POST":
        account_type = request.form.get("profile_type", "user").strip()
        email = request.form.get("email", "").strip().lower()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if (
            account_type not in ("user", "doctor", "seller")
            or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email)
            or not username
            or len(password) < 8
        ):
            flash("Please complete all required fields.", "error")
            return _render_admin_create_account_form(request.form)
        if _username_exists_globally(username):
            flash("Username is already taken. Please choose another username.", "error")
            return _render_admin_create_account_form(request.form)
        created = None
        try:
            if account_type == "user":
                conn = get_db(); cur = conn.cursor()
                cur.execute(
                    """INSERT INTO users (username, full_name, email, password_hash)
                       VALUES (%s,%s,%s,%s) RETURNING id""",
                    (username, request.form.get("full_name", "").strip() or username,
                     email, generate_password_hash(password)),
                )
                account_id = cur.fetchone()[0]
                cur.execute("UPDATE users SET reg_number='MED' || LPAD(id::text,6,'0') WHERE id=%s", (account_id,))
                conn.commit(); cur.close(); conn.close()
                created = account_id
            elif account_type == "doctor":
                profession = request.form.get("profession", "").strip()
                national_authority = request.form.get("national_regulatory_authority", "").strip()
                state_or_ut = request.form.get("state_or_ut", "").strip()
                state_council = request.form.get("state_registration_council", "").strip()
                professional_registration_number = request.form.get(
                    "professional_registration_number", ""
                )
                required = ["full_name", "qualification", "specialization",
                            "hospital_name", "phone", "address", "state", "district", "city"]
                if not all(request.form.get(field, "").strip() for field in required):
                    flash("Complete the doctor professional fields before creating the account.", "error")
                    return _render_admin_create_account_form(request.form)
                if (
                    not profession or len(profession) > 120
                    or national_authority not in NATIONAL_REGULATORY_AUTHORITY_OPTIONS
                    or state_or_ut not in STATE_OR_UT_OPTIONS
                    or (
                        national_authority != "Rehabilitation Council of India (RCI)"
                        and not state_council
                    )
                    or len(state_council) > 180
                    or not professional_registration_number.strip()
                    or len(professional_registration_number) > 150
                    or "\x00" in professional_registration_number
                ):
                    flash("Enter valid professional regulatory details before creating the account.", "error")
                    return _render_admin_create_account_form(request.form)
                if _doctor_registration_exists(
                    national_authority, state_or_ut, state_council,
                    professional_registration_number
                ):
                    flash("That professional registration number is already registered with this council.", "error")
                    return _render_admin_create_account_form(request.form)
                created_obj = Doctor(
                    full_name=request.form.get("full_name").strip(),
                    username=username,
                    registration_number=professional_registration_number,
                    profession=profession,
                    national_regulatory_authority=national_authority,
                    state_or_ut=state_or_ut,
                    state_registration_council=state_council,
                    professional_registration_number=professional_registration_number,
                    qualification=request.form.get("qualification").strip(),
                    specialization=request.form.get("specialization").strip(),
                    hospital_name=request.form.get("hospital_name").strip(),
                    state=request.form.get("state").strip(), district=request.form.get("district").strip(),
                    city=request.form.get("city").strip(), address=request.form.get("address").strip(),
                    phone=request.form.get("phone").strip(), email=email,
                    password_hash=_bcrypt.hashpw(password.encode(), _bcrypt.gensalt()).decode(),
                    status="pending",
                )
                admin_db.session.add(created_obj); admin_db.session.flush(); created = created_obj.id
            else:
                required = ["company_name", "owner_name", "business_type", "address", "state", "district",
                            "city", "pincode", "contact_number", "drug_license_number"]
                if not all(request.form.get(field, "").strip() for field in required):
                    flash("Complete the seller business and licence fields before creating the account.", "error")
                    return _render_admin_create_account_form(request.form)
                created_obj = PharmacyCompany(
                    company_name=request.form.get("company_name").strip(),
                    username=username, business_type=request.form.get("business_type").strip(),
                    owner_name=request.form.get("owner_name").strip(), address=request.form.get("address").strip(),
                    state=request.form.get("state").strip(), district=request.form.get("district").strip(),
                    city=request.form.get("city").strip(), pincode=request.form.get("pincode").strip(),
                    contact_number=request.form.get("contact_number").strip(), email=email,
                    drug_license_number=request.form.get("drug_license_number").strip(),
                    drug_license_type=request.form.get("drug_license_type", "").strip() or None,
                    license_authority=request.form.get("license_authority", "").strip() or None,
                    license_expiry_date=_marketplace_date(request.form.get("license_expiry_date")),
                    gst_number=request.form.get("gst_number", "").strip() or None,
                    password_hash=_bcrypt.hashpw(password.encode(), _bcrypt.gensalt()).decode(),
                    status="pending",
                )
                admin_db.session.add(created_obj); admin_db.session.flush(); created = created_obj.id
            admin_db.session.add(AccountCreationAudit(
                created_by_admin_id=session["admin_id"], account_type=account_type,
                account_id=created, username=username, email=email,
                creation_method="admin_created",
            ))
            admin_db.session.commit()
            flash("Account created successfully. Professional or seller review is still required.", "success")
            return redirect(url_for("admin_create_account"))
        except Exception as exc:
            admin_db.session.rollback()
            app.logger.warning("Admin account creation failed (%s).", type(exc).__name__)
            if "doctors_regulatory_registration_unique" in str(exc).lower():
                flash("That professional registration number is already registered with this council.", "error")
            elif "registration_number" in str(exc).lower() or "doctors_registration_number_key" in str(exc).lower():
                flash("Professional registration number is already registered.", "error")
            elif "username" in str(exc).lower() and "unique" in str(exc).lower():
                flash("Username is already taken. Please choose another username.", "error")
            else:
                flash("Account could not be created. Please check the submitted fields and try again.", "error")
    return _render_admin_create_account_form({})


@app.route("/admin/accounts/<account_type>/<int:account_id>/email", methods=["POST"])
@admin_panel_login_required
def admin_change_account_email(account_type, account_id):
    if account_type not in ("user", "doctor", "seller"):
        abort(404)
    new_email = request.form.get("email", "").strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", new_email):
        flash("Enter a valid email address.", "error")
        return redirect(request.referrer or url_for("admin_dashboard"))
    account = _account_for_type(account_type, account_id)
    if not account:
        abort(404)
    old_email = _account_email(account_type, account)
    if account_type == "user":
        conn = get_db()
        cur = conn.cursor()
        cur.execute("UPDATE users SET email=%s WHERE id=%s", (new_email, account_id))
        conn.commit()
        cur.close()
        conn.close()
    else:
        account.email = new_email
    admin_db.session.add(AccountAuditLog(
        admin_id=session["admin_id"], action="admin_email_change", account_type=account_type,
        account_id=account_id, old_value=old_email, new_value=new_email,
    ))
    admin_db.session.commit()
    flash("Email updated successfully.", "success")
    return redirect(request.referrer or url_for("admin_dashboard"))


@app.route("/admin/superadmin")
@admin_superadmin_required
def admin_superadmin_panel():
    admins = admin_db.session.query(AdminAccount).order_by(AdminAccount.role.desc(), AdminAccount.id).all()
    return render_template("admin/superadmin.html", admins=admins)


@app.route("/admin/superadmin/admin/<int:admin_id>/reset-password", methods=["POST"])
@admin_superadmin_required
def admin_sa_reset_password(admin_id):
    target = admin_db.session.get(AdminAccount, admin_id)
    if not target:
        flash("Admin not found.", "error")
        return redirect(url_for("admin_superadmin_panel"))
    if target.role == "superadmin" and target.id != session["admin_id"]:
        flash("Cannot change another superadmin's password.", "error")
        return redirect(url_for("admin_superadmin_panel"))
    new_pw = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")
    if len(new_pw) < 6:
        flash("Password must be at least 6 characters.", "error")
        return redirect(url_for("admin_superadmin_panel"))
    if new_pw != confirm:
        flash("Passwords do not match.", "error")
        return redirect(url_for("admin_superadmin_panel"))
    target.password_hash = _bcrypt.hashpw(new_pw.encode(), _bcrypt.gensalt()).decode()
    admin_db.session.commit()
    flash(f"Password updated for {target.display_name}.", "success")
    return redirect(url_for("admin_superadmin_panel"))


@app.route("/admin/superadmin/admin/<int:admin_id>/reset-pin", methods=["POST"])
@admin_superadmin_required
def admin_sa_reset_pin(admin_id):
    target = admin_db.session.get(AdminAccount, admin_id)
    if not target:
        flash("Admin not found.", "error")
        return redirect(url_for("admin_superadmin_panel"))
    new_pin = request.form.get("new_pin", "")
    if not new_pin.isdigit() or len(new_pin) < 4 or len(new_pin) > 8:
        flash("PIN must be 4–8 digits.", "error")
        return redirect(url_for("admin_superadmin_panel"))
    target.pin_hash = _bcrypt.hashpw(new_pin.encode(), _bcrypt.gensalt()).decode()
    admin_db.session.commit()
    flash(f"PIN updated for {target.display_name}.", "success")
    return redirect(url_for("admin_superadmin_panel"))


@app.route("/admin/superadmin/admin/<int:admin_id>/remove-pin", methods=["POST"])
@admin_superadmin_required
def admin_sa_remove_pin(admin_id):
    target = admin_db.session.get(AdminAccount, admin_id)
    if not target:
        flash("Admin not found.", "error")
        return redirect(url_for("admin_superadmin_panel"))
    target.pin_hash = None
    admin_db.session.commit()
    flash(f"PIN removed for {target.display_name}.", "success")
    return redirect(url_for("admin_superadmin_panel"))


@app.route("/admin/superadmin/admin/<int:admin_id>/remove-biometric", methods=["POST"])
@admin_superadmin_required
def admin_sa_remove_biometric(admin_id):
    target = admin_db.session.get(AdminAccount, admin_id)
    if not target:
        flash("Admin not found.", "error")
        return redirect(url_for("admin_superadmin_panel"))
    target.webauthn_credential_id = None
    target.webauthn_public_key = None
    target.webauthn_sign_count = 0
    admin_db.session.commit()
    flash(f"Biometric removed for {target.display_name}.", "success")
    return redirect(url_for("admin_superadmin_panel"))


@app.route("/admin/superadmin/admin/<int:admin_id>/delete", methods=["POST"])
@admin_superadmin_required
def admin_sa_delete_admin(admin_id):
    target = admin_db.session.get(AdminAccount, admin_id)
    if not target:
        flash("Admin not found.", "error")
        return redirect(url_for("admin_superadmin_panel"))
    if target.role == "superadmin":
        flash("Cannot remove a superadmin account.", "error")
        return redirect(url_for("admin_superadmin_panel"))
    if target.id == session["admin_id"]:
        flash("You cannot delete your own account.", "error")
        return redirect(url_for("admin_superadmin_panel"))
    admin_db.session.delete(target)
    admin_db.session.commit()
    flash(f"Admin '{target.display_name}' has been removed.", "success")
    return redirect(url_for("admin_superadmin_panel"))


# ── Dashboard & data pages ─────────────────────────────────────────────────────

def _make_user(row, search_count=0):
    """Wrap a real 'users' table row into a dot-accessible object for templates."""
    from types import SimpleNamespace
    return SimpleNamespace(
        id=row["id"],
        username=row["username"],
        email=row["email"],
        role="user",
        status="active",
        search_count=search_count,
        created_at=row["created_at"],
    )


def _make_search(row):
    """Wrap a real 'history' table row into a dot-accessible object for templates."""
    from types import SimpleNamespace
    return SimpleNamespace(
        id=row["id"],
        user_id=row["user_id"],
        problem=row["problem"],
        category="general",
        results_count="-",
        searched_at=row["searched_at"],
        user=SimpleNamespace(username=row["username"] or ""),
    )


@app.route("/admin/dashboard")
@admin_panel_login_required
def admin_dashboard():
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)

        cur.execute("SELECT COUNT(*) FROM users")
        total_users = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM history")
        total_searches = cur.fetchone()[0]

        cur.execute("""
            SELECT COUNT(DISTINCT user_id) FROM history
            WHERE searched_at >= NOW() - INTERVAL '30 days' AND user_id IS NOT NULL
        """)
        active_30 = cur.fetchone()[0]

        cur.execute("""
            SELECT DATE(searched_at) AS day, COUNT(*) AS cnt
            FROM history
            WHERE searched_at >= NOW() - INTERVAL '30 days'
            GROUP BY DATE(searched_at)
        """)
        day_map = {str(r["day"]): r["cnt"] for r in cur.fetchall()}

        daily_counts, labels = [], []
        for i in range(29, -1, -1):
            day = (datetime.now(timezone.utc) - timedelta(days=i)).date()
            labels.append(day.strftime("%b %d"))
            daily_counts.append(day_map.get(str(day), 0))

        cur.execute("""
            SELECT problem, COUNT(*) AS cnt
            FROM history
            GROUP BY problem
            ORDER BY cnt DESC
            LIMIT 10
        """)
        top_keywords = [(r["problem"], r["cnt"]) for r in cur.fetchall()]

        cur.execute("""
            SELECT problem AS category, COUNT(*) AS cnt
            FROM history
            GROUP BY problem
            ORDER BY cnt DESC
            LIMIT 10
        """)
        category_counts = [(r["category"], r["cnt"]) for r in cur.fetchall()]

        cur.close()
        conn.close()
    except Exception:
        total_users = total_searches = active_30 = 0
        daily_counts = [0] * 30
        labels = [(datetime.now(timezone.utc) - timedelta(days=i)).strftime("%b %d") for i in range(29, -1, -1)]
        top_keywords = []
        category_counts = []

    avg_searches = round(total_searches / total_users, 1) if total_users else 0
    return render_template(
        "admin/dashboard.html",
        total_users=total_users,
        total_searches=total_searches,
        avg_searches=avg_searches,
        active_30=active_30,
        daily_counts=json.dumps(daily_counts),
        labels=json.dumps(labels),
        top_keywords=top_keywords,
        category_counts=category_counts,
    )


@app.route("/admin/reviews")
@admin_panel_login_required
def admin_reviews():
    status_filter = request.args.get("status", "").strip()
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1
    query = admin_db.session.query(DoctorReview).join(DoctorReview.doctor)
    if status_filter == "reported":
        open_report_ids = admin_db.session.query(DoctorReviewReport.review_id).filter_by(
            status="open"
        )
        query = query.filter(DoctorReview.id.in_(open_report_ids))
    elif status_filter in ("pending", "published", "hidden"):
        query = query.filter(DoctorReview.status == status_filter)
    per_page = 50
    total_reviews = query.order_by(None).count()
    reviews = query.order_by(DoctorReview.created_at.desc()).offset(
        (page - 1) * per_page
    ).limit(per_page).all()
    reports_by_review_id = {}
    if reviews:
        open_reports = admin_db.session.query(DoctorReviewReport).filter(
            DoctorReviewReport.review_id.in_([review.id for review in reviews]),
            DoctorReviewReport.status == "open",
        ).order_by(DoctorReviewReport.created_at.asc()).all()
        for report in open_reports:
            reports_by_review_id.setdefault(report.review_id, []).append(report)
    return render_template(
        "admin/reviews.html",
        reviews=reviews,
        reports_by_review_id=reports_by_review_id,
        status_filter=status_filter,
        page=page,
        total_pages=max(1, (total_reviews + per_page - 1) // per_page),
        csrf_token=_review_csrf_token(),
    )


@app.route("/admin/reviews/<int:review_id>/status", methods=["POST"])
@admin_panel_login_required
def admin_set_review_status(review_id):
    if not _valid_review_csrf_token(request.form.get("csrf_token", "")):
        abort(400)
    new_status = request.form.get("status", "").strip()
    if new_status not in ("published", "hidden"):
        abort(400)
    review = admin_db.session.get(DoctorReview, review_id)
    if not review:
        abort(404)
    previous_status = review.status
    review.status = new_status
    review.updated_at = datetime.utcnow()
    if previous_status != new_status:
        admin_db.session.add(DoctorReviewModerationAudit(
            review_id=review.id,
            admin_id=session["admin_id"],
            previous_status=previous_status,
            new_status=new_status,
        ))
    for report in admin_db.session.query(DoctorReviewReport).filter_by(
        review_id=review.id, status="open"
    ):
        report.status = "resolved"
        report.resolved_at = utcnow_naive()
    admin_db.session.commit()
    flash("Review visibility updated.", "success")
    return redirect(url_for(
        "admin_reviews",
        status=request.args.get("status", ""),
        page=request.args.get("page", 1),
    ))


@app.route("/admin/ai-verification")
@admin_panel_login_required
def admin_ai_verification():
    status_filter = request.args.get("status", "").strip()
    owner_filter = request.args.get("owner_type", "").strip()
    search = request.args.get("search", "").strip()
    query = admin_db.session.query(DocumentVerification).order_by(
        DocumentVerification.created_at.desc()
    )
    if status_filter:
        query = query.filter(
            (DocumentVerification.ai_status == status_filter)
            | (DocumentVerification.final_status == status_filter)
        )
    if owner_filter in ("doctor", "seller"):
        query = query.filter_by(owner_type=owner_filter)
    verifications = []
    for verification in query.all():
        owner = _verification_owner(verification)
        if not owner:
            continue
        display = _owner_display(verification.owner_type, owner)
        if search and search.lower() not in " ".join(
            [display, getattr(owner, "email", ""), verification.document_type]
        ).lower():
            continue
        verifications.append((verification, owner))
    notifications = admin_db.session.query(AdminNotification).filter_by(
        is_read=False
    ).order_by(AdminNotification.created_at.desc()).limit(10).all()
    return render_template(
        "admin/ai_verification.html",
        verifications=verifications,
        notifications=notifications,
        status_filter=status_filter,
        owner_filter=owner_filter,
        search=search,
    )


@app.route("/admin/ai-verification/<int:verification_id>")
@admin_panel_login_required
def admin_ai_verification_detail(verification_id):
    verification = admin_db.session.get(DocumentVerification, verification_id)
    owner = _verification_owner(verification) if verification else None
    document = _verification_document(verification) if verification else None
    if not verification or not owner or not document:
        abort(404)
    for notification in admin_db.session.query(AdminNotification).filter_by(
        object_type="ai_verification", object_id=verification.id, is_read=False
    ).all():
        notification.is_read = True
    admin_db.session.commit()
    try:
        extracted = json.loads(verification.extracted_information or "{}")
    except (TypeError, ValueError):
        extracted = {}
    try:
        flags = json.loads(verification.ai_flags or "[]")
    except (TypeError, ValueError):
        flags = []
    audits = admin_db.session.query(DocumentVerificationAudit).filter_by(
        verification_id=verification.id
    ).order_by(DocumentVerificationAudit.created_at.desc()).all()
    return render_template(
        "admin/ai_verification_detail.html",
        verification=verification,
        owner=owner,
        document=document,
        extracted=extracted,
        flags=flags,
        audits=audits,
        owner_type=verification.owner_type,
    )


@app.route("/admin/ai-verification/<int:verification_id>/action", methods=["POST"])
@admin_panel_login_required
def admin_ai_verification_action(verification_id):
    verification = admin_db.session.get(DocumentVerification, verification_id)
    if not verification:
        abort(404)
    action = request.form.get("action", "").strip()
    note = request.form.get("admin_note", "").strip()
    _apply_verification_decision(verification, action, note)
    admin_db.session.commit()
    flash(
        {"approve": "Document approved. The account will be approved after all documents are approved.",
         "reject": "Document rejected and the application requires attention.",
         "reupload": "Re-upload requested and the applicant has been notified."}[action],
        "success" if action == "approve" else "warning",
    )
    return redirect(url_for("admin_ai_verification_detail", verification_id=verification.id))


@app.route("/admin/ai-verification/<int:verification_id>/retry", methods=["POST"])
@admin_panel_login_required
def admin_ai_verification_retry(verification_id):
    verification = admin_db.session.get(DocumentVerification, verification_id)
    if not verification:
        abort(404)
    verification.ai_status = "pending_ai_review"
    verification.final_status = "pending_admin_review"
    verification.verification_result = None
    _set_document_status(_verification_document(verification), ai_status="pending_ai_review", flags=[])
    admin_db.session.commit()
    _queue_document_verification(verification.id)
    flash("AI screening was queued again.", "success")
    return redirect(url_for("admin_ai_verification_detail", verification_id=verification.id))


@app.route("/admin/ai-verification/<int:verification_id>/document")
@admin_panel_login_required
def admin_ai_verification_document(verification_id):
    verification = admin_db.session.get(DocumentVerification, verification_id)
    document = _verification_document(verification) if verification else None
    path = _document_absolute_path(document)
    if not verification or not document or not path or not os.path.isfile(path):
        abort(404)
    return send_file(
        path,
        as_attachment=False,
        download_name=secure_filename(document.filename),
        mimetype=mimetypes.guess_type(document.filename)[0],
    )


@app.route("/admin/users")
@admin_panel_login_required
def admin_users():
    page = request.args.get("page", 1, type=int)
    search = request.args.get("search", "").strip()
    per_page = 15
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)

        where = ""
        params = []
        if search:
            where = "WHERE username ILIKE %s OR email ILIKE %s"
            params = [f"%{search}%", f"%{search}%"]

        cur.execute(f"SELECT COUNT(*) FROM users {where}", params)
        total = cur.fetchone()[0]

        cur.execute(
            f"SELECT * FROM users {where} ORDER BY created_at DESC LIMIT %s OFFSET %s",
            params + [per_page, (page - 1) * per_page],
        )
        rows = cur.fetchall()

        user_list = []
        for row in rows:
            cur.execute("SELECT COUNT(*) FROM history WHERE user_id = %s", (row["id"],))
            sc = cur.fetchone()[0]
            user_list.append(_make_user(row, sc))

        cur.close()
        conn.close()
    except Exception:
        total = 0
        user_list = []

    return render_template(
        "admin/users.html",
        users=user_list,
        pagination=AdminPaginator(user_list, page, per_page, total),
        search=search,
        status_filter="",
    )


@app.route("/admin/users/export")
@admin_panel_login_required
def admin_export_users():
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cur.execute("SELECT * FROM users ORDER BY created_at DESC")
        rows = cur.fetchall()
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["ID", "Username", "Email", "Joined"])
        for row in rows:
            cur.execute("SELECT COUNT(*) FROM history WHERE user_id = %s", (row["id"],))
            sc = cur.fetchone()[0]
            w.writerow([row["id"], row["username"], row["email"], row["created_at"].strftime("%Y-%m-%d")])
        cur.close()
        conn.close()
        out.seek(0)
        return Response(out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=users.csv"})
    except Exception:
        return "Export failed", 500


@app.route("/admin/users/<int:user_id>")
@admin_panel_login_required
def admin_user_detail(user_id):
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)

        cur.execute("SELECT * FROM users WHERE id = %s", (user_id,))
        urow = cur.fetchone()
        if not urow:
            cur.close(); conn.close()
            return "User not found", 404

        cur.execute("SELECT COUNT(*) FROM history WHERE user_id = %s", (user_id,))
        sc = cur.fetchone()[0]
        user = _make_user(urow, sc)

        cur.execute("""
            SELECT problem AS category, COUNT(*) AS cnt
            FROM history WHERE user_id = %s
            GROUP BY problem ORDER BY cnt DESC LIMIT 10
        """, (user_id,))
        cat_breakdown = [(r["category"], r["cnt"]) for r in cur.fetchall()]

        cur.execute("""
            SELECT * FROM history
            WHERE user_id = %s AND searched_at >= NOW() - INTERVAL '30 days'
            ORDER BY searched_at DESC LIMIT 20
        """, (user_id,))
        recent = [_make_search(r) for r in cur.fetchall()]

        cur.execute("""
            SELECT DATE(searched_at) AS day, COUNT(*) AS cnt
            FROM history WHERE user_id = %s
            AND searched_at >= NOW() - INTERVAL '30 days'
            GROUP BY DATE(searched_at)
        """, (user_id,))
        day_map = {str(r["day"]): r["cnt"] for r in cur.fetchall()}

        daily_counts, labels = [], []
        for i in range(29, -1, -1):
            day = (datetime.now(timezone.utc) - timedelta(days=i)).date()
            labels.append(day.strftime("%b %d"))
            daily_counts.append(day_map.get(str(day), 0))

        cur.close()
        conn.close()
    except Exception:
        return "Error loading user", 500

    return render_template(
        "admin/admin_user_detail.html",
        user=user,
        category_breakdown=cat_breakdown,
        recent_searches=recent,
        daily_counts=json.dumps(daily_counts),
        labels=json.dumps(labels),
    )


@app.route("/admin/users/<int:user_id>/delete", methods=["POST"])
@admin_panel_login_required
def admin_delete_user(user_id):
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)

        # Verify the user exists
        cur.execute("SELECT username FROM users WHERE id = %s", (user_id,))
        row = cur.fetchone()
        if not row:
            flash("User not found.", "error")
            cur.close(); conn.close()
            return redirect(url_for("admin_users"))
        username = row["username"]

        app.logger.info("[DELETE USER] Deleting user_id=%s username=%s", user_id, username)

        # ── Step 1: remove SQLAlchemy-managed records ─────────────────────────
        # Notifications sent to this patient
        notif_count = admin_db.session.query(Notification).filter_by(
            recipient_type="patient", recipient_id=user_id
        ).delete(synchronize_session=False)
        app.logger.info("[DELETE USER] Removed %s patient notifications", notif_count)

        # Appointments booked by this patient
        appt_count = admin_db.session.query(Appointment).filter_by(
            patient_id=user_id
        ).delete(synchronize_session=False)
        app.logger.info("[DELETE USER] Removed %s appointments", appt_count)

        admin_db.session.commit()

        # ── Step 2: remove raw-SQL-managed records ────────────────────────────
        # history has ON DELETE CASCADE, but delete explicitly for clarity
        cur.execute("DELETE FROM history WHERE user_id = %s", (user_id,))

        # Finally delete the user record
        cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
        conn.commit()
        cur.close()
        conn.close()

        app.logger.info("[DELETE USER] SUCCESS user_id=%s", user_id)
        flash(f"User '{username}' and all related records have been deleted.", "success")

    except Exception as e:
        try:
            admin_db.session.rollback()
        except Exception:
            pass
        app.logger.error("[DELETE USER] Failed for user_id=%s: %s", user_id, e, exc_info=True)
        flash(f"Failed to delete user: {e}", "error")

    return redirect(url_for("admin_users"))


@app.route("/admin/search-history")
@admin_panel_login_required
def admin_search_history():
    page = request.args.get("page", 1, type=int)
    search_term = request.args.get("search", "").strip()
    per_page = 20
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)

        where = ""
        params = []
        if search_term:
            where = "WHERE h.problem ILIKE %s"
            params = [f"%{search_term}%"]

        cur.execute(
            f"SELECT COUNT(*) FROM history h {where}", params
        )
        total = cur.fetchone()[0]

        cur.execute(
            f"""SELECT h.*, u.username AS uname FROM history h
                LEFT JOIN users u ON u.id = h.user_id
                {where}
                ORDER BY h.searched_at DESC LIMIT %s OFFSET %s""",
            params + [per_page, (page - 1) * per_page],
        )
        rows = cur.fetchall()
        searches = []
        for r in rows:
            from types import SimpleNamespace
            s = SimpleNamespace(
                id=r["id"],
                user_id=r["user_id"],
                problem=r["problem"],
                category="general",
                results_count="-",
                searched_at=r["searched_at"],
                user=SimpleNamespace(username=r["uname"] or r["username"] or ""),
            )
            searches.append(s)

        cur.close()
        conn.close()
    except Exception:
        total = 0
        searches = []

    return render_template(
        "admin/search_history.html",
        searches=searches,
        pagination=AdminPaginator(searches, page, per_page, total),
        search=search_term,
        category="",
        categories=[],
    )


@app.route("/admin/search-history/export")
@admin_panel_login_required
def admin_export_searches():
    fmt = request.args.get("format", "csv")
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cur.execute("""
            SELECT h.id, h.username, h.problem, h.searched_at,
                   u.username AS uname
            FROM history h
            LEFT JOIN users u ON u.id = h.user_id
            ORDER BY h.searched_at DESC
        """)
        rows = cur.fetchall()
        cur.close()
        conn.close()
    except Exception:
        rows = []

    if fmt == "json":
        data = [
            {
                "id": r["id"],
                "username": r["uname"] or r["username"] or "",
                "problem": r["problem"],
                "searched_at": r["searched_at"].isoformat() if r["searched_at"] else "",
            }
            for r in rows
        ]
        return Response(json.dumps(data, indent=2), mimetype="application/json",
                        headers={"Content-Disposition": "attachment; filename=search_history.json"})

    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["ID", "Username", "Problem", "Searched At"])
    for r in rows:
        w.writerow([
            r["id"],
            r["uname"] or r["username"] or "",
            r["problem"],
            r["searched_at"].strftime("%Y-%m-%d %H:%M") if r["searched_at"] else "",
        ])
    out.seek(0)
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=search_history.csv"})



# ═══════════════════════════════════════════════════════════════════════════════
# DOCTOR MANAGEMENT SYSTEM
# ═══════════════════════════════════════════════════════════════════════════════

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in app.config["ALLOWED_EXTENSIONS"]


def allowed_doc_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in app.config["ALLOWED_DOC_EXTENSIONS"]


def _token_digest(raw_token):
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _send_account_email(recipient, subject, purpose, html_body, text_body=None):
    """Send through optional SMTP configuration and always record the outcome.

    The application previously had no mail transport. This keeps local/dev
    workflows observable without pretending delivery happened, while allowing
    production to use SMTP_* environment configuration without code changes.
    """
    delivery = EmailDeliveryLog(
        recipient=recipient, subject=subject, purpose=purpose, status="queued"
    )
    try:
        host = os.environ.get("SMTP_HOST")
        if not host:
            app.logger.warning("Email not sent (SMTP_HOST not configured): %s -> %s", purpose, recipient)
            delivery.status = "not_configured"
            admin_db.session.add(delivery)
            return False
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = os.environ.get("SMTP_FROM", "no-reply@medicare.local")
        message["To"] = recipient
        message.set_content(text_body or "Please use the link in the HTML email.")
        message.add_alternative(html_body, subtype="html")
        port = int(os.environ.get("SMTP_PORT", "587"))
        if os.environ.get("SMTP_USE_SSL", "").lower() in ("1", "true", "yes"):
            with smtplib.SMTP_SSL(host, port, timeout=15) as smtp:
                if os.environ.get("SMTP_USERNAME"):
                    smtp.login(os.environ["SMTP_USERNAME"], os.environ.get("SMTP_PASSWORD", ""))
                smtp.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=15) as smtp:
                if os.environ.get("SMTP_USE_TLS", "true").lower() not in ("0", "false", "no"):
                    smtp.starttls()
                if os.environ.get("SMTP_USERNAME"):
                    smtp.login(os.environ["SMTP_USERNAME"], os.environ.get("SMTP_PASSWORD", ""))
                smtp.send_message(message)
        delivery.status = "sent"
        admin_db.session.add(delivery)
        return True
    except Exception as exc:
        delivery.status = "failed"
        delivery.error = str(exc)[:1000]
        admin_db.session.add(delivery)
        app.logger.warning("Account email delivery failed for %s: %s", recipient, exc)
        return False


def _issue_account_token(owner_type, owner_id, email, purpose, new_email=None, minutes=60):
    """Return the raw token once; only its digest is persisted."""
    admin_db.session.query(AccountToken).filter_by(
        owner_type=owner_type, owner_id=owner_id, purpose=purpose, used_at=None
    ).delete(synchronize_session=False)
    raw = secrets.token_urlsafe(48)
    admin_db.session.add(AccountToken(
        owner_type=owner_type, owner_id=owner_id, email=email.lower().strip(),
        token_hash=_token_digest(raw), purpose=purpose, new_email=new_email,
        expires_at=datetime.utcnow() + timedelta(minutes=minutes),
    ))
    return raw


def _account_for_type(owner_type, owner_id):
    if owner_type == "doctor":
        return admin_db.session.get(Doctor, owner_id)
    if owner_type == "seller":
        return admin_db.session.get(PharmacyCompany, owner_id)
    if owner_type == "admin":
        return admin_db.session.get(AdminAccount, owner_id)
    if owner_type == "user":
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cur.execute("SELECT * FROM users WHERE id = %s", (owner_id,))
        row = cur.fetchone()
        cur.close()
        conn.close()
        return row
    return None


def _account_email(owner_type, account):
    return account["email"] if owner_type == "user" else account.email


def _account_identifier(account_type, account):
    if account_type == "user":
        return account["username"]
    return getattr(account, "username", None) or account.email


def _find_account_by_email(email):
    email = email.strip().lower()
    conn = get_db()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    cur.execute("SELECT * FROM users WHERE LOWER(email)=LOWER(%s)", (email,))
    user = cur.fetchone()
    cur.close()
    conn.close()
    if user:
        return "user", user
    doctor = admin_db.session.query(Doctor).filter(admin_db.func.lower(Doctor.email) == email).first()
    if doctor:
        return "doctor", doctor
    seller = admin_db.session.query(PharmacyCompany).filter(admin_db.func.lower(PharmacyCompany.email) == email).first()
    if seller:
        return "seller", seller
    admin = admin_db.session.query(AdminAccount).filter(admin_db.func.lower(AdminAccount.username) == email).first()
    return ("admin", admin) if admin else (None, None)


def _find_account_by_username_and_email(username, email, account_type=None):
    """Resolve exactly one app account for password reset.

    Email is reusable, so it cannot identify an account by itself. A username
    plus matching email is required. If legacy data contains the same
    username in multiple account tables and no account type was selected,
    return no target rather than resetting an arbitrary account.
    """
    username = (username or "").strip().lower()
    email = (email or "").strip().lower()
    allowed_types = {"user", "doctor", "seller"}
    if not username or not email:
        return None, None
    if account_type and account_type not in allowed_types:
        return None, None

    candidates = []
    requested_types = [account_type] if account_type else ["user", "doctor", "seller"]

    if "user" in requested_types:
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        try:
            cur.execute(
                """SELECT * FROM users
                   WHERE LOWER(username)=LOWER(%s) AND LOWER(email)=LOWER(%s)""",
                (username, email),
            )
            candidates.extend(("user", row) for row in cur.fetchall())
        finally:
            cur.close()
            conn.close()

    if "doctor" in requested_types:
        doctor = admin_db.session.query(Doctor).filter(
            admin_db.func.lower(Doctor.username) == username,
            admin_db.func.lower(Doctor.email) == email,
        ).all()
        candidates.extend(("doctor", row) for row in doctor)

    if "seller" in requested_types:
        sellers = admin_db.session.query(PharmacyCompany).filter(
            admin_db.func.lower(PharmacyCompany.username) == username,
            admin_db.func.lower(PharmacyCompany.email) == email,
        ).all()
        candidates.extend(("seller", row) for row in sellers)

    return candidates[0] if len(candidates) == 1 else (None, None)


def _admin_notification(title, message, object_type=None, object_id=None):
    admin_db.session.add(AdminNotification(
        title=title, message=message, object_type=object_type, object_id=object_id
    ))


_VERIFICATION_JOBS = set()
_VERIFICATION_JOBS_LOCK = threading.Lock()


def _verification_document(verification):
    if verification.owner_type == "doctor":
        return admin_db.session.get(DoctorDocument, verification.document_id)
    if verification.document_type.lower().startswith("pharmacist"):
        return admin_db.session.get(PharmacistDocument, verification.document_id)
    if verification.owner_type == "seller":
        return admin_db.session.get(PharmacyDocument, verification.document_id)
    return None


def _verification_owner(verification):
    if verification.owner_type == "doctor":
        return admin_db.session.get(Doctor, verification.owner_id)
    return admin_db.session.get(PharmacyCompany, verification.owner_id)


def _set_document_status(document, ai_status=None, final_status=None, flags=None):
    if not document:
        return
    if ai_status is not None:
        document.ai_status = ai_status
    if flags is not None:
        document.ai_flags = json.dumps(flags)
    if final_status in ("admin_approved", "admin_rejected", "reupload_required"):
        document.verification_status = {
            "admin_approved": "verified",
            "admin_rejected": "rejected",
            "reupload_required": "reupload_required",
        }[final_status]
    elif ai_status in ("pending_ai_review", "ai_processing", "ai_failed"):
        document.verification_status = ai_status
    elif ai_status in ("ai_passed", "ai_flagged"):
        document.verification_status = ai_status


def _screen_document_file(file_path, document_type, profile_text=""):
    """Read document bytes and perform conservative, explainable screening.

    This intentionally reports an AI screening assessment, not legal authenticity.
    It works without an external AI credential and leaves the final decision to an
    authorized administrator.
    """
    flags = []
    extracted = {
        "filename": os.path.basename(file_path or ""),
        "document_type": document_type,
        "analysis_method": "local_document_consistency_screening",
        "mime_type": mimetypes.guess_type(file_path or "")[0] or "application/octet-stream",
    }
    if not file_path or not os.path.isfile(file_path):
        flags.append("Document file is unavailable.")
        return extracted, flags

    size = os.path.getsize(file_path)
    extracted["size_bytes"] = size
    if size < 128:
        flags.append("Document appears unreadable or empty.")
    if size > app.config["MAX_CONTENT_LENGTH"]:
        flags.append("Document exceeds the safe upload size.")

    extension = os.path.splitext(file_path)[1].lower()
    sample = b""
    try:
        with open(file_path, "rb") as handle:
            sample = handle.read(512 * 1024)
        if extension == ".pdf":
            if not sample.startswith(b"%PDF-"):
                flags.append("The uploaded PDF signature is invalid.")
            else:
                # Some PDFs contain searchable text. Extract only obvious,
                # non-sensitive matches for the admin assessment.
                text = sample.decode("latin-1", errors="ignore")
                dates = re.findall(r"\b(?:19|20)\d{2}[-/.]\d{1,2}[-/.]\d{1,2}\b", text)
                numbers = re.findall(r"\b[A-Z]{1,8}[-/]?\d{4,12}\b", text, flags=re.IGNORECASE)
                extracted["text_dates"] = dates[:10]
                extracted["text_identifiers"] = numbers[:10]
        elif extension in {".jpg", ".jpeg", ".png", ".gif", ".webp"}:
            try:
                from PIL import Image
                with Image.open(file_path) as image:
                    image.verify()
                    extracted["image_format"] = image.format
                    extracted["image_dimensions"] = list(image.size)
            except Exception:
                flags.append("Document image is unreadable.")
    except OSError:
        flags.append("Document could not be read by the screening worker.")

    # Only compare profile details when searchable text exists; lack of OCR text
    # in a scanned image is not itself evidence of a mismatch.
    text_blob = ""
    try:
        text_blob = sample.decode("latin-1", errors="ignore").lower()
    except Exception:
        pass
    if len(text_blob) > 40 and profile_text:
        expected_tokens = [p.lower() for p in re.split(r"\s+", profile_text) if len(p) >= 5]
        if expected_tokens and not any(token in text_blob for token in expected_tokens):
            flags.append("Applicant details were not found in searchable document text; admin review required.")
    extracted["profile_reference"] = profile_text
    return extracted, flags


def _update_owner_ai_status(owner_type, owner_id):
    records = admin_db.session.query(DocumentVerification).filter_by(
        owner_type=owner_type, owner_id=owner_id
    ).all()
    if not records:
        return
    statuses = {record.ai_status for record in records}
    if "ai_processing" in statuses:
        status = "processing"
    elif "pending_ai_review" in statuses:
        status = "pending"
    elif "ai_failed" in statuses:
        status = "failed"
    elif "ai_flagged" in statuses:
        status = "flagged"
    else:
        status = "passed"
    owner = _verification_owner(records[0])
    if owner:
        owner.ai_verification_status = status
        if status in ("passed", "flagged", "failed"):
            owner.verification_completed_at = datetime.utcnow()


def _run_document_verification(verification_id):
    with app.app_context():
        verification = admin_db.session.get(DocumentVerification, verification_id)
        if not verification:
            return
        document = _verification_document(verification)
        owner = _verification_owner(verification)
        verification.ai_status = "ai_processing"
        verification.final_status = "pending_admin_review"
        _set_document_status(document, ai_status="ai_processing")
        _update_owner_ai_status(verification.owner_type, verification.owner_id)
        admin_db.session.commit()
        try:
            profile = " ".join(
                str(value) for value in (
                    getattr(owner, "full_name", None),
                    getattr(owner, "owner_name", None),
                    getattr(owner, "company_name", None),
                    getattr(owner, "registration_number", None),
                    getattr(owner, "drug_license_number", None),
                ) if value
            )
            extracted, flags = _screen_document_file(
                document.file_path if document and verification.owner_type == "seller" and isinstance(document, PharmacistDocument)
                else (os.path.join(app.static_folder, document.file_path) if document else ""),
                verification.document_type,
                profile,
            )
            verification.ai_status = "ai_flagged" if flags else "ai_passed"
            verification.final_status = "requires_admin_review"
            verification.extracted_information = json.dumps(extracted)
            verification.ai_flags = json.dumps(flags)
            verification.verification_result = (
                "AI screening result — requires authorized administrative review. "
                "This assessment does not determine legal authenticity."
            )
            _set_document_status(document, ai_status=verification.ai_status, flags=flags)
            _update_owner_ai_status(verification.owner_type, verification.owner_id)
            if flags:
                _admin_notification(
                    "AI Document Verification Alert",
                    f"{verification.document_type} for "
                    f"{getattr(owner, 'full_name', None) or getattr(owner, 'company_name', 'Applicant')} "
                    + " ".join(flags),
                    "ai_verification", verification.id,
                )
            admin_db.session.commit()
        except Exception as exc:
            admin_db.session.rollback()
            verification = admin_db.session.get(DocumentVerification, verification_id)
            if verification:
                verification.ai_status = "ai_failed"
                verification.final_status = "requires_admin_review"
                verification.verification_result = (
                    "AI screening could not complete. Manual administrative review is required."
                )
                verification.ai_flags = json.dumps(["Temporary screening failure; retry or review manually."])
                _set_document_status(
                    _verification_document(verification),
                    ai_status="ai_failed",
                    flags=["Temporary screening failure; retry or review manually."],
                )
                _update_owner_ai_status(verification.owner_type, verification.owner_id)
                _admin_notification(
                    "AI Document Verification Alert",
                    f"Screening failed for verification #{verification.id}; manual review is required.",
                    "ai_verification", verification.id,
                )
                admin_db.session.commit()
            app.logger.warning("Document screening failed: %s", exc, exc_info=True)
        finally:
            with _VERIFICATION_JOBS_LOCK:
                _VERIFICATION_JOBS.discard(verification_id)


def _queue_document_verification(verification_id):
    with _VERIFICATION_JOBS_LOCK:
        if verification_id in _VERIFICATION_JOBS:
            return
        _VERIFICATION_JOBS.add(verification_id)
    threading.Thread(
        target=_run_document_verification,
        args=(verification_id,),
        name=f"medicare-ai-verification-{verification_id}",
        daemon=True,
    ).start()


def _screen_document(owner_type, owner_id, document_id, document_type, file_path, profile_text=""):
    """Create a pending record; the worker performs analysis after registration commits."""
    verification = admin_db.session.query(DocumentVerification).filter_by(
        owner_type=owner_type, owner_id=owner_id, document_id=document_id
    ).order_by(DocumentVerification.id.desc()).first()
    if not verification:
        verification = DocumentVerification(
            owner_type=owner_type, owner_id=owner_id, document_id=document_id,
            document_type=document_type, ai_status="pending_ai_review",
            extracted_information=json.dumps({
                "filename": os.path.basename(file_path or ""),
                "profile_reference": profile_text,
            }),
            ai_flags=json.dumps([]), final_status="pending_admin_review",
        )
        admin_db.session.add(verification)
    return "pending_ai_review", []


def _queue_owner_verifications(owner_type, owner_id):
    records = admin_db.session.query(DocumentVerification).filter_by(
        owner_type=owner_type, owner_id=owner_id
    ).all()
    for record in records:
        if record.ai_status in ("pending_ai_review", "ai_failed"):
            _queue_document_verification(record.id)


def _registration_owner():
    context = session.get("registration_verification") or {}
    owner_type = context.get("owner_type")
    owner_id = context.get("owner_id")
    if owner_type not in ("doctor", "seller") or not isinstance(owner_id, int):
        return None, None
    owner = _account_for_type(owner_type, owner_id)
    return owner_type, owner


def _verification_status_payload(owner_type, owner):
    records = admin_db.session.query(DocumentVerification).filter_by(
        owner_type=owner_type, owner_id=owner.id
    ).order_by(DocumentVerification.created_at.asc()).all()
    statuses = {record.ai_status for record in records}
    if getattr(owner, "status", None) == "approved":
        overall = "admin_approved"
    elif getattr(owner, "status", None) == "rejected":
        overall = "admin_rejected"
    elif "ai_processing" in statuses:
        overall = "ai_processing"
    elif "pending_ai_review" in statuses:
        overall = "pending_ai_review"
    elif "ai_failed" in statuses:
        overall = "ai_failed"
    elif "ai_flagged" in statuses:
        overall = "requires_admin_review"
    else:
        overall = "requires_admin_review" if records else "pending_ai_review"
    return {
        "overall_status": overall,
        "account_status": getattr(owner, "status", "pending"),
        "ai_status": getattr(owner, "ai_verification_status", "pending"),
        "regulatory_verification_status": getattr(
            owner, "regulatory_verification_status", None
        ),
        "records": [
            {
                "id": record.id,
                "document_type": record.document_type,
                "ai_status": record.ai_status,
                "final_status": record.final_status,
                "flags": json.loads(record.ai_flags or "[]"),
            }
            for record in records
        ],
    }


@app.route("/verification/status")
def verification_status():
    owner_type, owner = _registration_owner()
    if not owner:
        flash("Your registration status is no longer available in this session.", "warning")
        return redirect(url_for("index"))
    payload = _verification_status_payload(owner_type, owner)
    return render_template(
        "verification_status.html",
        owner_type=owner_type,
        owner=owner,
        payload=payload,
    )


@app.route("/verification/status/data")
def verification_status_data():
    owner_type, owner = _registration_owner()
    if not owner:
        return jsonify({"error": "Verification session expired."}), 403
    return jsonify(_verification_status_payload(owner_type, owner))


def _document_absolute_path(document):
    if not document:
        return None
    raw_path = document.file_path
    path = raw_path if os.path.isabs(raw_path) else os.path.join(app.static_folder, raw_path)
    path = os.path.abspath(path)
    allowed_roots = (
        os.path.abspath(app.config["DOCS_FOLDER"]),
        os.path.abspath(app.config["PHARMACY_DOCS_FOLDER"]),
    )
    return path if any(path == root or path.startswith(root + os.sep) for root in allowed_roots) else None


def _owner_display(owner_type, owner):
    return owner.full_name if owner_type == "doctor" else owner.company_name


def _send_verification_decision_email(owner_type, owner, decision, note=""):
    name = _owner_display(owner_type, owner)
    account_label = "Doctor" if owner_type == "doctor" else "Seller"
    if decision == "approved":
        subject = f"Your Medicare {account_label} Account Has Been Approved"
        heading = "Account Approved ✓"
        message = f"Your Medicare {account_label.lower()} account has been approved."
    elif decision == "reupload_required":
        subject = "Please Re-upload Your Documents"
        heading = "Please Re-upload Your Documents"
        message = "Please review the administrator's note and upload replacement documents."
    else:
        subject = "Your Medicare Application Requires Attention"
        heading = "Your Medicare Application Requires Attention"
        message = "Your application was not approved at this time. Please contact Medicare support."
    note_html = f"<p><strong>Administrator note:</strong> {note}</p>" if note else ""
    return _send_account_email(
        owner.email,
        subject,
        f"ai_verification_{decision}",
        f"<h2>{heading}</h2><p>Hello {name},</p><p>{message}</p>{note_html}",
        f"{heading}\n\nHello {name},\n\n{message}\n{('Administrator note: ' + note) if note else ''}",
    )


def _apply_verification_decision(verification, action, note=""):
    """Apply one admin decision and approve the account only when all documents pass."""
    if action not in ("approve", "reject", "reupload"):
        abort(404)
    owner = _verification_owner(verification)
    document = _verification_document(verification)
    if not owner or not document:
        abort(404)
    new_status = {
        "approve": "admin_approved",
        "reject": "admin_rejected",
        "reupload": "reupload_required",
    }[action]
    previous_status = verification.final_status
    verification.final_status = new_status
    verification.reviewed_by = session["admin_id"]
    verification.reviewed_at = datetime.utcnow()
    verification.admin_note = note or None
    _set_document_status(document, final_status=new_status)
    admin_db.session.add(DocumentVerificationAudit(
        verification_id=verification.id,
        applicant_id=owner.id,
        account_type=verification.owner_type,
        document_id=verification.document_id,
        admin_id=session["admin_id"],
        previous_status=previous_status,
        new_status=new_status,
        action=action,
        admin_note=note or None,
    ))

    records = admin_db.session.query(DocumentVerification).filter_by(
        owner_type=verification.owner_type, owner_id=verification.owner_id
    ).all()
    old_owner_status = owner.status
    if action == "reject":
        owner.status = "rejected"
        if verification.owner_type == "seller":
            owner.review_note = note or None
        else:
            owner.ai_verification_note = note or None
    elif action == "reupload":
        owner.status = "pending"
        if verification.owner_type == "seller":
            owner.review_note = note or None
        else:
            owner.ai_verification_note = note or None
    elif records and all(
        record.final_status == "admin_approved" for record in records
    ):
        owner.status = "approved"
        if verification.owner_type == "seller":
            owner.verified_at = datetime.utcnow()
            owner.verified_by = session["admin_id"]
        else:
            owner.verification_completed_at = datetime.utcnow()

    decision = None
    if owner.status == "approved" and old_owner_status != "approved":
        decision = "approved"
    elif owner.status == "rejected" and old_owner_status != "rejected":
        decision = "rejected"
    elif action == "reupload":
        decision = "reupload_required"
    if decision:
        _send_verification_decision_email(
            verification.owner_type, owner, decision, note
        )
        for record in records:
            record.email_sent = True
    return decision


def add_notification(
    recipient_type, recipient_id, message, appointment_id=None, notif_type=None,
    emergency_request_id=None,
):
    """Helper to create a notification."""
    n = Notification(
        recipient_type=recipient_type,
        recipient_id=recipient_id,
        message=message,
        appointment_id=appointment_id,
        emergency_request_id=emergency_request_id,
        notif_type=notif_type,
    )
    admin_db.session.add(n)


def _haversine_km(lat1, lon1, lat2, lon2):
    earth_radius_km = 6371.0088
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    arc = 2 * math.asin(math.sqrt(
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    ))
    return earth_radius_km * arc


def _find_nearby_doctors(latitude, longitude, exclude_ids=None):
    excluded = set(exclude_ids or ())
    now = datetime.now(timezone.utc)
    doctors = admin_db.session.query(Doctor).filter(
        Doctor.status == "approved",
        Doctor.regulatory_verification_status == "Verified",
        Doctor.emergency_duty_opt_in.is_(True),
    ).all()
    locations = {
        item.doctor_id: item
        for item in admin_db.session.query(DoctorLiveLocation).filter(
            DoctorLiveLocation.doctor_id.in_([doctor.id for doctor in doctors] or [-1])
        ).all()
    }
    measured = []
    for doctor in doctors:
        location = locations.get(doctor.id)
        is_on_duty, _reason = _doctor_is_on_emergency_duty(doctor, now)
        if doctor.id in excluded or not is_on_duty or not _doctor_location_is_fresh(location, now):
            continue
        measured.append((
            doctor,
            _haversine_km(
                latitude,
                longitude,
                float(location.latitude),
                float(location.longitude),
            ),
        ))
    measured.sort(key=lambda item: item[1])

    radius_km = EMERGENCY_SEARCH_RADIUS_KM
    while True:
        nearby = [item for item in measured if item[1] <= radius_km]
        if nearby or radius_km >= EMERGENCY_SEARCH_MAX_RADIUS_KM:
            return nearby, radius_km
        radius_km = min(EMERGENCY_SEARCH_MAX_RADIUS_KM, radius_km * 2)


def _emergency_doctor_public_details(doctor, distance_km):
    hospital = (doctor.hospital_name or "").strip()
    street_address = (doctor.address or "").strip()
    address_parts = [
        part for part in (street_address, doctor.city, doctor.state) if part and part.strip()
    ]
    address = ", ".join(part.strip() for part in address_parts)
    location_available = bool(street_address)
    hospital_latitude = (
        float(doctor.emergency_latitude)
        if doctor.emergency_latitude is not None else None
    )
    hospital_longitude = (
        float(doctor.emergency_longitude)
        if doctor.emergency_longitude is not None else None
    )
    destination = (
        f"{hospital_latitude},{hospital_longitude}"
        if hospital_latitude is not None and hospital_longitude is not None
        else ", ".join(part for part in (hospital, address) if part)
    )
    return {
        "full_name": doctor.full_name,
        "specialization": doctor.specialization,
        "verified": (
            doctor.status == "approved"
            and doctor.regulatory_verification_status == "Verified"
        ),
        "phone": (doctor.phone or "").strip() or None if doctor.emergency_phone_share else None,
        "hospital": hospital or None,
        "address": address if location_available else None,
        "location_label": address if location_available else "Location unavailable",
        "hospital_latitude": hospital_latitude,
        "hospital_longitude": hospital_longitude,
        "distance_km": round(distance_km, 1) if distance_km is not None else None,
        "maps_url": (
            f"https://www.google.com/maps/dir/?api=1&destination={quote_plus(destination)}"
            if destination else None
        ),
    }


def _dispatch_emergency_request(
    emergency, candidates=None, actor_type="system", actor_id=None
):
    previous_status = emergency.status
    if (
        emergency.patient_data_redacted_at
        or emergency.patient_latitude is None
        or emergency.patient_longitude is None
    ):
        emergency.current_doctor_id = None
        emergency.status = "no_doctor_available"
        emergency.updated_at = utcnow_naive()
        if previous_status != emergency.status:
            _record_emergency_event(
                emergency,
                emergency.status,
                "Request cannot be reassigned because patient location was redacted.",
                actor_type=actor_type,
                actor_id=actor_id,
            )
        return False
    already_notified = {
        doctor_id for (doctor_id,) in admin_db.session.query(
            EmergencyNotificationAttempt.doctor_id
        ).filter_by(emergency_request_id=emergency.id).all()
    }
    if candidates is None:
        candidates, _ = _find_nearby_doctors(
            float(emergency.patient_latitude),
            float(emergency.patient_longitude),
            exclude_ids=already_notified,
        )
    else:
        candidates = [candidate for candidate in candidates if candidate[0].id not in already_notified]
    if not candidates:
        emergency.current_doctor_id = None
        emergency.status = "no_doctor_available"
        emergency.updated_at = utcnow_naive()
        if previous_status != emergency.status:
            _record_emergency_event(
                emergency,
                emergency.status,
                "No further verified doctor with a recorded location was available in range.",
            )
        return False

    doctor, _distance_km = candidates[0]
    attempt_number = admin_db.session.query(
        admin_db.func.coalesce(admin_db.func.max(EmergencyNotificationAttempt.attempt_number), 0)
    ).filter_by(emergency_request_id=emergency.id).scalar() + 1
    admin_db.session.add(EmergencyNotificationAttempt(
        emergency_request_id=emergency.id,
        doctor_id=doctor.id,
        attempt_number=attempt_number,
        status="notified",
        notified_at=utcnow_naive(),
    ))
    emergency.current_doctor_id = doctor.id
    emergency.status = "notified"
    emergency.updated_at = utcnow_naive()
    _record_emergency_event(
        emergency,
        emergency.status,
        f"Doctor notification attempt {attempt_number} sent.",
            actor_type=actor_type,
            actor_id=actor_id,
    )
    add_notification(
        "doctor",
        doctor.id,
        "A public emergency-help request needs prompt attention. Open the secure request to view details.",
        notif_type="emergency_request",
        emergency_request_id=emergency.id,
    )
    return True


def _record_emergency_event(
    emergency, status, detail=None, actor_type=None, actor_id=None
):
    admin_db.session.add(EmergencyRequestEvent(
        emergency_request_id=emergency.id,
        status=status,
        detail=detail,
        actor_type=actor_type,
        actor_id=actor_id,
        created_at=utcnow_naive(),
    ))


def _handoff_emergency_request(emergency, detail, actor_type="system", actor_id=None):
    doctor_id = emergency.current_doctor_id
    if doctor_id:
        attempt = admin_db.session.query(EmergencyNotificationAttempt).filter_by(
            emergency_request_id=emergency.id,
            doctor_id=doctor_id,
        ).order_by(EmergencyNotificationAttempt.attempt_number.desc()).first()
        if attempt and attempt.status in ("notified", "responded", "en_route", "arrived"):
            attempt.status = "handed_over"
    emergency.current_doctor_id = None
    emergency.status = "escalated"
    emergency.updated_at = utcnow_naive()
    _record_emergency_event(
        emergency,
        "escalated",
        detail,
        actor_type=actor_type,
        actor_id=actor_id,
    )


def _end_doctor_emergency_duty(doctor_id, detail, actor_type="doctor"):
    admin_db.session.query(DoctorLiveLocation).filter_by(
        doctor_id=doctor_id
    ).delete(synchronize_session=False)
    cases = admin_db.session.query(EmergencyRequest).filter(
        EmergencyRequest.current_doctor_id == doctor_id,
        EmergencyRequest.status.in_(ACTIVE_EMERGENCY_STATUSES),
    ).with_for_update().all()
    for emergency in cases:
        if emergency.status == "notified":
            attempt = admin_db.session.query(EmergencyNotificationAttempt).filter_by(
                emergency_request_id=emergency.id,
                doctor_id=doctor_id,
            ).order_by(EmergencyNotificationAttempt.attempt_number.desc()).first()
            if attempt and attempt.status == "notified":
                attempt.status = "off_duty"
            emergency.current_doctor_id = None
            emergency.status = "searching"
            emergency.updated_at = utcnow_naive()
            _record_emergency_event(
                emergency,
                "searching",
                "Previously assigned doctor went off duty; seeking another eligible doctor.",
                actor_type=actor_type,
                actor_id=doctor_id,
            )
            _dispatch_emergency_request(emergency)
        else:
            _handoff_emergency_request(
                emergency,
                detail,
                actor_type=actor_type,
                actor_id=doctor_id,
            )


def _process_expired_emergency_requests():
    cutoff = utcnow_naive() - timedelta(minutes=EMERGENCY_ESCALATION_MINUTES)
    with app.app_context():
        # Apply retention first so expired cases cannot trigger a fresh
        # location-based dispatch in this same worker cycle.
        _redact_expired_emergency_patient_data()
        request_ids = admin_db.session.query(EmergencyRequest.id).filter_by(
            status="notified"
        ).all()
        for (request_id,) in request_ids:
            emergency = admin_db.session.query(EmergencyRequest).filter_by(
                id=request_id, status="notified"
            ).with_for_update(skip_locked=True).first()
            if not emergency:
                continue
            doctor = admin_db.session.get(Doctor, emergency.current_doctor_id)
            location = (
                admin_db.session.get(DoctorLiveLocation, doctor.id)
                if doctor else None
            )
            on_duty, _reason = _doctor_is_on_emergency_duty(doctor)
            if not on_duty or not _doctor_location_is_fresh(location):
                attempt = admin_db.session.query(
                    EmergencyNotificationAttempt
                ).filter_by(
                    emergency_request_id=emergency.id,
                    doctor_id=emergency.current_doctor_id,
                    status="notified",
                ).order_by(
                    EmergencyNotificationAttempt.attempt_number.desc()
                ).first()
                if attempt:
                    attempt.status = "off_duty" if not on_duty else "location_stale"
                emergency.current_doctor_id = None
                emergency.status = "searching"
                emergency.updated_at = utcnow_naive()
                _record_emergency_event(
                    emergency,
                    "searching",
                    "Assigned doctor was no longer eligible; seeking another eligible doctor.",
                )
                _dispatch_emergency_request(emergency)
                admin_db.session.commit()
                continue
            previous_attempt = admin_db.session.query(
                EmergencyNotificationAttempt
            ).filter_by(
                emergency_request_id=emergency.id,
                doctor_id=emergency.current_doctor_id,
                status="notified",
            ).order_by(EmergencyNotificationAttempt.attempt_number.desc()).first()
            if not previous_attempt or previous_attempt.notified_at > cutoff:
                admin_db.session.rollback()
                continue
            previous_attempt.status = "no_response"
            emergency.status = "searching"
            _dispatch_emergency_request(emergency)
            admin_db.session.commit()

        active_ids = admin_db.session.query(EmergencyRequest.id).filter(
            EmergencyRequest.status.in_(("responded", "en_route", "arrived"))
        ).all()
        for (request_id,) in active_ids:
            emergency = admin_db.session.query(EmergencyRequest).filter(
                EmergencyRequest.id == request_id,
                EmergencyRequest.status.in_(("responded", "en_route", "arrived")),
            ).with_for_update(skip_locked=True).first()
            if not emergency or not emergency.current_doctor_id:
                continue
            doctor = admin_db.session.get(Doctor, emergency.current_doctor_id)
            on_duty, _reason = _doctor_is_on_emergency_duty(doctor)
            if not on_duty:
                _handoff_emergency_request(
                    emergency,
                    "Assigned doctor reached shift end or went off duty; case handed to emergency coordination.",
                )
                admin_db.session.commit()

        # Stale and off-duty device coordinates are not retained or dispatchable.
        location_cutoff = utcnow_naive() - timedelta(
            seconds=EMERGENCY_LOCATION_STALE_SECONDS
        )
        admin_db.session.query(DoctorLiveLocation).filter(
            DoctorLiveLocation.updated_at < location_cutoff
        ).delete(synchronize_session=False)
        # A location is also removed as soon as scheduled duty ends or consent
        # is withdrawn; stale values must never become dispatchable on re-login.
        live_doctor_ids = [
            doctor_id for (doctor_id,) in admin_db.session.query(
                DoctorLiveLocation.doctor_id
            ).all()
        ]
        off_duty_ids = []
        for doctor_id in live_doctor_ids:
            doctor = admin_db.session.get(Doctor, doctor_id)
            eligible, _reason = _doctor_is_on_emergency_duty(doctor)
            if not eligible:
                off_duty_ids.append(doctor_id)
        if off_duty_ids:
            admin_db.session.query(DoctorLiveLocation).filter(
                DoctorLiveLocation.doctor_id.in_(off_duty_ids)
            ).delete(synchronize_session=False)
        admin_db.session.commit()


def _redact_expired_emergency_patient_data():
    cutoff = utcnow_naive() - timedelta(days=EMERGENCY_PATIENT_RETENTION_DAYS)
    expired = admin_db.session.query(EmergencyRequest).filter(
        EmergencyRequest.created_at <= cutoff,
        EmergencyRequest.patient_data_redacted_at.is_(None),
    ).order_by(EmergencyRequest.id).with_for_update(skip_locked=True).limit(500).all()
    if not expired:
        return
    now = utcnow_naive()
    for emergency in expired:
        if emergency.status in ACTIVE_EMERGENCY_STATUSES and emergency.current_doctor_id:
            _handoff_emergency_request(
                emergency,
                "Patient details reached the 30-day retention limit; case handed to emergency coordination.",
                actor_type="system",
            )
        emergency.patient_name = "Redacted"
        emergency.patient_mobile = "Redacted"
        emergency.patient_latitude = None
        emergency.patient_longitude = None
        emergency.patient_location_updated_at = None
        emergency.patient_data_redacted_at = now
        _record_emergency_event(
            emergency,
            emergency.status,
            "Patient contact details and coordinates redacted after 30-day retention.",
            actor_type="system",
        )
    admin_db.session.commit()
    app.logger.info(
        "Redacted patient details from %d expired emergency record(s).",
        len(expired),
    )


def _emergency_escalation_worker():
    while True:
        try:
            _process_expired_emergency_requests()
        except Exception:
            app.logger.warning("Emergency request escalation check failed.")
            try:
                admin_db.session.remove()
            except Exception:
                pass
        threading.Event().wait(30)


def check_appointment_expiry():
    """Cancel appointments not paid within 3 hours of acceptance."""
    try:
        now = datetime.utcnow()
        expiry_cutoff = now - timedelta(hours=3)
        expired = admin_db.session.query(Appointment).filter(
            Appointment.status == "Accepted",
            Appointment.payment_status == "Pending",
            Appointment.accepted_at != None,
            Appointment.accepted_at <= expiry_cutoff
        ).all()
        for appt in expired:
            appt.status = "Payment Expired"
            appt.payment_status = "Expired"
            appt.cancelled_by = "system"
            appt.cancelled_at = now
            appt.cancellation_reason = "Advance payment not completed within 3 hours."
            add_notification(
                "patient", appt.patient_id,
                f"Your appointment with Dr. {appt.doctor.full_name} on "
                f"{appt.appointment_date.strftime('%d %b %Y')} at {appt.appointment_time} "
                f"has been cancelled due to non-payment within 3 hours.",
                appointment_id=appt.id, notif_type="cancelled"
            )
            add_notification(
                "doctor", appt.doctor_id,
                f"Appointment with {appt.patient_name} on "
                f"{appt.appointment_date.strftime('%d %b %Y')} at {appt.appointment_time} "
                f"has been cancelled (payment timeout).",
                appointment_id=appt.id, notif_type="cancelled"
            )
        if expired:
            admin_db.session.commit()
    except Exception as e:
        print(f"Expiry check error: {e}")


def doctor_login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "doctor_id" not in session:
            flash("Please log in as a doctor to access this page.", "warning")
            return redirect(url_for("doctor_login"))
        return f(*args, **kwargs)
    return decorated


# ── Doctor Signup ──────────────────────────────────────────────────────────────

@app.route("/doctor/signup", methods=["GET", "POST"])
def doctor_signup():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        profession = request.form.get("profession", "").strip()
        national_authority = request.form.get("national_regulatory_authority", "").strip()
        state_or_ut = request.form.get("state_or_ut", "").strip()
        state_council = request.form.get("state_registration_council", "").strip()
        # Preserve the submitted spelling and punctuation; trim only when
        # validating emptiness and duplicate registrations.
        registration_number = request.form.get("professional_registration_number", "")
        qualification_values = request.form.getlist("qualification_multi")
        other_qualification = request.form.get("qualification_other", "").strip()
        if other_qualification:
            if "Other" in qualification_values:
                qualification_values[qualification_values.index("Other")] = f"Other: {other_qualification}"
            else:
                qualification_values.append(other_qualification)
        qualification = ", ".join(qualification_values) or request.form.get("qualification", "").strip()
        specialization_values = request.form.getlist("specialization_multi")
        other_specialization = request.form.get("specialization_other", "").strip()
        if other_specialization:
            if "Other" in specialization_values:
                specialization_values[specialization_values.index("Other")] = f"Other: {other_specialization}"
            else:
                specialization_values.append(other_specialization)
        specialization = ", ".join(specialization_values) or request.form.get("specialization", "").strip()
        hospital_name = request.form.get("hospital_name", "").strip()
        state = request.form.get("state", "").strip()
        district = request.form.get("district", "").strip()
        city = request.form.get("city", "").strip()
        address = request.form.get("address", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip()
        username = request.form.get("username", "").strip()
        experience_years = request.form.get("experience_years", "0").strip()
        consultation_fee = request.form.get("consultation_fee", "0").strip()
        available_days = request.form.get("available_days", "").strip()
        avail_from = request.form.get("available_from", "").strip()
        avail_to = request.form.get("available_to", "").strip()
        available_time = f"{avail_from}-{avail_to}" if avail_from and avail_to else request.form.get("available_time", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        dob_str = request.form.get("dob", "").strip()
        upi_id = request.form.get("upi_id", "").strip()
        bank_account_holder = request.form.get("bank_account_holder", "").strip()

        # Validation
        required = [
            full_name, profession, national_authority, state_or_ut,
            registration_number, qualification, specialization, hospital_name,
            state, district, city, address, phone, email, username, password,
        ]
        if (
            not all(required)
            or (
                national_authority != "Rehabilitation Council of India (RCI)"
                and not state_council.strip()
            )
            or not registration_number.strip()
            or len(qualification) > 200
            or len(specialization) > 150
        ):
            flash("All required fields must be filled.", "danger")
            return redirect(url_for("doctor_signup"))
        if (
            len(profession) > 120
            or national_authority not in NATIONAL_REGULATORY_AUTHORITY_OPTIONS
            or state_or_ut not in STATE_OR_UT_OPTIONS
            or len(state_council) > 180
            or len(registration_number) > 150
            or "\x00" in registration_number
        ):
            flash("Enter valid professional regulatory information.", "danger")
            return redirect(url_for("doctor_signup"))

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return redirect(url_for("doctor_signup"))

        if len(password) < 6:
            flash("Password must be at least 6 characters.", "danger")
            return redirect(url_for("doctor_signup"))

        if _username_exists_globally(username):
            flash("Username is already taken. Please choose another username.", "danger")
            return redirect(url_for("doctor_signup"))

        if _doctor_registration_exists(
            national_authority, state_or_ut, state_council, registration_number
        ):
            flash("That professional registration number is already registered with this council.", "danger")
            return redirect(url_for("doctor_signup"))

        required_doc_fields = ("govt_id", "medical_cert", "degree_cert")
        if any(
            not request.files.get(field)
            or not request.files[field].filename
            or not allowed_doc_file(request.files[field].filename)
            for field in required_doc_fields
        ):
            flash("Upload a valid government ID, registration certificate, and professional degree certificate.", "danger")
            return redirect(url_for("doctor_signup"))

        # Handle profile photo
        profile_photo_path = None
        if "profile_photo" in request.files:
            file = request.files["profile_photo"]
            if file and file.filename and allowed_file(file.filename):
                safe_registration_number = secure_filename(registration_number) or "professional-registration"
                fname = secure_filename(f"{safe_registration_number}_{file.filename}")
                save_path = os.path.join(app.config["UPLOAD_FOLDER"], fname)
                file.save(save_path)
                profile_photo_path = f"uploads/doctors/{fname}"

        # Parse DOB
        dob = None
        if dob_str:
            try:
                dob = datetime.strptime(dob_str, "%Y-%m-%d").date()
            except ValueError:
                pass

        # Hash password
        pw_hash = _bcrypt.hashpw(password.encode(), _bcrypt.gensalt()).decode()

        doctor = Doctor(
            full_name=full_name,
            username=username,
            registration_number=registration_number,
            profession=profession,
            national_regulatory_authority=national_authority,
            state_or_ut=state_or_ut,
            state_registration_council=state_council,
            professional_registration_number=registration_number,
            qualification=qualification,
            specialization=specialization,
            hospital_name=hospital_name,
            state=state,
            district=district,
            city=city,
            address=address,
            phone=phone,
            email=email,
            experience_years=int(experience_years) if experience_years.isdigit() else 0,
            consultation_fee=float(consultation_fee) if consultation_fee else 0,
            available_days=available_days,
            available_time=available_time,
            profile_photo=profile_photo_path,
            password_hash=pw_hash,
            status="pending",
            dob=dob,
            upi_id=upi_id or None,
            bank_account_holder=bank_account_holder or None,
        )
        admin_db.session.add(doctor)
        try:
            admin_db.session.flush()  # get doctor.id before saving docs
        except IntegrityError as exc:
            admin_db.session.rollback()
            constraint_name = getattr(
                getattr(getattr(exc, "orig", None), "diag", None),
                "constraint_name",
                None,
            )
            if constraint_name in {
                "doctors_regulatory_registration_unique",
                "doctors_registration_number_key",
            }:
                if profile_photo_path:
                    photo_path = os.path.join(app.static_folder, profile_photo_path)
                    if os.path.isfile(photo_path):
                        os.remove(photo_path)
                flash(
                    "That professional registration number is already registered with this council.",
                    "danger",
                )
                return redirect(url_for("doctor_signup"))
            raise

        # Handle document uploads
        doc_fields = [
            ("govt_id", "Government Photo ID"),
            ("medical_cert", "Registration Certificate / Professional Certificate"),
            ("degree_cert", "Professional Qualification / Degree Certificate"),
            ("hospital_id", "Hospital ID / Employment Letter"),
        ]
        for field_name, field_label in doc_fields:
            if field_name in request.files:
                f = request.files[field_name]
                if f and f.filename and allowed_doc_file(f.filename):
                    safe_registration_number = secure_filename(registration_number) or "professional-registration"
                    safe_name = secure_filename(
                        f"{safe_registration_number}_{field_name}_{f.filename}"
                    )
                    save_path = os.path.join(app.config["DOCS_FOLDER"], safe_name)
                    f.save(save_path)
                    doc = DoctorDocument(
                        doctor_id=doctor.id,
                        doc_type=field_name,
                        doc_label=field_label,
                        filename=safe_name,
                        file_path=f"uploads/doctor_docs/{safe_name}",
                    )
                    admin_db.session.add(doc)
                    admin_db.session.flush()
                    ai_status, flags = _screen_document(
                        "doctor", doctor.id, doc.id, field_label,
                        os.path.join(app.static_folder, doc.file_path),
                        f"{registration_number} {full_name}",
                    )
                    doc.ai_status = ai_status
                    doc.ai_flags = json.dumps(flags)
                    doc.verification_status = ai_status

        # Generate auto slots from availability
        generate_auto_slots(doctor)
        admin_db.session.commit()
        _queue_owner_verifications("doctor", doctor.id)
        session["registration_verification"] = {"owner_type": "doctor", "owner_id": doctor.id}
        return redirect(url_for("verification_status"))

    return render_template(
        "doctor_signup.html",
        regulatory_authority_options=NATIONAL_REGULATORY_AUTHORITY_OPTIONS,
        state_or_ut_options=STATE_OR_UT_OPTIONS,
    )


# ── Doctor Login ───────────────────────────────────────────────────────────────

@app.route("/doctor/login", methods=["GET", "POST"])
def doctor_login():
    if request.method == "POST":
        identifier = request.form.get("identifier", request.form.get("email", "")).strip()
        password = request.form.get("password", "")

        if not identifier or not password:
            flash("Email/username and password are required.", "danger")
            return redirect(url_for("doctor_login"))

        doctor = admin_db.session.query(Doctor).filter_by(username=identifier).first()
        candidates = [doctor] if doctor else admin_db.session.query(Doctor).filter(
            admin_db.func.lower(Doctor.email) == identifier.lower()
        ).all()

        if not candidates:
            flash("No account found with that email.", "danger")
            return redirect(url_for("doctor_login"))

        doctor = next((candidate for candidate in candidates if candidate.check_password(password)), None)
        if not doctor:
            flash("Invalid password.", "danger")
            return redirect(url_for("doctor_login"))

        if doctor.status == "pending":
            flash("Your account is pending admin approval. Please check back later.", "warning")
            return redirect(url_for("doctor_login"))

        if doctor.status == "rejected":
            flash("Your registration has been rejected. Please contact support.", "danger")
            return redirect(url_for("doctor_login"))

        # Approved — log in
        session["doctor_id"] = doctor.id
        session["doctor_name"] = doctor.full_name
        session["doctor_email"] = doctor.email
        flash(f"Welcome, Dr. {doctor.full_name}!", "success")
        return redirect(url_for("doctor_dashboard"))

    return render_template("doctor_login.html")


@app.route("/doctor/profile/change-email", methods=["GET", "POST"])
@doctor_login_required
def doctor_change_email():
    if request.method == "POST":
        error = _change_email_for_session("doctor", session["doctor_id"], request.form.get("new_email", ""))
        if error:
            flash(error, "danger")
        else:
            admin_db.session.commit()
            flash("Email updated successfully.", "success")
            return redirect(url_for("doctor_dashboard"))
    return render_template("change_email.html", account_type="doctor")


# ── Doctor Logout ──────────────────────────────────────────────────────────────

@app.route("/doctor/logout")
def doctor_logout():
    doctor_id = session.get("doctor_id")
    if doctor_id:
        _end_doctor_emergency_duty(
            doctor_id, "Doctor logged out; active case handed to coordination."
        )
        admin_db.session.commit()
    session.pop("doctor_id", None)
    session.pop("doctor_name", None)
    session.pop("doctor_email", None)
    flash("You have been logged out.", "info")
    return redirect(url_for("doctor_login"))


# ── Doctor Dashboard ───────────────────────────────────────────────────────────

@app.route("/doctor/dashboard")
@doctor_login_required
def doctor_dashboard():
    check_appointment_expiry()
    doctor = admin_db.session.get(Doctor, session["doctor_id"])
    if not doctor:
        session.pop("doctor_id", None)
        return redirect(url_for("doctor_login"))

    today = datetime.now(APP_TIMEZONE).date()
    all_appts = doctor.appointments

    today_appts = sorted(
        [a for a in all_appts if a.appointment_date == today],
        key=lambda x: x.appointment_time
    )
    upcoming_appts = sorted(
        [a for a in all_appts if a.appointment_date > today],
        key=lambda x: x.appointment_date
    )
    previous_appts = sorted(
        [a for a in all_appts if a.appointment_date < today],
        key=lambda x: x.appointment_date, reverse=True
    )
    doctor_metrics = _doctor_metrics([doctor.id])[doctor.id]
    recent_reviews = admin_db.session.query(DoctorReview).filter_by(
        doctor_id=doctor.id, status="published"
    ).order_by(DoctorReview.created_at.desc()).limit(5).all()

    history_period = request.args.get("history_period", "all")
    history_query = admin_db.session.query(Appointment).filter_by(
        doctor_id=doctor.id, status="Completed"
    )
    date_from = date_to = None
    if history_period == "month":
        local_now = datetime.now(APP_TIMEZONE)
        month_start = local_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        month_start_utc = month_start.astimezone(timezone.utc).replace(tzinfo=None)
        history_query = history_query.filter(
            Appointment.completed_at >= month_start_utc
        )
    elif history_period == "custom":
        try:
            date_from = datetime.strptime(request.args.get("date_from", ""), "%Y-%m-%d").date()
        except ValueError:
            date_from = None
        try:
            date_to = datetime.strptime(request.args.get("date_to", ""), "%Y-%m-%d").date()
        except ValueError:
            date_to = None
        if date_from:
            start_local = datetime.combine(date_from, datetime.min.time(), APP_TIMEZONE)
            history_query = history_query.filter(
                Appointment.completed_at >= start_local.astimezone(timezone.utc).replace(tzinfo=None)
            )
        if date_to:
            end_local = datetime.combine(date_to + timedelta(days=1), datetime.min.time(), APP_TIMEZONE)
            history_query = history_query.filter(
                Appointment.completed_at < end_local.astimezone(timezone.utc).replace(tzinfo=None)
            )
    else:
        history_period = "all"
    try:
        history_page = max(1, int(request.args.get("history_page", "1")))
    except ValueError:
        history_page = 1
    history_pagination = history_query.order_by(
        Appointment.completed_at.desc().nullslast(),
        Appointment.appointment_date.desc(),
        Appointment.id.desc(),
    ).paginate(page=history_page, per_page=50, error_out=False)

    unread_notif_count = admin_db.session.query(Notification).filter_by(
        recipient_type="doctor", recipient_id=doctor.id, is_read=False
    ).count()
    on_duty, duty_reason = _doctor_is_on_emergency_duty(doctor)
    live_location = admin_db.session.get(DoctorLiveLocation, doctor.id)
    if not doctor.emergency_duty_opt_in:
        emergency_duty_status = "Not enrolled for emergency duty"
    elif not on_duty:
        emergency_duty_status = duty_reason
    elif _doctor_location_is_fresh(live_location):
        emergency_duty_status = "On duty · location updates are current"
    else:
        emergency_duty_status = "On duty · waiting for location permission or a fresh update"

    return render_template(
        "doctor_dashboard.html",
        doctor=doctor,
        today_appts=today_appts,
        upcoming_appts=upcoming_appts,
        previous_appts=previous_appts,
        total_patients=doctor_metrics["patients_served"],
        doctor_metrics=doctor_metrics,
        recent_reviews=recent_reviews,
        history_pagination=history_pagination,
        history_period=history_period,
        history_date_from=date_from,
        history_date_to=date_to,
        today=today,
        unread_notif_count=unread_notif_count,
        emergency_duty_status=emergency_duty_status,
        emergency_duty_eligible=on_duty,
        emergency_duty_csrf_token=_review_csrf_token(),
        emergency_location_updated_at=(
            local_datetime(live_location.updated_at)
            if _doctor_location_is_fresh(live_location) else None
        ),
    )


@app.route("/doctor/emergency-duty/status")
@doctor_login_required
def doctor_emergency_duty_status():
    doctor = admin_db.session.get(Doctor, session["doctor_id"])
    if not doctor:
        return jsonify(error="Doctor account not found."), 404
    eligible, reason = _doctor_is_on_emergency_duty(doctor)
    location = admin_db.session.get(DoctorLiveLocation, doctor.id)
    return jsonify(
        opted_in=bool(doctor.emergency_duty_opt_in),
        eligible=eligible,
        reason=reason,
        location_fresh=_doctor_location_is_fresh(location),
        location_updated_at=(
            local_datetime(location.updated_at)
            if _doctor_location_is_fresh(location) else None
        ),
        stale_after_seconds=EMERGENCY_LOCATION_STALE_SECONDS,
    )


@app.route("/doctor/emergency-duty/location", methods=["POST"])
@doctor_login_required
def doctor_update_emergency_location():
    if not request.is_json:
        abort(415)
    data = request.get_json(silent=True) or {}
    if not _valid_review_csrf_token(str(data.get("csrf_token", ""))):
        abort(400)
    doctor = admin_db.session.get(Doctor, session["doctor_id"])
    if not doctor:
        return jsonify(error="Doctor account not found."), 404
    eligible, reason = _doctor_is_on_emergency_duty(doctor)
    if not eligible:
        admin_db.session.query(DoctorLiveLocation).filter_by(
            doctor_id=doctor.id
        ).delete(synchronize_session=False)
        admin_db.session.commit()
        return jsonify(error=reason, eligible=False), 409
    try:
        latitude = float(data.get("latitude"))
        longitude = float(data.get("longitude"))
        accuracy = float(data.get("accuracy_meters"))
    except (TypeError, ValueError):
        return jsonify(error="Coordinates and GPS accuracy are required."), 400
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not (-90 <= latitude <= 90 and -180 <= longitude <= 180)
    ):
        return jsonify(error="Coordinates are out of range."), 400
    if accuracy is not None and (
        not math.isfinite(accuracy)
        or accuracy <= 0
        or accuracy > EMERGENCY_MAX_LOCATION_ACCURACY_METERS
    ):
        return jsonify(
            error=(
                "GPS accuracy must be positive and within "
                f"{EMERGENCY_MAX_LOCATION_ACCURACY_METERS} metres."
            )
        ), 400

    updated_at = utcnow_naive()
    # A doctor may have the dashboard open in multiple tabs. Atomic upsert
    # prevents a concurrent first fix from racing on the doctor_id primary key.
    statement = pg_insert(DoctorLiveLocation).values(
        doctor_id=doctor.id,
        latitude=latitude,
        longitude=longitude,
        accuracy_meters=accuracy,
        updated_at=updated_at,
    )
    statement = statement.on_conflict_do_update(
        index_elements=[DoctorLiveLocation.doctor_id],
        set_={
            "latitude": statement.excluded.latitude,
            "longitude": statement.excluded.longitude,
            "accuracy_meters": statement.excluded.accuracy_meters,
            "updated_at": statement.excluded.updated_at,
        },
    )
    admin_db.session.execute(statement)
    admin_db.session.commit()
    return jsonify(
        ok=True,
        updated_at=local_datetime(updated_at),
        stale_after_seconds=EMERGENCY_LOCATION_STALE_SECONDS,
    )


@app.route("/doctor/emergency-duty/stop", methods=["POST"])
@doctor_login_required
def doctor_stop_emergency_duty():
    if not _valid_review_csrf_token(request.form.get("csrf_token", "")):
        abort(400)
    doctor = admin_db.session.get(Doctor, session["doctor_id"])
    if not doctor:
        return jsonify(error="Doctor account not found."), 404
    doctor.emergency_duty_opt_in = False
    _end_doctor_emergency_duty(
        doctor.id,
        "Doctor went off duty; active case handed to emergency coordination.",
        actor_type="doctor",
    )
    admin_db.session.commit()
    return jsonify(ok=True, status="off_duty")


# ── Doctor Edit Profile ────────────────────────────────────────────────────────

@app.route("/doctor/profile/edit", methods=["GET", "POST"])
@doctor_login_required
def doctor_edit_profile():
    doctor = admin_db.session.get(Doctor, session["doctor_id"])
    if not doctor:
        return redirect(url_for("doctor_login"))

    if request.method == "POST":
        if not _valid_review_csrf_token(request.form.get("csrf_token", "")):
            abort(400)
        doctor.full_name = request.form.get("full_name", doctor.full_name).strip()
        new_qual = ", ".join(request.form.getlist("qualification_multi"))
        if new_qual:
            doctor.qualification = new_qual
        else:
            q = request.form.get("qualification", "").strip()
            if q:
                doctor.qualification = q
        new_spec = ", ".join(request.form.getlist("specialization_multi"))
        if new_spec:
            doctor.specialization = new_spec
        else:
            s = request.form.get("specialization", "").strip()
            if s:
                doctor.specialization = s
        doctor.hospital_name = request.form.get("hospital_name", doctor.hospital_name).strip()
        doctor.state = request.form.get("state", doctor.state).strip()
        doctor.district = request.form.get("district", doctor.district).strip()
        doctor.city = request.form.get("city", doctor.city).strip()
        doctor.address = request.form.get("address", doctor.address).strip()
        doctor.phone = request.form.get("phone", doctor.phone).strip()
        exp = request.form.get("experience_years", "").strip()
        doctor.experience_years = int(exp) if exp.isdigit() else doctor.experience_years
        fee = request.form.get("consultation_fee", "").strip()
        try:
            doctor.consultation_fee = float(fee) if fee else doctor.consultation_fee
        except ValueError:
            pass
        new_days = request.form.get("available_days", "").strip()
        if "available_days" in request.form:
            doctor.available_days = new_days
        avail_from = request.form.get("available_from", "").strip()
        avail_to = request.form.get("available_to", "").strip()
        if avail_from and avail_to:
            doctor.available_time = f"{avail_from}-{avail_to}"
        elif "available_from" in request.form and "available_to" in request.form:
            doctor.available_time = ""
        else:
            avail_time = request.form.get("available_time", "").strip()
            if avail_time:
                doctor.available_time = avail_time

        previous_duty_opt_in = bool(doctor.emergency_duty_opt_in)
        wants_emergency_duty = request.form.get("emergency_duty_opt_in") == "yes"
        wants_phone_sharing = request.form.get("emergency_phone_share") == "yes"
        if wants_emergency_duty and not _doctor_schedule_is_configured(doctor):
            admin_db.session.rollback()
            flash(
                "To enable emergency duty, save at least one working day and valid working hours.",
                "danger",
            )
            return redirect(url_for("doctor_edit_profile"))
        doctor.emergency_duty_opt_in = wants_emergency_duty
        if wants_emergency_duty:
            doctor.emergency_duty_consent_at = utcnow_naive()
        doctor.emergency_phone_share = wants_phone_sharing
        if wants_phone_sharing:
            doctor.emergency_phone_share_consent_at = utcnow_naive()
        if previous_duty_opt_in and not wants_emergency_duty:
            _end_doctor_emergency_duty(
                doctor.id,
                "Doctor withdrew emergency-duty consent.",
                actor_type="doctor",
            )

        regulatory_fields = {
            "national_regulatory_authority": 160,
            "state_or_ut": 100,
            "state_registration_council": 180,
            "professional_registration_number": 150,
        }
        regulatory_updates = {}
        for field, max_length in regulatory_fields.items():
            if field in request.form:
                value = request.form.get(field, "").strip()
                if len(value) > max_length or "\x00" in value:
                    flash("Please check the professional registration information.", "danger")
                    return redirect(url_for("doctor_edit_profile"))
                regulatory_updates[field] = value
        if regulatory_updates:
            effective_updates = {
                field: value or getattr(doctor, field)
                for field, value in regulatory_updates.items()
            }
            changed_registration = any(
                getattr(doctor, field) != value
                for field, value in effective_updates.items()
            )
            for field, value in effective_updates.items():
                setattr(doctor, field, value)
            doctor.professional_registration_number = (
                doctor.professional_registration_number or doctor.registration_number
            )
            doctor.registration_number = doctor.professional_registration_number
            if changed_registration:
                doctor.regulatory_verification_status = "Pending Verification"

        raw_lat = request.form.get(
            "service_latitude", request.form.get("emergency_latitude", "")
        ).strip()
        raw_lon = request.form.get(
            "service_longitude", request.form.get("emergency_longitude", "")
        ).strip()
        if raw_lat or raw_lon:
            try:
                emergency_lat, emergency_lon = float(raw_lat), float(raw_lon)
            except ValueError:
                flash("Enter both clinic location coordinates in decimal degrees.", "danger")
                return redirect(url_for("doctor_edit_profile"))
            if not (-90 <= emergency_lat <= 90 and -180 <= emergency_lon <= 180):
                flash("Enter valid clinic location coordinates.", "danger")
                return redirect(url_for("doctor_edit_profile"))
            doctor.emergency_latitude = emergency_lat
            doctor.emergency_longitude = emergency_lon
        # Regenerate auto slots if availability changed
        generate_auto_slots(doctor)

        # Profile photo update
        if "profile_photo" in request.files:
            file = request.files["profile_photo"]
            if file and file.filename and allowed_file(file.filename):
                fname = secure_filename(f"{doctor.registration_number}_{file.filename}")
                save_path = os.path.join(app.config["UPLOAD_FOLDER"], fname)
                file.save(save_path)
                doctor.profile_photo = f"uploads/doctors/{fname}"

        # Password change
        new_pw = request.form.get("new_password", "").strip()
        if new_pw:
            if len(new_pw) < 6:
                flash("New password must be at least 6 characters.", "danger")
                return redirect(url_for("doctor_edit_profile"))
            doctor.password_hash = _bcrypt.hashpw(new_pw.encode(), _bcrypt.gensalt()).decode()

        admin_db.session.commit()
        session["doctor_name"] = doctor.full_name
        flash("Profile updated successfully.", "success")
        return redirect(url_for("doctor_dashboard"))

    return render_template(
        "doctor_edit_profile.html",
        doctor=doctor,
        regulatory_authority_options=NATIONAL_REGULATORY_AUTHORITY_OPTIONS,
        state_or_ut_options=STATE_OR_UT_OPTIONS,
        csrf_token=_review_csrf_token(),
    )


# ── Doctor Update Appointment Status ──────────────────────────────────────────

@app.route("/doctor/appointment/<int:appt_id>/status", methods=["POST"])
@doctor_login_required
def doctor_update_appointment_status(appt_id):
    appt = admin_db.session.get(Appointment, appt_id)
    if not appt or appt.doctor_id != session["doctor_id"]:
        flash("Appointment not found.", "danger")
        return redirect(url_for("doctor_dashboard"))

    status = request.form.get("status", "").strip()
    allowed = ("Pending", "Accepted", "Rejected", "Completed", "Cancelled",
               "Cancelled by Doctor")
    if status in allowed:
        old_status = appt.status

        if status == "Accepted" and old_status != "Accepted":
            appt.status = status
            appt.accepted_at = datetime.utcnow()
            appt.payment_status = "Pending"
            add_notification(
                "patient", appt.patient_id,
                f"Your appointment with Dr. {appt.doctor.full_name} on "
                f"{appt.appointment_date.strftime('%d %b %Y')} at {appt.appointment_time} "
                f"has been accepted. Please complete 50% advance payment within 3 hours.",
                appointment_id=appt.id, notif_type="accepted"
            )
            add_notification(
                "doctor", appt.doctor_id,
                f"You accepted the appointment with {appt.patient_name} on "
                f"{appt.appointment_date.strftime('%d %b %Y')} at {appt.appointment_time}.",
                appointment_id=appt.id, notif_type="accepted"
            )
        elif status == "Rejected":
            appt.status = status
            add_notification(
                "patient", appt.patient_id,
                f"Your appointment request with Dr. {appt.doctor.full_name} on "
                f"{appt.appointment_date.strftime('%d %b %Y')} has been rejected.",
                appointment_id=appt.id, notif_type="rejected"
            )
        elif status == "Completed":
            appt.status = status
            if old_status != "Completed":
                appt.completed_at = utcnow_naive()
                add_notification(
                    "patient", appt.patient_id,
                    f"Your appointment with Dr. {appt.doctor.full_name} on "
                    f"{appt.appointment_date.strftime('%d %b %Y')} has been marked as completed.",
                    appointment_id=appt.id, notif_type="completed"
                )
        elif status == "Cancelled by Doctor":
            appt.status = "Cancelled by Doctor"
            appt.cancelled_by = "doctor"
            appt.cancelled_at = datetime.utcnow()
            appt.cancellation_reason = request.form.get("cancellation_reason", "").strip() or "Cancelled by doctor."
            # If advance already paid → mark payment as Refund Pending (demo)
            if appt.payment_completed:
                appt.payment_status = "Refund Pending"
                add_notification(
                    "patient", appt.patient_id,
                    f"Your appointment with Dr. {appt.doctor.full_name} on "
                    f"{appt.appointment_date.strftime('%d %b %Y')} at {appt.appointment_time} "
                    f"has been cancelled by the doctor. Your advance payment refund is pending (Demo Mode).",
                    appointment_id=appt.id, notif_type="cancelled"
                )
            else:
                add_notification(
                    "patient", appt.patient_id,
                    f"Your appointment with Dr. {appt.doctor.full_name} on "
                    f"{appt.appointment_date.strftime('%d %b %Y')} at {appt.appointment_time} "
                    f"has been cancelled by the doctor.",
                    appointment_id=appt.id, notif_type="cancelled"
                )
        else:
            appt.status = status

        admin_db.session.commit()
        flash(f"Appointment status updated to {status}.", "success")
    return redirect(url_for("doctor_dashboard"))


# ── Doctor Update Meeting Link ─────────────────────────────────────────────────

@app.route("/doctor/appointment/<int:appt_id>/meeting-link", methods=["POST"])
@doctor_login_required
def doctor_update_meeting_link(appt_id):
    appt = admin_db.session.get(Appointment, appt_id)
    if not appt or appt.doctor_id != session["doctor_id"]:
        flash("Appointment not found.", "danger")
        return redirect(url_for("doctor_dashboard"))

    link = request.form.get("meeting_link", "").strip()
    appt.meeting_link = link
    admin_db.session.commit()
    flash("Meeting link updated.", "success")
    return redirect(url_for("doctor_dashboard"))


# ── Patient: Find Doctors ──────────────────────────────────────────────────────

@app.route("/find-doctors")
@login_required
def find_doctors():
    state = request.args.get("state", "").strip()
    district = request.args.get("district", "").strip()
    city = request.args.get("city", "").strip()
    hospital = request.args.get("hospital", "").strip()
    specialization = request.args.get("specialization", "").strip()

    query = admin_db.session.query(Doctor).filter_by(status="approved")

    if state:
        query = query.filter(Doctor.state.ilike(f"%{state}%"))
    if district:
        query = query.filter(Doctor.district.ilike(f"%{district}%"))
    if city:
        query = query.filter(Doctor.city.ilike(f"%{city}%"))
    if hospital:
        query = query.filter(Doctor.hospital_name.ilike(f"%{hospital}%"))
    if specialization:
        query = query.filter(Doctor.specialization.ilike(f"%{specialization}%"))

    doctors = query.order_by(Doctor.full_name).all()
    doctor_metrics = _doctor_metrics([doctor.id for doctor in doctors])

    # Distinct values for filter dropdowns
    all_approved = admin_db.session.query(Doctor).filter_by(status="approved").all()
    states = sorted(set(d.state for d in all_approved if d.state))
    specializations = sorted(set(d.specialization for d in all_approved if d.specialization))

    return render_template(
        "find_doctors.html",
        doctors=doctors,
        states=states,
        specializations=specializations,
        doctor_metrics=doctor_metrics,
        filters=dict(state=state, district=district, city=city, hospital=hospital, specialization=specialization),
    )


# ── Patient: Doctor Detail ─────────────────────────────────────────────────────

@app.route("/doctors/<int:doctor_id>")
@login_required
def doctor_detail(doctor_id):
    doctor = admin_db.session.get(Doctor, doctor_id)
    if not doctor or doctor.status != "approved":
        flash("Doctor not found.", "danger")
        return redirect(url_for("find_doctors"))
    metrics = _doctor_metrics([doctor.id])[doctor.id]
    reviews = admin_db.session.query(DoctorReview).filter_by(
        doctor_id=doctor.id, status="published"
    ).order_by(DoctorReview.created_at.desc()).limit(10).all()
    return render_template(
        "doctor_detail.html",
        doctor=doctor,
        metrics=metrics,
        reviews=reviews,
        csrf_token=_review_csrf_token(),
    )


@app.route("/visited-doctors")
@login_required
def visited_doctors():
    completed_appointments = admin_db.session.query(Appointment).filter_by(
        patient_id=session["user_id"], status="Completed"
    ).order_by(
        Appointment.completed_at.desc().nullslast(),
        Appointment.appointment_date.desc(),
        Appointment.id.desc(),
    ).all()
    visited = {}
    for appointment in completed_appointments:
        visited.setdefault(
            appointment.doctor_id,
            {
                "doctor": appointment.doctor,
                "last_visited": appointment.completed_at,
                "last_appointment_date": appointment.appointment_date,
            },
        )

    doctor_ids = list(visited)
    existing_reviews = {}
    if doctor_ids:
        existing_reviews = {
            review.doctor_id: review
            for review in admin_db.session.query(DoctorReview).filter(
                DoctorReview.user_id == session["user_id"],
                DoctorReview.doctor_id.in_(doctor_ids),
            ).all()
        }
    eligible_doctors = [
        {
            **details,
            "review": existing_reviews.get(doctor_id),
        }
        for doctor_id, details in visited.items()
    ]
    my_reviews = admin_db.session.query(DoctorReview).filter_by(
        user_id=session["user_id"]
    ).order_by(DoctorReview.updated_at.desc()).all()
    return render_template(
        "visited_doctors.html",
        eligible_doctors=eligible_doctors,
        my_reviews=my_reviews,
        csrf_token=_review_csrf_token(),
    )


def _validate_review_form():
    try:
        rating = int(request.form.get("rating", ""))
    except (TypeError, ValueError):
        return None, None, "Choose a rating from 1 to 5 stars."
    if rating < 1 or rating > 5:
        return None, None, "Choose a rating from 1 to 5 stars."
    review_text = request.form.get("review_text", "").strip()
    review_text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", review_text)
    if len(review_text) > 2000:
        return None, None, "Reviews must be 2,000 characters or fewer."
    return rating, review_text, None


@app.route("/doctor-reviews/submit", methods=["POST"])
@login_required
def submit_doctor_review():
    if not _valid_review_csrf_token(request.form.get("csrf_token", "")):
        abort(400)
    try:
        doctor_id = int(request.form.get("doctor_id", ""))
    except (TypeError, ValueError):
        abort(400)

    doctor = admin_db.session.get(Doctor, doctor_id)
    if not doctor or not _user_has_completed_visit(session["user_id"], doctor_id):
        abort(403)
    rating, review_text, error = _validate_review_form()
    if error:
        flash(error, "danger")
        return redirect(url_for("visited_doctors"))

    review = admin_db.session.query(DoctorReview).filter_by(
        user_id=session["user_id"], doctor_id=doctor_id
    ).first()
    is_update = review is not None
    if review is None:
        review = DoctorReview(
            user_id=session["user_id"],
            doctor_id=doctor_id,
            rating=rating,
            review_text=review_text,
            status="published",
        )
        admin_db.session.add(review)
    else:
        review.rating = rating
        review.review_text = review_text
        if review.status != "hidden":
            review.status = "published"
    try:
        admin_db.session.commit()
    except IntegrityError:
        admin_db.session.rollback()
        # A concurrent submission may have created the unique user/doctor row.
        review = admin_db.session.query(DoctorReview).filter_by(
            user_id=session["user_id"], doctor_id=doctor_id
        ).first()
        if review is None:
            raise
        review.rating = rating
        review.review_text = review_text
        if review.status != "hidden":
            review.status = "published"
        admin_db.session.commit()
        is_update = True
    flash(
        "Your review was updated and is visible on the doctor's profile."
        if is_update else "Your review is now visible on the doctor's profile.",
        "success",
    )
    return redirect(url_for("visited_doctors"))


@app.route("/doctor-reviews/<int:review_id>/edit", methods=["GET", "POST"])
@login_required
def edit_doctor_review(review_id):
    review = admin_db.session.query(DoctorReview).filter_by(
        id=review_id, user_id=session["user_id"]
    ).first_or_404()
    if request.method == "POST":
        if not _valid_review_csrf_token(request.form.get("csrf_token", "")):
            abort(400)
        rating, review_text, error = _validate_review_form()
        if error:
            flash(error, "danger")
            return redirect(url_for("edit_doctor_review", review_id=review.id))
        review.rating = rating
        review.review_text = review_text
        if review.status != "hidden":
            review.status = "published"
        admin_db.session.commit()
        flash("Your review was updated.", "success")
        return redirect(url_for("visited_doctors"))
    return render_template(
        "edit_doctor_review.html",
        review=review,
        csrf_token=_review_csrf_token(),
    )


@app.route("/doctor-reviews/<int:review_id>/delete", methods=["POST"])
@login_required
def delete_doctor_review(review_id):
    if not _valid_review_csrf_token(request.form.get("csrf_token", "")):
        abort(400)
    review = admin_db.session.query(DoctorReview).filter_by(
        id=review_id, user_id=session["user_id"]
    ).first_or_404()
    admin_db.session.delete(review)
    admin_db.session.commit()
    flash("Your review was deleted.", "success")
    return redirect(url_for("visited_doctors"))


@app.route("/doctor-reviews/<int:review_id>/report", methods=["POST"])
@login_required
def report_doctor_review(review_id):
    if not _valid_review_csrf_token(request.form.get("csrf_token", "")):
        abort(400)
    review = admin_db.session.get(DoctorReview, review_id)
    if not review or review.status != "published":
        abort(404)
    reason = request.form.get("reason", "").strip()
    reason = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", reason)
    if not reason or len(reason) > 500:
        flash("Please provide a short reason (500 characters or fewer).", "danger")
        return redirect(url_for("doctor_detail", doctor_id=review.doctor_id))
    report = DoctorReviewReport(
        review_id=review.id,
        reporter_user_id=session["user_id"],
        reason=reason,
    )
    admin_db.session.add(report)
    try:
        admin_db.session.commit()
        flash("Your report was sent to the administrator for review.", "success")
    except IntegrityError:
        admin_db.session.rollback()
        flash("You have already reported this review.", "info")
    return redirect(url_for("doctor_detail", doctor_id=review.doctor_id))


# ── Patient: Book Appointment ──────────────────────────────────────────────────

@app.route("/doctors/<int:doctor_id>/book", methods=["GET", "POST"])
@login_required
def book_appointment(doctor_id):
    doctor = admin_db.session.get(Doctor, doctor_id)
    if not doctor or doctor.status != "approved":
        flash("Doctor not found.", "danger")
        return redirect(url_for("find_doctors"))

    if request.method == "POST":
        appt_date_str = request.form.get("appointment_date", "").strip()
        appt_time = request.form.get("appointment_time", "").strip()
        consultation_type = request.form.get("consultation_type", "In-Person").strip()
        notes = request.form.get("notes", "").strip()
        reason_for_visit = request.form.get("reason_for_visit", "").strip()

        if not appt_date_str or not appt_time:
            flash("Appointment date and time are required.", "danger")
            return redirect(url_for("book_appointment", doctor_id=doctor_id))

        try:
            appt_date = datetime.strptime(appt_date_str, "%Y-%m-%d").date()
        except ValueError:
            flash("Invalid date format.", "danger")
            return redirect(url_for("book_appointment", doctor_id=doctor_id))

        if appt_date < datetime.utcnow().date():
            flash("Appointment date cannot be in the past.", "danger")
            return redirect(url_for("book_appointment", doctor_id=doctor_id))

        # ── Slot validation ───────────────────────────────────────────────────
        patient_username = session.get("username")
        available_slots = get_slots_for_date(doctor_id, appt_date, patient_username)

        if available_slots:
            # Check the chosen time exists and is not booked/disabled
            slot_match = next((s for s in available_slots if s["time"] == appt_time), None)
            if not slot_match:
                flash("This appointment slot is not available.", "danger")
                return render_template("book_appointment.html", doctor=doctor,
                    booked_slots=[s["time"] for s in available_slots if s["state"]=="booked"],
                    slots=available_slots, selected_date=appt_date_str)
            if slot_match["state"] in ("booked", "disabled"):
                flash("This appointment slot is not available.", "danger")
                return render_template("book_appointment.html", doctor=doctor,
                    booked_slots=[s["time"] for s in available_slots if s["state"]=="booked"],
                    slots=available_slots, selected_date=appt_date_str)
            if slot_match["is_private"] and slot_match["assigned_username"] != patient_username:
                flash("This appointment slot is not available.", "danger")
                return render_template("book_appointment.html", doctor=doctor,
                    booked_slots=[], slots=available_slots, selected_date=appt_date_str)

        # ── Double-booking prevention ─────────────────────────────────────────
        conflict = admin_db.session.query(Appointment).filter_by(
            doctor_id=doctor_id,
            appointment_date=appt_date,
            appointment_time=appt_time,
        ).filter(
            Appointment.status.notin_(["Rejected", "Cancelled"])
        ).first()
        if conflict:
            flash(f"The time slot {appt_time} on {appt_date.strftime('%d %b %Y')} is already booked. Please choose another slot.", "danger")
            slots = get_slots_for_date(doctor_id, appt_date, patient_username)
            booked_slots = [s["time"] for s in slots if s["state"] == "booked"]
            return render_template("book_appointment.html", doctor=doctor,
                booked_slots=booked_slots, slots=slots, selected_date=appt_date_str)

        # ── Log booking attempt ───────────────────────────────────────────────
        app.logger.info(
            "[BOOKING] patient_id=%s doctor_id=%s date=%s time=%s",
            session.get("user_id"), doctor_id, appt_date_str, appt_time,
        )

        try:
            appt = Appointment(
                patient_id=session["user_id"],
                patient_name=session["username"],
                patient_email=session.get("email", ""),
                doctor_id=doctor_id,
                appointment_date=appt_date,
                appointment_time=appt_time,
                consultation_type=consultation_type,
                notes=notes,
                reason_for_visit=reason_for_visit or None,
                status="Pending",
                payment_status="Pending",
                payment_completed=False,
            )
            admin_db.session.add(appt)
            admin_db.session.flush()   # get appt.id for notifications

            # Notify patient
            add_notification(
                "patient", session["user_id"],
                f"Your appointment with Dr. {doctor.full_name} on "
                f"{appt_date.strftime('%d %b %Y')} at {appt_time} has been submitted. "
                f"Pending doctor approval.",
                appointment_id=appt.id, notif_type="submitted"
            )
            # Notify doctor
            add_notification(
                "doctor", doctor_id,
                f"New appointment request from {session['username']} for "
                f"{appt_date.strftime('%d %b %Y')} at {appt_time}.",
                appointment_id=appt.id, notif_type="new_appointment"
            )
            admin_db.session.commit()
            app.logger.info("[BOOKING] SUCCESS appointment_id=%s", appt.id)

        except Exception as db_err:
            admin_db.session.rollback()
            app.logger.error("[BOOKING] DB error for patient=%s doctor=%s: %s",
                             session.get("user_id"), doctor_id, db_err, exc_info=True)
            flash("Failed to book the appointment due to a server error. Please try again.", "danger")
            slots = get_slots_for_date(doctor_id, appt_date, patient_username)
            return render_template("book_appointment.html", doctor=doctor,
                booked_slots=[s["time"] for s in slots if s["state"] == "booked"],
                slots=slots, selected_date=appt_date_str)

        return render_template(
            "booking_success.html",
            doctor=doctor,
            appt_date=appt_date,
            appt_time=appt_time,
            consultation_type=consultation_type,
        )

    # Pass initial slots for today's date if doctor has slots configured
    initial_slots = []
    return render_template("book_appointment.html", doctor=doctor, booked_slots=[], slots=initial_slots, selected_date="")


# ── Patient: My Appointments ───────────────────────────────────────────────────

@app.route("/my-appointments")
@login_required
def my_appointments():
    check_appointment_expiry()
    appointments = (
        admin_db.session.query(Appointment)
        .filter_by(patient_id=session["user_id"])
        .order_by(Appointment.appointment_date.desc())
        .all()
    )
    unread_count = admin_db.session.query(Notification).filter_by(
        recipient_type="patient", recipient_id=session["user_id"], is_read=False
    ).count()
    return render_template("my_appointments.html", appointments=appointments, unread_count=unread_count)


# ── Patient: Cancel Appointment ────────────────────────────────────────────────

@app.route("/appointment/<int:appt_id>/cancel", methods=["POST"])
@login_required
def patient_cancel_appointment(appt_id):
    appt = admin_db.session.get(Appointment, appt_id)
    if not appt or appt.patient_id != session["user_id"]:
        flash("Appointment not found.", "danger")
        return redirect(url_for("my_appointments"))

    # Security: block cancellation if advance payment already completed
    if appt.payment_completed or appt.payment_status == "Completed":
        flash(
            "This appointment cannot be cancelled because the advance payment has already been "
            "completed. Please contact the doctor or administrator if you need assistance.",
            "danger"
        )
        return redirect(url_for("my_appointments"))

    # Also block if already in a terminal state
    terminal = {"Cancelled by Patient", "Cancelled by Doctor", "Cancelled by Admin",
                "Payment Expired", "Completed", "Rejected"}
    if appt.status in terminal:
        flash("This appointment cannot be cancelled.", "warning")
        return redirect(url_for("my_appointments"))

    appt.status = "Cancelled by Patient"
    appt.cancelled_by = "patient"
    appt.cancelled_at = datetime.utcnow()
    appt.cancellation_reason = request.form.get("cancellation_reason", "").strip() or "Cancelled by patient."

    # Notify doctor
    add_notification(
        "doctor", appt.doctor_id,
        f"Appointment with {appt.patient_name} on "
        f"{appt.appointment_date.strftime('%d %b %Y')} at {appt.appointment_time} "
        f"has been cancelled by the patient.",
        appointment_id=appt.id, notif_type="cancelled"
    )
    # Notify patient (confirmation)
    add_notification(
        "patient", appt.patient_id,
        f"You have cancelled your appointment with Dr. {appt.doctor.full_name} on "
        f"{appt.appointment_date.strftime('%d %b %Y')} at {appt.appointment_time}.",
        appointment_id=appt.id, notif_type="cancelled"
    )
    admin_db.session.commit()
    flash("Your appointment has been cancelled successfully.", "success")
    return redirect(url_for("my_appointments"))


# ── Admin: Cancel Appointment ──────────────────────────────────────────────────

@app.route("/admin/appointment/<int:appt_id>/cancel", methods=["POST"])
@admin_panel_login_required
def admin_cancel_appointment(appt_id):
    appt = admin_db.session.get(Appointment, appt_id)
    if not appt:
        flash("Appointment not found.", "danger")
        return redirect(request.referrer or url_for("admin_doctors"))

    terminal = {"Cancelled by Patient", "Cancelled by Doctor", "Cancelled by Admin",
                "Payment Expired", "Completed", "Rejected"}
    if appt.status in terminal:
        flash("Appointment is already in a terminal state.", "warning")
        return redirect(request.referrer or url_for("admin_doctors"))

    reason = request.form.get("cancellation_reason", "").strip() or "Cancelled by administrator."
    appt.status = "Cancelled by Admin"
    appt.cancelled_by = "admin"
    appt.cancelled_at = datetime.utcnow()
    appt.cancellation_reason = reason

    # Notify patient
    add_notification(
        "patient", appt.patient_id,
        f"Your appointment with Dr. {appt.doctor.full_name} on "
        f"{appt.appointment_date.strftime('%d %b %Y')} at {appt.appointment_time} "
        f"has been cancelled by the administrator. Reason: {reason}",
        appointment_id=appt.id, notif_type="cancelled"
    )
    # Notify doctor
    add_notification(
        "doctor", appt.doctor_id,
        f"The appointment with {appt.patient_name} on "
        f"{appt.appointment_date.strftime('%d %b %Y')} at {appt.appointment_time} "
        f"has been cancelled by the administrator.",
        appointment_id=appt.id, notif_type="cancelled"
    )
    admin_db.session.commit()
    flash("Appointment cancelled successfully.", "success")
    return redirect(request.referrer or url_for("admin_doctors"))


# ── Admin: Doctor Management ───────────────────────────────────────────────────

@app.route("/admin/doctors")
@admin_panel_login_required
def admin_doctors():
    search = request.args.get("search", "").strip()
    specialization_filter = request.args.get("specialization", "").strip()
    city_filter = request.args.get("city", "").strip()
    state_filter = request.args.get("state", "").strip()
    hospital_filter = request.args.get("hospital", "").strip()
    status_filter = request.args.get("status", "").strip()

    query = admin_db.session.query(Doctor)

    if search:
        query = query.filter(
            (Doctor.full_name.ilike(f"%{search}%")) |
            (Doctor.email.ilike(f"%{search}%")) |
            (Doctor.profession.ilike(f"%{search}%")) |
            (Doctor.registration_number.ilike(f"%{search}%")) |
            (Doctor.professional_registration_number.ilike(f"%{search}%"))
        )
    if specialization_filter:
        query = query.filter(Doctor.specialization.ilike(f"%{specialization_filter}%"))
    if city_filter:
        query = query.filter(Doctor.city.ilike(f"%{city_filter}%"))
    if state_filter:
        query = query.filter(Doctor.state.ilike(f"%{state_filter}%"))
    if hospital_filter:
        query = query.filter(Doctor.hospital_name.ilike(f"%{hospital_filter}%"))
    if status_filter:
        query = query.filter(Doctor.status == status_filter)

    doctors = query.order_by(Doctor.created_at.desc()).all()

    all_doctors = admin_db.session.query(Doctor).all()
    specializations = sorted(set(d.specialization for d in all_doctors if d.specialization))
    cities = sorted(set(d.city for d in all_doctors if d.city))
    states = sorted(set(d.state for d in all_doctors if d.state))

    counts = {
        "total": len(all_doctors),
        "pending": sum(1 for d in all_doctors if d.status == "pending"),
        "approved": sum(1 for d in all_doctors if d.status == "approved"),
        "rejected": sum(1 for d in all_doctors if d.status == "rejected"),
    }

    return render_template(
        "admin/doctors.html",
        doctors=doctors,
        specializations=specializations,
        cities=cities,
        states=states,
        counts=counts,
        filters=dict(
            search=search, specialization=specialization_filter,
            city=city_filter, state=state_filter,
            hospital=hospital_filter, status=status_filter
        ),
    )


@app.route("/admin/doctors/<int:doctor_id>/approve", methods=["POST"])
@admin_panel_login_required
def admin_approve_doctor(doctor_id):
    doctor = admin_db.session.get(Doctor, doctor_id)
    if doctor:
        records = admin_db.session.query(DocumentVerification).filter_by(
            owner_type="doctor", owner_id=doctor.id
        ).all()
        if records and not all(record.final_status == "admin_approved" for record in records):
            flash("Review every document in AI Document Verification before approving this doctor.", "warning")
            return redirect(url_for("admin_ai_verification", owner_type="doctor", search=doctor.full_name))
        was_approved = doctor.status == "approved"
        doctor.status = "approved"
        doctor.verification_completed_at = doctor.verification_completed_at or datetime.utcnow()
        if doctor.email and not was_approved:
            _send_verification_decision_email("doctor", doctor, "approved")
        for record in records:
            record.email_sent = True
        admin_db.session.commit()
        flash(f"Dr. {doctor.full_name} has been approved.", "success")
    return redirect(url_for("admin_doctors"))


@app.route("/admin/doctors/<int:doctor_id>/reject", methods=["POST"])
@admin_panel_login_required
def admin_reject_doctor(doctor_id):
    doctor = admin_db.session.get(Doctor, doctor_id)
    if doctor:
        records = admin_db.session.query(DocumentVerification).filter_by(
            owner_type="doctor", owner_id=doctor.id
        ).all()
        note = request.form.get("reason", "").strip()
        if records:
            for record in records:
                _apply_verification_decision(record, "reject", note)
        else:
            was_rejected = doctor.status == "rejected"
            doctor.status = "rejected"
            doctor.ai_verification_note = note or None
            if doctor.email and not was_rejected:
                _send_verification_decision_email("doctor", doctor, "rejected", note)
        admin_db.session.commit()
        flash(f"Dr. {doctor.full_name} has been rejected.", "warning")
    return redirect(url_for("admin_doctors"))


@app.route("/admin/doctors/<int:doctor_id>/delete", methods=["POST"])
@admin_panel_login_required
def admin_delete_doctor(doctor_id):
    doctor = admin_db.session.get(Doctor, doctor_id)
    if doctor:
        admin_db.session.delete(doctor)
        admin_db.session.commit()
        flash("Doctor deleted successfully.", "success")
    return redirect(url_for("admin_doctors"))


@app.route("/admin/doctors/<int:doctor_id>/edit", methods=["GET", "POST"])
@admin_panel_login_required
def admin_edit_doctor(doctor_id):
    doctor = admin_db.session.get(Doctor, doctor_id)
    if not doctor:
        flash("Doctor not found.", "danger")
        return redirect(url_for("admin_doctors"))

    if request.method == "POST":
        doctor.full_name = request.form.get("full_name", doctor.full_name).strip()
        doctor.qualification = request.form.get("qualification", doctor.qualification).strip()
        doctor.specialization = request.form.get("specialization", doctor.specialization).strip()
        doctor.hospital_name = request.form.get("hospital_name", doctor.hospital_name).strip()
        doctor.state = request.form.get("state", doctor.state).strip()
        doctor.district = request.form.get("district", doctor.district).strip()
        doctor.city = request.form.get("city", doctor.city).strip()
        doctor.address = request.form.get("address", doctor.address).strip()
        doctor.phone = request.form.get("phone", doctor.phone).strip()
        doctor.email = request.form.get("email", doctor.email).strip()
        exp = request.form.get("experience_years", "").strip()
        doctor.experience_years = int(exp) if exp.isdigit() else doctor.experience_years
        fee = request.form.get("consultation_fee", "").strip()
        try:
            doctor.consultation_fee = float(fee) if fee else doctor.consultation_fee
        except ValueError:
            pass
        doctor.available_days = request.form.get("available_days", doctor.available_days).strip()
        doctor.available_time = request.form.get("available_time", doctor.available_time).strip()
        doctor.status = request.form.get("status", doctor.status)

        admin_db.session.commit()
        flash("Doctor information updated.", "success")
        return redirect(url_for("admin_doctors"))

    return render_template("admin/doctor_edit.html", doctor=doctor)


@app.route("/admin/doctors/<int:doctor_id>")
@admin_panel_login_required
def admin_doctor_detail(doctor_id):
    doctor = admin_db.session.get(Doctor, doctor_id)
    if not doctor:
        flash("Doctor not found.", "danger")
        return redirect(url_for("admin_doctors"))
    doc_verifications = {
        record.document_id: record
        for record in admin_db.session.query(DocumentVerification).filter_by(
            owner_type="doctor", owner_id=doctor.id
        ).all()
    }
    regulatory_audits = admin_db.session.query(
        DoctorRegulatoryVerificationAudit
    ).filter_by(doctor_id=doctor.id).order_by(
        DoctorRegulatoryVerificationAudit.created_at.desc()
    ).limit(20).all()
    return render_template(
        "admin/doctor_detail.html",
        doctor=doctor,
        doc_verifications=doc_verifications,
        regulatory_audits=regulatory_audits,
        csrf_token=_review_csrf_token(),
    )


@app.route("/admin/doctors/<int:doctor_id>/regulatory-status", methods=["POST"])
@admin_panel_login_required
def admin_update_doctor_regulatory_status(doctor_id):
    doctor = admin_db.session.get(Doctor, doctor_id)
    if not doctor:
        abort(404)
    if not _valid_review_csrf_token(request.form.get("csrf_token", "")):
        abort(400)
    new_status = request.form.get("status", "").strip()
    note = request.form.get("note", "").strip()
    if new_status not in ("Pending Verification", "Verified", "Rejected"):
        abort(400)
    if not note or len(note) > 500:
        flash("Add a short note explaining the regulatory verification decision.", "danger")
        return redirect(url_for("admin_doctor_detail", doctor_id=doctor.id))
    council_required = doctor.national_regulatory_authority != "Rehabilitation Council of India (RCI)"
    registration_details_complete = all((
            doctor.national_regulatory_authority,
            doctor.state_or_ut,
            doctor.professional_registration_number or doctor.registration_number,
        )) and (
            not council_required or bool(doctor.state_registration_council)
        )
    if new_status == "Verified" and not registration_details_complete:
        flash("Complete the separate regulatory fields before verifying this doctor.", "danger")
        return redirect(url_for("admin_doctor_detail", doctor_id=doctor.id))
    previous_status = doctor.regulatory_verification_status or "Pending Verification"
    if previous_status != new_status:
        doctor.regulatory_verification_status = new_status
        admin_db.session.add(DoctorRegulatoryVerificationAudit(
            doctor_id=doctor.id,
            admin_id=session["admin_id"],
            previous_status=previous_status,
            new_status=new_status,
            note=note,
        ))
        admin_db.session.commit()
    flash("Professional registration verification status saved.", "success")
    return redirect(url_for("admin_doctor_detail", doctor_id=doctor.id))


# ═══════════════════════════════════════════════════════════════════════════════
# DEMO PAYMENT SYSTEM
# ═══════════════════════════════════════════════════════════════════════════════

@app.route("/appointment/<int:appt_id>/pay", methods=["GET"])
@login_required
def payment_page(appt_id):
    check_appointment_expiry()
    appt = admin_db.session.get(Appointment, appt_id)
    if not appt or appt.patient_id != session["user_id"]:
        flash("Appointment not found.", "danger")
        return redirect(url_for("my_appointments"))
    if appt.status != "Accepted":
        flash("Payment is only available for accepted appointments.", "warning")
        return redirect(url_for("my_appointments"))
    if appt.payment_status == "Completed":
        flash("Payment already completed.", "info")
        return redirect(url_for("my_appointments"))

    advance_amount = round(float(appt.doctor.consultation_fee) * 0.5, 2)
    # Time remaining for payment (3 hours from acceptance)
    time_remaining = None
    if appt.accepted_at:
        deadline = appt.accepted_at + timedelta(hours=3)
        remaining = deadline - datetime.utcnow()
        if remaining.total_seconds() > 0:
            total_secs = int(remaining.total_seconds())
            time_remaining = {"hours": total_secs // 3600, "minutes": (total_secs % 3600) // 60, "seconds": total_secs % 60, "total_seconds": total_secs}
        else:
            flash("Payment deadline expired. Appointment has been cancelled.", "danger")
            return redirect(url_for("my_appointments"))

    return render_template("payment.html", appt=appt, advance_amount=advance_amount, time_remaining=time_remaining)


@app.route("/appointment/<int:appt_id>/process-payment", methods=["POST"])
@login_required
def process_payment(appt_id):
    appt = admin_db.session.get(Appointment, appt_id)
    if not appt or appt.patient_id != session["user_id"]:
        flash("Appointment not found.", "danger")
        return redirect(url_for("my_appointments"))
    if appt.status != "Accepted" or appt.payment_status == "Completed":
        flash("Payment not applicable.", "warning")
        return redirect(url_for("my_appointments"))

    entered_pin = request.form.get("demo_pin", "").strip()
    correct_pin = DemoPaymentSettings.get_pin()

    if entered_pin == correct_pin:
        appt.payment_status = "Completed"
        appt.payment_completed = True
        appt.status = "Confirmed"
        # Notify patient
        add_notification(
            "patient", appt.patient_id,
            f"Payment successful! Your appointment with Dr. {appt.doctor.full_name} on "
            f"{appt.appointment_date.strftime('%d %b %Y')} at {appt.appointment_time} is now Confirmed.",
            appointment_id=appt.id, notif_type="payment_done"
        )
        # Notify doctor
        add_notification(
            "doctor", appt.doctor_id,
            f"Advance payment received from {appt.patient_name} for appointment on "
            f"{appt.appointment_date.strftime('%d %b %Y')} at {appt.appointment_time}. Appointment confirmed.",
            appointment_id=appt.id, notif_type="payment_received"
        )
        admin_db.session.commit()
        flash("Payment successful! Your appointment is now Confirmed.", "success")
    else:
        flash("Incorrect PIN. Payment failed. This is a demo payment system — no real money is transferred.", "danger")

    return redirect(url_for("my_appointments"))


# ═══════════════════════════════════════════════════════════════════════════════
# NOTIFICATIONS
# ═══════════════════════════════════════════════════════════════════════════════

@app.route("/notifications")
@login_required
def patient_notifications():
    notifs = (
        admin_db.session.query(Notification)
        .filter_by(recipient_type="patient", recipient_id=session["user_id"])
        .order_by(Notification.created_at.desc())
        .limit(50)
        .all()
    )
    # Mark all as read
    admin_db.session.query(Notification).filter_by(
        recipient_type="patient", recipient_id=session["user_id"], is_read=False
    ).update({"is_read": True})
    admin_db.session.commit()
    return render_template("notifications.html", notifications=notifs)


@app.route("/doctor/notifications")
@doctor_login_required
def doctor_notifications():
    notifs = (
        admin_db.session.query(Notification)
        .filter_by(recipient_type="doctor", recipient_id=session["doctor_id"])
        .order_by(Notification.created_at.desc())
        .limit(50)
        .all()
    )
    # Mark all as read
    admin_db.session.query(Notification).filter_by(
        recipient_type="doctor", recipient_id=session["doctor_id"], is_read=False
    ).update({"is_read": True})
    admin_db.session.commit()
    return render_template("doctor_notifications.html", notifications=notifs)


@app.route("/doctor/emergency/<int:request_id>")
@doctor_login_required
def doctor_view_emergency(request_id):
    doctor_id = session["doctor_id"]
    emergency = admin_db.session.query(EmergencyRequest).filter(
        EmergencyRequest.id == request_id,
        EmergencyRequest.current_doctor_id == doctor_id,
        EmergencyRequest.status.in_(ACTIVE_EMERGENCY_STATUSES),
    ).first_or_404()
    attempt = admin_db.session.query(EmergencyNotificationAttempt).filter_by(
        emergency_request_id=emergency.id,
        doctor_id=doctor_id,
    ).order_by(EmergencyNotificationAttempt.attempt_number.desc()).first()
    if not attempt or attempt.status not in ("notified", "responded", "en_route", "arrived"):
        abort(404)
    admin_db.session.query(Notification).filter_by(
        recipient_type="doctor",
        recipient_id=doctor_id,
        emergency_request_id=emergency.id,
    ).update({"is_read": True})
    events = admin_db.session.query(EmergencyRequestEvent).filter_by(
        emergency_request_id=emergency.id
    ).order_by(EmergencyRequestEvent.created_at.asc()).all()
    admin_db.session.commit()
    return render_template(
        "doctor_emergency_request.html",
        emergency=emergency,
        attempt=attempt,
        events=events,
        csrf_token=_review_csrf_token(),
        tracking_url=url_for("doctor_emergency_tracking", request_id=request_id),
    )


@app.route("/doctor/emergency/<int:request_id>/map")
@doctor_login_required
def doctor_emergency_map(request_id):
    emergency = admin_db.session.query(EmergencyRequest).filter(
        EmergencyRequest.id == request_id,
        EmergencyRequest.current_doctor_id == session["doctor_id"],
        EmergencyRequest.status.in_(ACTIVE_EMERGENCY_STATUSES),
    ).first_or_404()
    return render_template(
        "doctor_emergency_map.html",
        emergency=emergency,
        tracking_url=url_for("doctor_emergency_tracking", request_id=request_id),
        emergency_url=url_for("doctor_view_emergency", request_id=request_id),
    )


@app.route("/doctor/emergency/<int:request_id>/tracking")
@doctor_login_required
def doctor_emergency_tracking(request_id):
    doctor_id = session["doctor_id"]
    emergency = admin_db.session.query(EmergencyRequest).filter(
        EmergencyRequest.id == request_id,
        EmergencyRequest.current_doctor_id == doctor_id,
        EmergencyRequest.status.in_(ACTIVE_EMERGENCY_STATUSES),
    ).first()
    if not emergency:
        return jsonify(error="This emergency case is no longer assigned to you."), 404
    attempt = admin_db.session.query(EmergencyNotificationAttempt).filter_by(
        emergency_request_id=emergency.id,
        doctor_id=doctor_id,
    ).order_by(EmergencyNotificationAttempt.attempt_number.desc()).first()
    if not attempt or attempt.status not in ("notified", "responded", "en_route", "arrived"):
        return jsonify(error="This emergency case is no longer assigned to you."), 404

    doctor = admin_db.session.get(Doctor, doctor_id)
    tracking = _emergency_patient_tracking(emergency)
    return jsonify(
        status=emergency.status,
        message=_emergency_status_message(emergency.status, emergency),
        patient_name="Redacted" if emergency.patient_data_redacted_at else emergency.patient_name,
        patient_mobile=None if emergency.patient_data_redacted_at else emergency.patient_mobile,
        patient_location=tracking["patient_location"],
        patient_location_stale=tracking["patient_location_stale"],
        patient_data_redacted=tracking["patient_data_redacted"],
        doctor_location=tracking["doctor_location"],
        doctor_location_stale=tracking["location_stale"],
        doctor={
            "full_name": doctor.full_name,
            "hospital": (doctor.hospital_name or "").strip() or None,
            "phone": (doctor.phone or "").strip() or None,
        } if doctor else None,
    )


@app.route("/doctor/emergency/<int:request_id>/status", methods=["POST"])
@doctor_login_required
def doctor_update_emergency_status(request_id):
    doctor_id = session["doctor_id"]
    emergency = admin_db.session.query(EmergencyRequest).filter(
        EmergencyRequest.id == request_id,
        EmergencyRequest.current_doctor_id == doctor_id,
        EmergencyRequest.status.in_(ACTIVE_EMERGENCY_STATUSES),
    ).with_for_update().first_or_404()
    attempt = admin_db.session.query(EmergencyNotificationAttempt).filter_by(
        emergency_request_id=emergency.id,
        doctor_id=doctor_id,
    ).order_by(EmergencyNotificationAttempt.attempt_number.desc()).first()
    if not attempt or attempt.status not in ("notified", "responded", "en_route", "arrived"):
        abort(404)
    if not _valid_review_csrf_token(request.form.get("csrf_token", "")):
        abort(400)

    action = request.form.get("action", "")
    now = utcnow_naive()
    if action == "acknowledge" and emergency.status == "notified":
        on_duty, _reason = _doctor_is_on_emergency_duty(
            admin_db.session.get(Doctor, doctor_id)
        )
        if not on_duty:
            _end_doctor_emergency_duty(
                doctor_id,
                "Assigned doctor went off duty before acknowledging.",
                actor_type="doctor",
            )
            admin_db.session.commit()
            return redirect(url_for("doctor_notifications"))
        attempt.status = "responded"
        attempt.responded_at = now
        emergency.status = "responded"
        emergency.responded_at = now
        emergency.updated_at = now
        _record_emergency_event(
            emergency, "responded", "Doctor acknowledged the emergency request.",
            actor_type="doctor", actor_id=doctor_id,
        )
    elif action == "en_route" and emergency.status == "responded":
        attempt.status = "en_route"
        emergency.status = "en_route"
        emergency.updated_at = now
        _record_emergency_event(
            emergency, "en_route", "Doctor reported being en route.",
            actor_type="doctor", actor_id=doctor_id,
        )
    elif action == "arrived" and emergency.status in ("responded", "en_route"):
        attempt.status = "arrived"
        emergency.status = "arrived"
        emergency.updated_at = now
        _record_emergency_event(
            emergency, "arrived", "Doctor reported arrival; Medicare does not verify physical attendance.",
            actor_type="doctor", actor_id=doctor_id,
        )
    elif action == "handover":
        _handoff_emergency_request(
            emergency,
            "Assigned doctor handed the case to emergency coordination.",
            actor_type="doctor",
            actor_id=doctor_id,
        )
    elif action == "close" and emergency.status in ("responded", "en_route", "arrived"):
        attempt.status = "closed"
        emergency.status = "closed"
        emergency.closed_at = now
        emergency.updated_at = now
        _record_emergency_event(
            emergency, "closed", "Request closed by the assigned doctor.",
            actor_type="doctor", actor_id=doctor_id,
        )
    else:
        abort(400)
    admin_db.session.commit()
    return redirect(url_for("doctor_view_emergency", request_id=request_id))


# ── AJAX: slots for a date (for booking page cards) ──────────────────────────

@app.route("/doctors/<int:doctor_id>/booked-slots")
@login_required
def get_booked_slots(doctor_id):
    date_str = request.args.get("date", "")
    try:
        appt_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"booked": [], "slots": []})
    patient_username = session.get("username")
    slots = get_slots_for_date(doctor_id, appt_date, patient_username)
    booked = [s["time"] for s in slots if s["state"] == "booked"]
    return jsonify({"booked": booked, "slots": slots})


# ── Doctor: Manage Slots ──────────────────────────────────────────────────────

@app.route("/doctor/slots", methods=["GET", "POST"])
@doctor_login_required
def doctor_manage_slots():
    doctor = admin_db.session.get(Doctor, session["doctor_id"])
    if not doctor:
        return redirect(url_for("doctor_login"))

    if request.method == "POST":
        action = request.form.get("action", "create")

        if action == "create":
            slot_date_str = request.form.get("slot_date", "").strip()
            day_of_week = request.form.get("day_of_week", "").strip()
            from_time = request.form.get("slot_from", "").strip()
            to_time = request.form.get("slot_to", "").strip()
            single_time = request.form.get("slot_time_single", "").strip()
            is_private = request.form.get("is_private") == "1"
            assigned_username = request.form.get("assigned_username", "").strip()

            # Validate availability bounds
            avail_from = avail_to = None
            if doctor.available_time and "-" in doctor.available_time:
                parts = doctor.available_time.split("-")
                if len(parts) == 2:
                    avail_from = _parse_hhmm(parts[0])
                    avail_to = _parse_hhmm(parts[1])

            # Determine times to create
            times_to_create = []
            if from_time and to_time:
                ft = _parse_hhmm(from_time)
                tt = _parse_hhmm(to_time)
                if ft and tt and ft < tt:
                    from datetime import timedelta as _td2
                    from datetime import datetime as _dt2
                    cur = _dt2(2000, 1, 1, ft.hour, ft.minute)
                    end_ = _dt2(2000, 1, 1, tt.hour, tt.minute)
                    while cur <= end_:
                        times_to_create.append(cur.strftime("%H:%M"))
                        cur += _td2(minutes=30)
            elif single_time:
                times_to_create = [single_time]

            if not times_to_create:
                flash("Please enter a valid time or time range.", "warning")
                return redirect(url_for("doctor_manage_slots"))

            # Validate against availability
            errors = []
            for t in times_to_create:
                t_obj = _parse_hhmm(t)
                if avail_from and avail_to and t_obj:
                    if not (avail_from <= t_obj <= avail_to):
                        errors.append(t)

            if errors:
                flash(f"Selected time(s) {', '.join(errors)} are outside your available working hours.", "danger")
                return redirect(url_for("doctor_manage_slots"))

            # Determine if date-specific or recurring
            slot_date = None
            if slot_date_str:
                try:
                    slot_date = datetime.strptime(slot_date_str, "%Y-%m-%d").date()
                    day_of_week = None  # date-specific
                except ValueError:
                    pass

            for t in times_to_create:
                slot = DoctorSlot(
                    doctor_id=doctor.id,
                    slot_date=slot_date,
                    day_of_week=day_of_week if not slot_date else None,
                    slot_time=t,
                    slot_type="custom",
                    status="available",
                    is_private=is_private,
                    assigned_username=assigned_username if is_private else None,
                )
                admin_db.session.add(slot)

            admin_db.session.commit()
            flash(f"Created {len(times_to_create)} slot(s) successfully.", "success")

        elif action == "delete":
            slot_id = request.form.get("slot_id")
            slot = admin_db.session.get(DoctorSlot, int(slot_id))
            if slot and slot.doctor_id == doctor.id:
                admin_db.session.delete(slot)
                admin_db.session.commit()
                flash("Slot deleted.", "success")

        elif action == "toggle":
            slot_id = request.form.get("slot_id")
            slot = admin_db.session.get(DoctorSlot, int(slot_id))
            if slot and slot.doctor_id == doctor.id:
                slot.status = "disabled" if slot.status == "available" else "available"
                admin_db.session.commit()
                flash(f"Slot {'disabled' if slot.status == 'disabled' else 'enabled'}.", "success")

        elif action == "edit":
            slot_id = request.form.get("slot_id")
            slot = admin_db.session.get(DoctorSlot, int(slot_id))
            if slot and slot.doctor_id == doctor.id:
                new_time = request.form.get("new_slot_time", "").strip()
                if new_time:
                    slot.slot_time = new_time
                new_visibility = request.form.get("visibility")
                if new_visibility == "public":
                    slot.is_private = False
                    slot.assigned_username = None
                elif new_visibility == "private":
                    slot.is_private = True
                    slot.assigned_username = request.form.get("assigned_username", "").strip()
                admin_db.session.commit()
                flash("Slot updated.", "success")

        return redirect(url_for("doctor_manage_slots"))

    # GET: list all slots grouped
    slots = admin_db.session.query(DoctorSlot).filter_by(doctor_id=doctor.id).order_by(
        DoctorSlot.day_of_week, DoctorSlot.slot_date, DoctorSlot.slot_time
    ).all()

    # Parse available from/to for display
    avail_from_str = avail_to_str = ""
    if doctor.available_time and "-" in doctor.available_time:
        parts = doctor.available_time.split("-")
        if len(parts) == 2:
            avail_from_str, avail_to_str = parts[0].strip(), parts[1].strip()

    return render_template("doctor_slots.html",
        doctor=doctor, slots=slots,
        avail_from=avail_from_str, avail_to=avail_to_str,
        days_of_week=["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN: DEMO PAYMENT SETTINGS
# ═══════════════════════════════════════════════════════════════════════════════

@app.route("/admin/settings/demo-pin", methods=["GET", "POST"])
@admin_panel_login_required
def admin_demo_pin_settings():
    settings = admin_db.session.query(DemoPaymentSettings).first()
    if not settings:
        settings = DemoPaymentSettings(demo_pin="1234")
        admin_db.session.add(settings)
        admin_db.session.commit()

    if request.method == "POST":
        new_pin = request.form.get("demo_pin", "").strip()
        if not new_pin.isdigit() or len(new_pin) < 4:
            flash("Demo PIN must be at least 4 digits.", "error")
        else:
            settings.demo_pin = new_pin
            settings.updated_at = datetime.utcnow()
            admin_db.session.commit()
            flash(f"Demo payment PIN updated to: {new_pin}", "success")
        return redirect(url_for("admin_demo_pin_settings"))

    return render_template("admin/demo_pin_settings.html", settings=settings)


# ── Doctor edit profile: also handle new fields ────────────────────────────────

@app.route("/doctor/profile/edit/extended", methods=["POST"])
@doctor_login_required
def doctor_edit_extended():
    """Handle UPI / bank account / DOB update from edit profile page."""
    doctor = admin_db.session.get(Doctor, session["doctor_id"])
    if not doctor:
        return redirect(url_for("doctor_login"))
    dob_str = request.form.get("dob", "").strip()
    if dob_str:
        try:
            doctor.dob = datetime.strptime(dob_str, "%Y-%m-%d").date()
        except ValueError:
            pass
    upi = request.form.get("upi_id", "").strip()
    if upi:
        doctor.upi_id = upi
    bank = request.form.get("bank_account_holder", "").strip()
    if bank:
        doctor.bank_account_holder = bank
    admin_db.session.commit()
    flash("Payment info updated.", "success")
    return redirect(url_for("doctor_edit_profile"))


# ══════════════════════════════════════════════════════════════════════════════
# PATIENT PROFILE (self-service)
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/profile")
@login_required
def patient_profile():
    """Show the logged-in patient their own profile."""
    try:
        conn = get_db()
        cur  = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cur.execute("SELECT * FROM users WHERE id = %s", (session["user_id"],))
        user = cur.fetchone()
        cur.close()
        conn.close()
    except Exception:
        flash("Could not load profile. Please try again.", "danger")
        return redirect(url_for("dashboard"))

    age = _calc_age(user["dob"]) if user else None
    profile_complete = _is_profile_complete(user)
    return render_template("patient_profile.html", user=user, age=age,
                           profile_complete=profile_complete)


@app.route("/profile/edit", methods=["GET", "POST"])
@login_required
def patient_profile_edit():
    """Let the logged-in patient update their own profile information."""
    if request.method == "POST":
        dob_str         = request.form.get("dob", "").strip()
        gender          = request.form.get("gender", "").strip()
        mobile          = request.form.get("mobile", "").strip()
        address         = request.form.get("address", "").strip()
        state           = request.form.get("state", "").strip()
        district        = request.form.get("district", "").strip()
        city            = request.form.get("city", "").strip()
        pincode         = request.form.get("pincode", "").strip()
        blood_group     = request.form.get("blood_group", "").strip()
        ec_name         = request.form.get("emergency_contact_name", "").strip()
        ec_rel          = request.form.get("emergency_contact_relationship", "").strip()
        ec_number       = request.form.get("emergency_contact_number", "").strip()

        # Light validation
        errors = []
        if mobile and not re.match(r'^\+?[0-9]{10,15}$', mobile):
            errors.append("Mobile number must be 10–15 digits.")
        if pincode and not re.match(r'^[0-9]{6}$', pincode):
            errors.append("PIN Code must be exactly 6 digits.")
        if ec_number and not re.match(r'^\+?[0-9]{10,15}$', ec_number):
            errors.append("Emergency contact number must be 10–15 digits.")
        dob_parsed = None
        if dob_str:
            try:
                from datetime import date as _date
                dob_parsed = datetime.strptime(dob_str, "%Y-%m-%d").date()
                if dob_parsed >= _date.today():
                    errors.append("Date of birth must be in the past.")
            except ValueError:
                errors.append("Invalid date of birth format.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return redirect(url_for("patient_profile_edit"))

        try:
            conn = get_db()
            cur  = conn.cursor()
            cur.execute(
                """UPDATE users SET
                       dob=%s, gender=%s, mobile=%s,
                       address=%s, state=%s, district=%s, city=%s, pincode=%s,
                       blood_group=%s,
                       emergency_contact_name=%s, emergency_contact_relationship=%s,
                       emergency_contact_number=%s
                   WHERE id=%s""",
                (dob_str or None, gender or None, mobile or None,
                 address or None, state or None, district or None,
                 city or None, pincode or None,
                 blood_group or None,
                 ec_name or None, ec_rel or None, ec_number or None,
                 session["user_id"])
            )
            conn.commit()
            cur.close()
            conn.close()
            flash("Profile updated successfully!", "success")
            return redirect(url_for("patient_profile"))
        except Exception as e:
            app.logger.error("PROFILE UPDATE ERROR: %s", repr(e))
            flash("Failed to update profile. Please try again.", "danger")
            return redirect(url_for("patient_profile_edit"))

    # GET — pre-fill from DB
    try:
        conn = get_db()
        cur  = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cur.execute("SELECT * FROM users WHERE id = %s", (session["user_id"],))
        user = cur.fetchone()
        cur.close()
        conn.close()
    except Exception:
        user = None
    from datetime import date as _date
    return render_template("patient_profile_edit.html", user=user,
                           today_date=_date.today().isoformat())


# ══════════════════════════════════════════════════════════════════════════════
# PATIENT MANAGEMENT MODULE  (Doctor Panel)
# ══════════════════════════════════════════════════════════════════════════════

def _get_user_by_id(user_id):
    """Return a DictCursor row for a user from the raw users table, or None."""
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cur.execute("SELECT * FROM users WHERE id = %s", (user_id,))
        row = cur.fetchone()
        cur.close()
        conn.close()
        return row
    except Exception:
        return None


def _ensure_patient_registration_number(user_row):
    """Return the patient's permanent registration number, creating it once if needed."""
    if not user_row:
        return None
    existing = user_row["reg_number"]
    if existing:
        return existing
    registration_number = f"MED{user_row['id']:06d}"
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            "UPDATE users SET reg_number = %s WHERE id = %s AND reg_number IS NULL",
            (registration_number, user_row["id"]),
        )
        conn.commit()
        cur.close()
        conn.close()
    except Exception:
        return registration_number
    return registration_number


def _calc_age(dob):
    """Return integer age from a date object, or None."""
    if not dob:
        return None
    from datetime import date as _date
    today = _date.today()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def _prescription_patient_context(patient_id):
    """Return the raw patient row and display age/registration values."""
    patient = _get_user_by_id(patient_id)
    if not patient:
        return None
    return {
        "patient": patient,
        "age": _calc_age(patient["dob"]),
        "reg_number": _ensure_patient_registration_number(patient),
    }


def _parse_prescription_date(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _doctor_patient_appointments(doctor_id, patient_id):
    """Appointments establish the doctor-patient relationship for access."""
    return admin_db.session.query(Appointment).filter(
        Appointment.doctor_id == doctor_id,
        Appointment.patient_id == patient_id,
        Appointment.status.notin_([
            "Rejected", "Cancelled", "Cancelled by Patient",
            "Cancelled by Doctor", "Cancelled by Admin", "Payment Expired",
        ]),
    ).order_by(Appointment.appointment_date.desc()).all()


@app.route("/doctor/patients")
@doctor_login_required
def doctor_patients():
    """List all patients who have at least one non-cancelled appointment with this doctor."""
    doctor_id = session["doctor_id"]
    search = request.args.get("search", "").strip()
    sort   = request.args.get("sort", "last_visit")

    # All appointments for this doctor (any non-cancelled/rejected status)
    all_appts = admin_db.session.query(Appointment).filter(
        Appointment.doctor_id == doctor_id,
        Appointment.status.notin_(["Rejected", "Cancelled", "Cancelled by Patient",
                                   "Cancelled by Doctor", "Cancelled by Admin",
                                   "Payment Expired"])
    ).all()

    if not all_appts:
        return render_template("doctor_patients.html", patients=[], search=search, sort=sort)

    # Group appointments by patient_id
    from collections import defaultdict
    patient_appts = defaultdict(list)
    for a in all_appts:
        patient_appts[a.patient_id].append(a)

    patient_ids = list(patient_appts.keys())

    # Fetch user rows in one query
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        placeholders = ",".join(["%s"] * len(patient_ids))
        base_params  = list(patient_ids)
        search_sql   = ""
        if search:
            search_sql = (
                " AND (username ILIKE %s"
                " OR COALESCE(mobile,'') ILIKE %s"
                " OR COALESCE(reg_number,'') ILIKE %s)"
            )
            base_params += [f"%{search}%", f"%{search}%", f"%{search}%"]
        cur.execute(
            f"SELECT * FROM users WHERE id IN ({placeholders}){search_sql}",
            base_params,
        )
        user_rows = cur.fetchall()
        cur.close()
        conn.close()
    except Exception:
        user_rows = []

    # Build patient summary list
    patients = []
    for u in user_rows:
        pid   = u["id"]
        appts = sorted(patient_appts[pid], key=lambda x: x.appointment_date)
        appt_ids = [a.id for a in appts]
        note_appt_ids = set()
        if appt_ids:
            note_appt_ids = {
                row[0]
                for row in admin_db.session.query(DoctorNote.appointment_id).filter(
                    DoctorNote.doctor_id == doctor_id,
                    DoctorNote.patient_id == pid,
                    DoctorNote.appointment_id.in_(appt_ids),
                ).all()
            }
        recorded_visits = [
            a for a in appts
            if a.status == "Completed" or a.id in note_appt_ids
        ]
        last_visit = recorded_visits[-1].appointment_date if recorded_visits else None
        total_visits = len(recorded_visits)
        status = "New" if total_visits <= 1 else "Existing"
        patients.append({
            "id":          pid,
            "reg_number":  _ensure_patient_registration_number(u),
            "name":        u["full_name"] or u["username"],
            "username":     u["username"],
            "email":        u["email"],
            "dob":         u["dob"],
            "age":         _calc_age(u["dob"]),
            "gender":      u["gender"] or "—",
            "mobile":      u["mobile"] or "—",
            "last_visit":  last_visit,
            "total_visits": total_visits,
            "status":      status,
        })

    # Sort
    if sort == "name":
        patients.sort(key=lambda x: x["name"].lower())
    elif sort == "reg_number":
        patients.sort(key=lambda x: x["reg_number"])
    else:   # last_visit (default)
        patients.sort(
            key=lambda x: x["last_visit"] or datetime.min.date(),
            reverse=True,
        )

    return render_template("doctor_patients.html", patients=patients, search=search, sort=sort)


@app.route("/doctor/patients/<int:patient_id>")
@doctor_login_required
def doctor_patient_detail(patient_id):
    """Show full patient profile + visit history for THIS doctor only."""
    doctor_id = session["doctor_id"]

    # Security: only non-cancelled appointments belonging to this doctor
    appts = _doctor_patient_appointments(doctor_id, patient_id)

    if not appts:
        flash("Patient not found or not associated with your account.", "danger")
        return redirect(url_for("doctor_patients"))

    # Get user record
    user = _get_user_by_id(patient_id)
    if not user:
        flash("Patient record not found.", "danger")
        return redirect(url_for("doctor_patients"))

    age        = _calc_age(user["dob"])
    reg_number = _ensure_patient_registration_number(user)

    # Fetch clinical notes for these appointments in one query
    appt_ids = [a.id for a in appts]
    notes_map = {}
    if appt_ids:
        notes = admin_db.session.query(DoctorNote).filter(
            DoctorNote.appointment_id.in_(appt_ids),
            DoctorNote.doctor_id == doctor_id,
        ).all()
        notes_map = {n.appointment_id: n for n in notes}

    prescription_rows = admin_db.session.query(Prescription).filter_by(
        doctor_id=doctor_id, patient_id=patient_id
    ).order_by(Prescription.created_at.desc()).all()
    recorded_appt_ids = set(notes_map)
    recorded_appt_ids.update(
        rx.appointment_id for rx in prescription_rows if rx.appointment_id
    )
    recorded_visits = [
        a for a in appts
        if a.status == "Completed" or a.id in recorded_appt_ids
    ]
    total_visits = len(recorded_visits)
    last_visit = recorded_visits[0].appointment_date if recorded_visits else None
    patient_status = "New" if total_visits <= 1 else "Existing"

    return render_template(
        "doctor_patient_detail.html",
        patient=user,
        age=age,
        reg_number=reg_number,
        appts=appts,
        notes_map=notes_map,
        total_visits=total_visits,
        last_visit=last_visit,
        patient_status=patient_status,
        prescriptions=prescription_rows,
    )


@app.route("/doctor/patients/<int:patient_id>/prescription/new", methods=["GET", "POST"])
@doctor_login_required
def doctor_create_prescription(patient_id):
    """Create a structured prescription only for the doctor's own patient."""
    doctor = admin_db.session.get(Doctor, session["doctor_id"])
    if not doctor:
        session.pop("doctor_id", None)
        return redirect(url_for("doctor_login"))
    appointments = _doctor_patient_appointments(doctor.id, patient_id)
    context = _prescription_patient_context(patient_id)
    if not doctor or not appointments or not context:
        flash("Patient not found or not associated with your account.", "danger")
        return redirect(url_for("doctor_patients"))

    if request.method == "POST":
        appointment_id = request.form.get("appointment_id", type=int)
        appointment = next((a for a in appointments if a.id == appointment_id), None)
        if not appointment:
            appointment = appointments[0]

        medicine_names = request.form.getlist("medicine_name")
        medicine_fields = {
            "generic_name": request.form.getlist("generic_name"),
            "strength": request.form.getlist("strength"),
            "dosage": request.form.getlist("dosage"),
            "time_of_taking": request.form.getlist("time_of_taking"),
            "duration": request.form.getlist("duration"),
            "instructions": request.form.getlist("instructions"),
        }
        medicines = []
        for index, medicine_name in enumerate(medicine_names):
            name = medicine_name.strip()
            if not name:
                continue
            values = {
                field: (items[index].strip() if index < len(items) else "")
                for field, items in medicine_fields.items()
            }
            medicines.append((
                name,
                values,
                request.form.get(f"prescription_required_{index}") == "on",
            ))

        if not medicines:
            flash("Add at least one medicine before saving the prescription.", "warning")
            return render_template(
                "doctor_create_prescription.html",
                doctor=doctor, appointments=appointments, **context,
            )

        prescription = Prescription(
            prescription_number=f"RX-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}",
            doctor_id=doctor.id,
            patient_id=patient_id,
            appointment_id=appointment.id,
            chief_complaint=request.form.get("chief_complaint", "").strip() or None,
            present_illness=request.form.get("present_illness", "").strip() or None,
            clinical_findings=request.form.get("clinical_findings", "").strip() or None,
            diagnosis=request.form.get("diagnosis", "").strip() or None,
            treatment_plan=request.form.get("treatment_plan", "").strip() or None,
            clinical_notes=request.form.get("clinical_notes", "").strip() or None,
            followup_date=_parse_prescription_date(request.form.get("followup_date")),
            followup_instructions=request.form.get("followup_instructions", "").strip() or None,
        )
        admin_db.session.add(prescription)
        admin_db.session.flush()
        for position, (name, values, required) in enumerate(medicines, start=1):
            admin_db.session.add(PrescriptionMedicine(
                prescription_id=prescription.id,
                position=position,
                medicine_name=name,
                generic_name=values["generic_name"] or None,
                strength=values["strength"] or None,
                dosage=values["dosage"] or None,
                time_of_taking=values["time_of_taking"] or None,
                duration=values["duration"] or None,
                instructions=values["instructions"] or None,
                prescription_required=required,
            ))
        # Keep the existing appointment clinical record in sync with the
        # doctor-confirmed clinical information on this prescription.
        note = admin_db.session.query(DoctorNote).filter_by(
            appointment_id=appointment.id,
            doctor_id=doctor.id,
            patient_id=patient_id,
        ).first()
        if not note:
            note = DoctorNote(
                appointment_id=appointment.id,
                doctor_id=doctor.id,
                patient_id=patient_id,
            )
            admin_db.session.add(note)
        note.chief_complaint = prescription.chief_complaint
        note.present_illness = prescription.present_illness
        note.clinical_findings = prescription.clinical_findings
        note.diagnosis = prescription.diagnosis
        note.treatment_plan = prescription.treatment_plan
        note.notes_text = prescription.clinical_notes
        note.followup_date = prescription.followup_date
        note.updated_at = datetime.utcnow()
        admin_db.session.commit()
        flash("Prescription saved successfully.", "success")
        return redirect(url_for("doctor_view_prescription", prescription_id=prescription.id))

    return render_template(
        "doctor_create_prescription.html",
        doctor=doctor, appointments=appointments, **context,
    )


@app.route("/doctor/prescription/<int:prescription_id>")
@doctor_login_required
def doctor_view_prescription(prescription_id):
    prescription = admin_db.session.get(Prescription, prescription_id)
    if not prescription or prescription.doctor_id != session["doctor_id"]:
        abort(403)
    # A prescription is only valid inside the treating doctor's patient
    # relationship, even when its appointment_id is absent on legacy data.
    if prescription.appointment_id:
        appointment = admin_db.session.get(Appointment, prescription.appointment_id)
        if (
            not appointment
            or appointment.doctor_id != session["doctor_id"]
            or appointment.patient_id != prescription.patient_id
        ):
            abort(403)
    elif not _doctor_patient_appointments(
        session["doctor_id"], prescription.patient_id
    ):
        abort(403)
    context = _prescription_patient_context(prescription.patient_id)
    if not context:
        abort(404)
    return render_template(
        "prescription.html",
        prescription=prescription,
        doctor=prescription.doctor,
        **context,
        viewer="doctor",
    )


@app.route("/doctor/prescription/<int:prescription_id>/email", methods=["POST"])
@doctor_login_required
def doctor_email_prescription(prescription_id):
    """Prepare a non-sensitive mailto handoff until an email provider is configured."""
    prescription = admin_db.session.get(Prescription, prescription_id)
    if not prescription or prescription.doctor_id != session["doctor_id"]:
        abort(403)
    patient = _get_user_by_id(prescription.patient_id)
    if not patient or not patient["email"]:
        flash("The patient does not have an email address on file.", "warning")
    else:
        flash("Your email client can send the prescription link to the patient. No medical details were placed in the message.", "info")
    return redirect(url_for("doctor_view_prescription", prescription_id=prescription.id))


@app.route("/my-prescriptions")
@login_required
def my_prescriptions():
    prescriptions = admin_db.session.query(Prescription).filter_by(
        patient_id=session["user_id"]
    ).order_by(Prescription.created_at.desc()).all()
    return render_template("my_prescriptions.html", prescriptions=prescriptions)


@app.route("/my-prescriptions/<int:prescription_id>")
@login_required
def patient_view_prescription(prescription_id):
    prescription = admin_db.session.get(Prescription, prescription_id)
    if not prescription or prescription.patient_id != session["user_id"]:
        abort(403)
    context = _prescription_patient_context(prescription.patient_id)
    return render_template(
        "prescription.html",
        prescription=prescription,
        doctor=prescription.doctor,
        **context,
        viewer="patient",
    )


@app.route("/doctor/appointment/<int:appt_id>/notes", methods=["GET", "POST"])
@doctor_login_required
def doctor_appointment_notes(appt_id):
    """Add or edit clinical notes for a specific appointment."""
    doctor_id = session["doctor_id"]
    appt = admin_db.session.get(Appointment, appt_id)

    if not appt or appt.doctor_id != doctor_id:
        flash("Appointment not found.", "danger")
        return redirect(url_for("doctor_dashboard"))

    note = admin_db.session.query(DoctorNote).filter_by(appointment_id=appt_id).first()

    if request.method == "POST":
        if not note:
            note = DoctorNote(
                appointment_id=appt_id,
                doctor_id=doctor_id,
                patient_id=appt.patient_id,
            )
            admin_db.session.add(note)

        note.chief_complaint   = request.form.get("chief_complaint", "").strip() or None
        note.present_illness   = request.form.get("present_illness", "").strip() or None
        note.diagnosis         = request.form.get("diagnosis", "").strip() or None
        note.clinical_findings = request.form.get("clinical_findings", "").strip() or None
        note.investigation     = request.form.get("investigation", "").strip() or None
        note.treatment_plan    = request.form.get("treatment_plan", "").strip() or None
        note.notes_text        = request.form.get("notes_text", "").strip() or None
        followup_str = request.form.get("followup_date", "").strip()
        if followup_str:
            try:
                note.followup_date = datetime.strptime(followup_str, "%Y-%m-%d").date()
            except ValueError:
                note.followup_date = None
        else:
            note.followup_date = None
        note.updated_at = datetime.utcnow()

        try:
            admin_db.session.commit()
            flash("Clinical notes saved successfully.", "success")
        except Exception as e:
            admin_db.session.rollback()
            app.logger.error("[NOTES] Save error appt=%s: %s", appt_id, e)
            flash("Failed to save notes. Please try again.", "danger")

        return redirect(url_for("doctor_appointment_notes", appt_id=appt_id))

    # GET — load patient info for the header
    patient_user = _get_user_by_id(appt.patient_id)
    reg_number   = None
    age          = None
    if patient_user:
        reg_number = patient_user["reg_number"] or f"MED{appt.patient_id:06d}"
        age        = _calc_age(patient_user["dob"])

    return render_template(
        "doctor_appointment_notes.html",
        appt=appt,
        note=note,
        patient_user=patient_user,
        reg_number=reg_number,
        age=age,
    )


# ══════════════════════════════════════════════════════════════════════════════
# MEDICINE MARKETPLACE + PHARMACY PORTAL
# ══════════════════════════════════════════════════════════════════════════════

MARKETPLACE_DOSAGE_FORMS = ("Tablet", "Capsule", "Syrup", "Cream", "Drops", "Injection", "Other")
MARKETPLACE_REPORT_REASONS = (
    "Incorrect information", "Suspicious listing", "Expired medicine",
    "Unsupported medical claims", "Wrong price", "Incorrect seller", "Other safety concern",
)
UNSUPPORTED_MEDICAL_CLAIMS = re.compile(
    r"\b(guaranteed\s+cure|cures?\s+(diabetes|cancer|any disease)|guaranteed\s+cancer\s+treatment|no\s+side\s*effects?)\b",
    re.IGNORECASE,
)


def seller_login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "seller_id" not in session:
            flash("Please sign in to your pharmacy account.", "warning")
            return redirect(url_for("seller_login"))
        seller = admin_db.session.get(PharmacyCompany, session["seller_id"])
        if not seller:
            session.pop("seller_id", None)
            return redirect(url_for("seller_login"))
        return f(*args, **kwargs)
    return decorated


def verified_seller_required(f):
    @seller_login_required
    @wraps(f)
    def decorated(*args, **kwargs):
        seller = admin_db.session.get(PharmacyCompany, session["seller_id"])
        if not seller.is_active_verified:
            flash("Your pharmacy must be approved and have a current licence before selling.", "warning")
            return redirect(url_for("seller_dashboard"))
        return f(*args, **kwargs)
    return decorated


def _marketplace_date(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _save_private_marketplace_file(file_obj, prefix):
    if not file_obj or not file_obj.filename or not allowed_doc_file(file_obj.filename):
        return None
    safe = secure_filename(file_obj.filename)
    filename = f"{prefix}_{uuid.uuid4().hex}_{safe}"
    path = os.path.join(app.config["PHARMACY_DOCS_FOLDER"], filename)
    file_obj.save(path)
    return filename, path


def _save_medicine_photo(file_obj, prefix):
    if not file_obj or not file_obj.filename or not allowed_file(file_obj.filename):
        return None
    if request.content_length and request.content_length > app.config["MAX_CONTENT_LENGTH"]:
        return None
    safe = secure_filename(file_obj.filename)
    filename = f"{prefix}_{uuid.uuid4().hex}_{safe}"
    path = os.path.join(app.config["MEDICINE_PHOTOS_FOLDER"], filename)
    file_obj.save(path)
    if not os.path.exists(path) or os.path.getsize(path) > 5 * 1024 * 1024:
        try:
            os.remove(path)
        except OSError:
            pass
        return None
    try:
        from PIL import Image
        with Image.open(path) as image:
            image.verify()
    except Exception:
        try:
            os.remove(path)
        except OSError:
            pass
        return None
    return f"uploads/medicine_products/{filename}"


def _marketplace_audit(action, object_type, object_id, reason=None):
    admin_db.session.add(MarketplaceAuditLog(
        action=action, admin_id=session.get("admin_id"),
        object_type=object_type, object_id=object_id, reason=reason,
    ))


def _marketplace_products_query(search="", sort=""):
    query = admin_db.session.query(MedicineProduct).join(PharmacyCompany).filter(
        MedicineProduct.status == "approved",
        PharmacyCompany.status == "approved",
        MedicineProduct.stock > 0,
    )
    today = datetime.utcnow().date()
    products = [
        p for p in query.all()
        if p.seller.is_active_verified and p.expiry_date and p.expiry_date >= today and not p.recalls
    ]
    if search:
        needle = search.lower()
        products = [p for p in products if needle in " ".join(filter(None, [
            p.medicine_name, p.generic_name, p.active_ingredient,
            p.brand_name, p.manufacturer, p.strength, p.dosage_form,
        ])).lower()]
    if sort == "price":
        products.sort(key=lambda p: float(p.price))
    elif sort == "availability":
        products.sort(key=lambda p: p.stock, reverse=True)
    elif sort == "seller":
        products.sort(key=lambda p: p.seller.company_name.lower())
    elif sort == "generic":
        products.sort(key=lambda p: (p.generic_name or p.medicine_name).lower())
    else:
        products.sort(key=lambda p: p.created_at or datetime.min, reverse=True)
    return products


@app.route("/pharmacy/register", methods=["GET", "POST"])
def seller_registration():
    if request.method == "POST":
        form = request.form
        username = form.get("username", "").strip()
        required = [
            form.get("company_name", "").strip(), form.get("business_type", "").strip(),
            form.get("owner_name", "").strip(), form.get("address", "").strip(),
            form.get("state", "").strip(), form.get("district", "").strip(),
            form.get("city", "").strip(), form.get("pincode", "").strip(),
            form.get("contact_number", "").strip(), form.get("email", "").strip(),
            form.get("drug_license_number", "").strip(), username, form.get("password", ""),
        ]
        if not all(required):
            flash("Please complete all required business and licence fields.", "danger")
            return render_template("seller_registration.html", form=form)
        if form.get("password") != form.get("confirm_password"):
            flash("Passwords do not match.", "danger")
            return render_template("seller_registration.html", form=form)
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", form.get("email", "").strip()):
            flash("Enter a valid business email address.", "danger")
            return render_template("seller_registration.html", form=form)
        if _username_exists_globally(username):
            flash("Username is already taken. Please choose another username.", "danger")
            return render_template("seller_registration.html", form=form)
        seller = PharmacyCompany(
            company_name=form.get("company_name").strip(),
            username=username,
            business_type=form.get("business_type").strip(),
            owner_name=form.get("owner_name").strip(),
            address=form.get("address").strip(),
            state=form.get("state").strip(), district=form.get("district").strip(),
            city=form.get("city").strip(), pincode=form.get("pincode").strip(),
            contact_number=form.get("contact_number").strip(),
            email=form.get("email").strip(), website=form.get("website", "").strip() or None,
            drug_license_number=form.get("drug_license_number").strip(),
            drug_license_type=form.get("drug_license_type", "").strip() or None,
            license_authority=form.get("license_authority", "").strip() or None,
            license_valid_from=_marketplace_date(form.get("license_valid_from")),
            license_expiry_date=_marketplace_date(form.get("license_expiry_date")),
            gst_number=form.get("gst_number", "").strip() or None,
            business_registration_number=form.get("business_registration_number", "").strip() or None,
            password_hash=_bcrypt.hashpw(form.get("password").encode(), _bcrypt.gensalt()).decode(),
            status="pending",
        )
        admin_db.session.add(seller)
        admin_db.session.flush()

        document_fields = (
            ("doc_drug_license", "Drug Licence"),
            ("doc_gst", "GST Certificate"),
            ("doc_business_registration", "Business Registration Certificate"),
            ("doc_pharmacy_proof", "Pharmacy / Company Proof"),
            ("doc_authorized_person", "Authorized Person Proof"),
        )
        for field, label in document_fields:
            saved = _save_private_marketplace_file(request.files.get(field), f"seller_{seller.id}_{field}")
            if saved:
                filename, path = saved
                document = PharmacyDocument(
                    pharmacy_id=seller.id, document_type=label,
                    filename=filename, file_path=path,
                    expiry_date=seller.license_expiry_date if field == "doc_drug_license" else None,
                )
                admin_db.session.add(document)
                admin_db.session.flush()
                ai_status, flags = _screen_document(
                    "seller", seller.id, document.id, label, path,
                    f"{seller.company_name} {seller.owner_name} {seller.drug_license_number}",
                )
                document.ai_status = ai_status
                document.ai_flags = json.dumps(flags)
                document.verification_status = ai_status

        pharmacist_name = form.get("pharmacist_full_name", "").strip()
        if pharmacist_name:
            pharmacist = Pharmacist(
                pharmacy_id=seller.id, full_name=pharmacist_name,
                qualification=form.get("pharmacist_qualification", "").strip() or None,
                registration_number=form.get("pharmacist_registration_number", "").strip() or None,
                registration_authority=form.get("pharmacist_registration_authority", "").strip() or None,
                contact_number=form.get("pharmacist_contact_number", "").strip() or None,
                expiry_date=_marketplace_date(form.get("pharmacist_expiry_date")),
            )
            admin_db.session.add(pharmacist)
            admin_db.session.flush()
            saved = _save_private_marketplace_file(
                request.files.get("doc_pharmacist_registration"), f"pharmacist_{pharmacist.id}"
            )
            if saved:
                filename, path = saved
                admin_db.session.add(PharmacistDocument(
                    pharmacist_id=pharmacist.id, document_type="Pharmacist Registration Certificate",
                    filename=filename, file_path=path, expiry_date=pharmacist.expiry_date,
                ))
                admin_db.session.flush()
                ai_status, flags = _screen_document(
                    "seller", seller.id, pharmacist.id,
                    "Pharmacist Registration Certificate", path,
                    f"{seller.company_name} {pharmacist.full_name} {pharmacist.registration_number or ''}",
                )
                pharmacist_doc = admin_db.session.query(PharmacistDocument).filter_by(
                    pharmacist_id=pharmacist.id, filename=filename
                ).first()
                pharmacist_doc.ai_status = ai_status
                pharmacist_doc.ai_flags = json.dumps(flags)
                pharmacist_doc.verification_status = ai_status
        _marketplace_audit("seller_submitted", "seller", seller.id)
        admin_db.session.commit()
        _queue_owner_verifications("seller", seller.id)
        session["registration_verification"] = {"owner_type": "seller", "owner_id": seller.id}
        return redirect(url_for("verification_status"))
    return render_template("seller_registration.html", form={})


@app.route("/pharmacy/login", methods=["GET", "POST"])
def seller_login():
    if request.method == "POST":
        identifier = request.form.get("identifier", request.form.get("email", "")).strip()
        password = request.form.get("password", "")
        seller = admin_db.session.query(PharmacyCompany).filter_by(username=identifier).first()
        candidates = [seller] if seller else admin_db.session.query(PharmacyCompany).filter(
            admin_db.func.lower(PharmacyCompany.email) == identifier.lower()
        ).all()
        seller = next((candidate for candidate in candidates if candidate.check_password(password)), None)
        if not seller:
            flash("Invalid pharmacy email or password.", "danger")
            return redirect(url_for("seller_login"))
        if seller.status == "suspended":
            flash("This pharmacy account is suspended. Contact Medicare support.", "danger")
            return redirect(url_for("seller_login"))
        if seller.status == "pending":
            flash("Your pharmacy account is pending admin approval. Please check back later.", "warning")
            return redirect(url_for("seller_login"))
        if seller.status == "rejected":
            flash("Your pharmacy registration has been rejected. Please contact support.", "danger")
            return redirect(url_for("seller_login"))
        session.clear()
        session["seller_id"] = seller.id
        session["seller_name"] = seller.company_name
        return redirect(url_for("seller_dashboard"))
    return render_template("seller_login.html")


@app.route("/pharmacy/profile/change-email", methods=["GET", "POST"])
@seller_login_required
def seller_change_email():
    if request.method == "POST":
        error = _change_email_for_session("seller", session["seller_id"], request.form.get("new_email", ""))
        if error:
            flash(error, "danger")
        else:
            admin_db.session.commit()
            flash("Email updated successfully.", "success")
            return redirect(url_for("seller_dashboard"))
    return render_template("change_email.html", account_type="seller")


@app.route("/pharmacy/logout")
def seller_logout():
    session.pop("seller_id", None)
    session.pop("seller_name", None)
    return redirect(url_for("index"))


@app.route("/pharmacy/dashboard")
@seller_login_required
def seller_dashboard():
    seller = admin_db.session.get(PharmacyCompany, session["seller_id"])
    products = seller.products
    orders = seller.orders
    return render_template(
        "seller_dashboard.html", seller=seller, products=products, orders=orders,
        low_stock=[p for p in products if p.status == "approved" and p.stock <= p.low_stock_threshold],
        expiring=[p for p in products if p.expiry_date and p.expiry_date <= datetime.utcnow().date() + timedelta(days=60)],
    )


@app.route("/pharmacy/products", methods=["GET", "POST"])
@verified_seller_required
def seller_products():
    seller = admin_db.session.get(PharmacyCompany, session["seller_id"])
    if request.method == "POST":
        form = request.form
        name = form.get("medicine_name", "").strip()
        photo = _save_medicine_photo(request.files.get("medicine_photo"), f"seller_{seller.id}")
        info = " ".join([form.get("medicine_name", ""), form.get("generic_name", ""),
                         form.get("brand_name", ""), form.get("product_information", "")])
        expiry_date = _marketplace_date(form.get("expiry_date"))
        if not name or not form.get("price") or not expiry_date or not photo:
            flash("Medicine name, price, expiry date, and a valid medicine photo are required.", "danger")
            return render_template("seller_products.html", seller=seller, products=seller.products, dosage_forms=MARKETPLACE_DOSAGE_FORMS, form=form)
        if UNSUPPORTED_MEDICAL_CLAIMS.search(info):
            flash("Unsupported medical claims are not allowed in product information.", "danger")
            return render_template("seller_products.html", seller=seller, products=seller.products, dosage_forms=MARKETPLACE_DOSAGE_FORMS, form=form)
        try:
            price = float(form.get("price"))
            stock = int(form.get("stock", 0))
            threshold = int(form.get("low_stock_threshold", 5))
        except ValueError:
            flash("Price and stock values must be valid numbers.", "danger")
            return render_template("seller_products.html", seller=seller, products=seller.products, dosage_forms=MARKETPLACE_DOSAGE_FORMS, form=form)
        product = MedicineProduct(
            seller_id=seller.id, medicine_name=name,
            generic_name=form.get("generic_name", "").strip() or None,
            active_ingredient=form.get("active_ingredient", "").strip() or None,
            brand_name=form.get("brand_name", "").strip() or None,
            manufacturer=form.get("manufacturer", "").strip() or None,
            strength=form.get("strength", "").strip() or None,
            dosage_form=form.get("dosage_form", "").strip() or None,
            pack_size=form.get("pack_size", "").strip() or None,
            price=price, stock=max(0, stock), low_stock_threshold=max(0, threshold),
            manufacturing_date=_marketplace_date(form.get("manufacturing_date")),
            expiry_date=expiry_date,
            batch_number=form.get("batch_number", "").strip() or None,
            prescription_required=bool(form.get("prescription_required")),
            product_information=form.get("product_information", "").strip() or None,
            storage_information=form.get("storage_information", "").strip() or None,
            photo_path=photo,
            status="pending",
        )
        admin_db.session.add(product)
        admin_db.session.commit()
        flash("Product submitted for admin approval.", "success")
        return redirect(url_for("seller_products"))
    return render_template("seller_products.html", seller=seller, products=seller.products, dosage_forms=MARKETPLACE_DOSAGE_FORMS, form={})


@app.route("/pharmacy/orders")
@verified_seller_required
def seller_orders():
    seller = admin_db.session.get(PharmacyCompany, session["seller_id"])
    orders = admin_db.session.query(MedicineOrder).filter_by(seller_id=seller.id).order_by(MedicineOrder.created_at.desc()).all()
    return render_template("seller_orders.html", seller=seller, orders=orders)


@app.route("/pharmacy/orders/<int:order_id>/prescription/<action>", methods=["POST"])
@verified_seller_required
def seller_review_prescription(order_id, action):
    if action not in ("approve", "reject", "clarify"):
        abort(404)
    seller = admin_db.session.get(PharmacyCompany, session["seller_id"])
    pharmacist = next((p for p in seller.pharmacists if p.is_verified), None)
    order = admin_db.session.get(MedicineOrder, order_id)
    if not pharmacist or not order or order.seller_id != seller.id or not order.prescription_submission:
        abort(403)
    prescription = order.prescription_submission
    prescription.verification_status = {"approve": "approved", "reject": "rejected", "clarify": "under_review"}[action]
    prescription.pharmacist_note = request.form.get("note", "").strip() or None
    # This review is performed by the seller's verified pharmacist, not by
    # an admin account. The admin only verifies the pharmacist identity.
    prescription.reviewed_by = pharmacist.id
    prescription.reviewed_at = datetime.utcnow()
    order.prescription_verification_status = prescription.verification_status
    if action == "approve":
        order.order_status = "processing"
    elif action == "reject":
        order.order_status = "rejected"
    admin_db.session.commit()
    flash("Prescription review saved.", "success")
    return redirect(url_for("seller_orders"))


@app.route("/marketplace")
@login_required
def marketplace():
    search = request.args.get("q", "").strip()
    sort = request.args.get("sort", "")
    products = _marketplace_products_query(search, sort)
    return render_template("marketplace.html", products=products, search=search, sort=sort)


@app.route("/marketplace/product/<int:product_id>", methods=["GET", "POST"])
@login_required
def marketplace_product(product_id):
    product = admin_db.session.get(MedicineProduct, product_id)
    if not product or not product.seller.is_active_verified or product.status != "approved":
        return "Product not found or no longer available.", 404
    if request.method == "POST":
        reason = request.form.get("reason", "").strip()
        if reason not in MARKETPLACE_REPORT_REASONS:
            reason = "Other safety concern"
        admin_db.session.add(ProductReport(
            product_id=product.id, reported_by=session["user_id"],
            reason=reason, description=request.form.get("description", "").strip() or None,
        ))
        admin_db.session.commit()
        flash("Thank you. The product report was sent to Medicare review.", "success")
        return redirect(url_for("marketplace_product", product_id=product.id))
    prescriptions = admin_db.session.query(MarketplacePrescription).filter_by(
        patient_id=session["user_id"], product_id=product.id, seller_id=product.seller_id
    ).order_by(MarketplacePrescription.created_at.desc()).all()
    authored_prescriptions = admin_db.session.query(Prescription).filter_by(
        patient_id=session["user_id"]
    ).order_by(Prescription.created_at.desc()).all()
    return render_template(
        "marketplace_product.html",
        product=product,
        prescriptions=prescriptions,
        authored_prescriptions=authored_prescriptions,
        report_reasons=MARKETPLACE_REPORT_REASONS,
    )


@app.route("/marketplace/product/<int:product_id>/photo")
def marketplace_product_photo(product_id):
    product = admin_db.session.get(MedicineProduct, product_id)
    if not product or not product.photo_path:
        abort(404)
    is_admin = session.get("admin_id") and session.get("auth_stage") == "complete"
    is_owner = session.get("seller_id") == product.seller_id
    if product.status != "approved" and not (is_admin or is_owner):
        abort(404)
    return send_file(os.path.join(app.static_folder, product.photo_path), as_attachment=False)


@app.route("/marketplace/product/<int:product_id>/prescription", methods=["POST"])
@login_required
def marketplace_prescription_upload(product_id):
    product = admin_db.session.get(MedicineProduct, product_id)
    if not product or not product.prescription_required or not product.seller.is_active_verified:
        abort(404)
    saved = _save_private_marketplace_file(request.files.get("prescription"), f"patient_{session['user_id']}_product_{product.id}")
    if not saved:
        flash("Upload a valid prescription file (PDF, JPG, PNG, or WEBP).", "danger")
        return redirect(url_for("marketplace_product", product_id=product.id))
    filename, path = saved
    prescription = MarketplacePrescription(
        patient_id=session["user_id"], seller_id=product.seller_id, product_id=product.id,
        filename=filename, file_path=path, verification_status="pending",
    )
    admin_db.session.add(prescription)
    admin_db.session.commit()
    flash("Prescription submitted. The verified pharmacist must review it before ordering.", "success")
    return redirect(url_for("marketplace_product", product_id=product.id))


@app.route("/marketplace/product/<int:product_id>/order", methods=["POST"])
@login_required
def marketplace_order(product_id):
    product = admin_db.session.get(MedicineProduct, product_id)
    if not product or not product.seller.is_active_verified or not product.can_order:
        flash("This medicine is not currently available for ordering.", "danger")
        return redirect(url_for("marketplace"))
    try:
        quantity = int(request.form.get("quantity", 1))
    except ValueError:
        quantity = 0
    if quantity < 1 or quantity > product.stock:
        flash("Choose a valid quantity within current stock.", "danger")
        return redirect(url_for("marketplace_product", product_id=product.id))
    prescription = None
    authored_prescription = None
    if product.prescription_required:
        authored_id = request.form.get("authored_prescription_id", type=int)
        if authored_id:
            authored_prescription = admin_db.session.get(Prescription, authored_id)
            if (
                not authored_prescription
                or authored_prescription.patient_id != session["user_id"]
                or not authored_prescription.medicines
            ):
                authored_prescription = None
        if not authored_prescription:
            prescription_id = request.form.get("prescription_id", type=int)
            prescription = admin_db.session.get(MarketplacePrescription, prescription_id) if prescription_id else None
        if not authored_prescription and (
            not prescription
            or prescription.patient_id != session["user_id"]
            or prescription.product_id != product.id
            or prescription.verification_status != "approved"
        ):
            flash("An approved prescription is required before ordering this medicine.", "warning")
            return redirect(url_for("marketplace_product", product_id=product.id))
    product.stock -= quantity
    order = MedicineOrder(
        order_number=f"MED-{datetime.utcnow():%Y%m%d}-{uuid.uuid4().hex[:8].upper()}",
        patient_id=session["user_id"], seller_id=product.seller_id,
        prescription_id=authored_prescription.id if authored_prescription else None,
        prescription_submission_id=prescription.id if prescription else None,
        order_status="placed",
        prescription_verification_status="approved" if (prescription or authored_prescription) else "not_required",
        total_amount=float(product.price) * quantity,
    )
    order.items.append(MedicineOrderItem(product_id=product.id, quantity=quantity, price=product.price))
    admin_db.session.add(order)
    admin_db.session.flush()
    if authored_prescription:
        admin_db.session.add(PrescriptionOrderProof(
            prescription_id=authored_prescription.id,
            patient_id=session["user_id"],
            seller_id=product.seller_id,
            product_id=product.id,
            order_id=order.id,
            prescription_reference=authored_prescription.prescription_number,
        ))
    admin_db.session.commit()
    flash(f"Order {order.order_number} placed successfully.", "success")
    return redirect(url_for("my_medicine_orders"))


@app.route("/my-medicine-orders")
@login_required
def my_medicine_orders():
    orders = admin_db.session.query(MedicineOrder).filter_by(patient_id=session["user_id"]).order_by(MedicineOrder.created_at.desc()).all()
    return render_template("my_medicine_orders.html", orders=orders)


@app.route("/marketplace/prescriptions/<int:prescription_id>/file")
@seller_login_required
def seller_prescription_file(prescription_id):
    prescription = admin_db.session.get(MarketplacePrescription, prescription_id)
    seller = admin_db.session.get(PharmacyCompany, session["seller_id"])
    if not prescription or prescription.seller_id != seller.id:
        abort(403)
    return send_file(prescription.file_path, as_attachment=False, download_name="prescription")


@app.route("/pharmacy/orders/<int:order_id>/authored-prescription")
@verified_seller_required
def seller_authored_prescription_proof(order_id):
    """Show only the order-scoped proof, not the patient's clinical record."""
    seller = admin_db.session.get(PharmacyCompany, session["seller_id"])
    order = admin_db.session.get(MedicineOrder, order_id)
    proof = order.authored_prescription_proof if order else None
    if not order or order.seller_id != seller.id or not proof:
        abort(403)
    return render_template("prescription_order_proof.html", order=order, proof=proof)


@app.route("/admin/sellers")
@admin_panel_login_required
def admin_sellers():
    status = request.args.get("status", "").strip()
    search = request.args.get("search", "").strip()
    query = admin_db.session.query(PharmacyCompany)
    if status:
        query = query.filter_by(status=status)
    if search:
        term = f"%{search}%"
        query = query.filter(
            (PharmacyCompany.company_name.ilike(term)) |
            (PharmacyCompany.email.ilike(term)) |
            (PharmacyCompany.drug_license_number.ilike(term))
        )
    sellers = query.order_by(PharmacyCompany.created_at.desc()).all()
    counts = {s: admin_db.session.query(PharmacyCompany).filter_by(status=s).count() for s in ("pending", "under_review", "approved", "rejected", "suspended")}
    return render_template("admin/sellers.html", sellers=sellers, status=status, search=search, counts=counts)


@app.route("/admin/sellers/<int:seller_id>")
@admin_panel_login_required
def admin_seller_detail(seller_id):
    seller = admin_db.session.get(PharmacyCompany, seller_id)
    if not seller:
        return "Seller not found", 404
    audits = admin_db.session.query(MarketplaceAuditLog).filter_by(object_type="seller", object_id=seller.id).order_by(MarketplaceAuditLog.created_at.desc()).all()
    verification_map = {
        record.document_id: record
        for record in admin_db.session.query(DocumentVerification).filter_by(
            owner_type="seller", owner_id=seller.id
        ).all()
    }
    return render_template("admin/seller_detail.html", seller=seller, audits=audits, verification_map=verification_map)


@app.route("/admin/sellers/<int:seller_id>/status/<new_status>", methods=["POST"])
@admin_panel_login_required
def admin_seller_status(seller_id, new_status):
    if new_status not in ("under_review", "approved", "rejected", "suspended"):
        abort(404)
    seller = admin_db.session.get(PharmacyCompany, seller_id)
    if not seller:
        abort(404)
    old_seller_status = seller.status
    if new_status == "approved" and seller.license_expiry_date and seller.license_expiry_date < datetime.utcnow().date():
        flash("This seller's drug licence is expired and cannot be approved.", "error")
        return redirect(url_for("admin_seller_detail", seller_id=seller.id))
    records = admin_db.session.query(DocumentVerification).filter_by(
        owner_type="seller", owner_id=seller.id
    ).all()
    if new_status == "approved" and records and not all(
        record.final_status == "admin_approved" for record in records
    ):
        flash("Review and approve every seller document in AI Document Verification first.", "warning")
        return redirect(url_for("admin_ai_verification", owner_type="seller", search=seller.company_name))
    note = request.form.get("reason", "").strip()
    if new_status == "rejected" and records:
        for record in records:
            _apply_verification_decision(record, "reject", note)
    seller.status = new_status
    seller.review_note = note or None
    seller.verified_at = datetime.utcnow() if new_status == "approved" else None
    seller.verified_by = session.get("admin_id") if new_status == "approved" else None
    if new_status == "approved" and seller.email and old_seller_status != "approved":
        _send_verification_decision_email("seller", seller, "approved")
        for record in records:
            record.email_sent = True
    _marketplace_audit(f"seller_{new_status}", "seller", seller.id, seller.review_note)
    admin_db.session.commit()
    flash(f"Seller status updated to {seller.status_label}.", "success")
    return redirect(url_for("admin_seller_detail", seller_id=seller.id))


@app.route("/admin/sellers/documents/<int:document_id>/status/<new_status>", methods=["POST"])
@admin_panel_login_required
def admin_document_status(document_id, new_status):
    if new_status not in ("verified", "rejected"):
        abort(404)
    document = admin_db.session.get(PharmacyDocument, document_id)
    if not document:
        abort(404)
    verification = admin_db.session.query(DocumentVerification).filter_by(
        owner_type="seller", document_id=document.id
    ).order_by(DocumentVerification.id.desc()).first()
    if verification:
        flash("Use AI Document Verification to record the final document decision.", "warning")
        return redirect(url_for("admin_ai_verification_detail", verification_id=verification.id))
    document.verification_status = new_status
    document.verified_by = session.get("admin_id")
    document.verified_at = datetime.utcnow()
    _marketplace_audit(f"document_{new_status}", "document", document.id, request.form.get("reason", "").strip() or None)
    admin_db.session.commit()
    return redirect(url_for("admin_seller_detail", seller_id=document.pharmacy_id))


@app.route("/admin/pharmacists/<int:pharmacist_id>/status/<new_status>", methods=["POST"])
@admin_panel_login_required
def admin_pharmacist_status(pharmacist_id, new_status):
    if new_status not in ("verified", "rejected", "expired"):
        abort(404)
    pharmacist = admin_db.session.get(Pharmacist, pharmacist_id)
    if not pharmacist:
        abort(404)
    pharmacist.verification_status = new_status
    pharmacist.review_note = request.form.get("reason", "").strip() or None
    pharmacist.verified_by = session.get("admin_id")
    pharmacist.verified_at = datetime.utcnow()
    _marketplace_audit(f"pharmacist_{new_status}", "pharmacist", pharmacist.id, pharmacist.review_note)
    admin_db.session.commit()
    return redirect(url_for("admin_seller_detail", seller_id=pharmacist.pharmacy_id))


@app.route("/admin/marketplace/products")
@admin_panel_login_required
def admin_products():
    status = request.args.get("status", "").strip()
    search = request.args.get("search", "").strip()
    query = admin_db.session.query(MedicineProduct).join(PharmacyCompany)
    if status:
        query = query.filter(MedicineProduct.status == status)
    if search:
        term = f"%{search}%"
        query = query.filter((MedicineProduct.medicine_name.ilike(term)) | (PharmacyCompany.company_name.ilike(term)))
    products = query.order_by(MedicineProduct.created_at.desc()).all()
    return render_template("admin/products.html", products=products, status=status, search=search)


@app.route("/admin/marketplace/products/<int:product_id>/status/<new_status>", methods=["POST"])
@admin_panel_login_required
def admin_product_status(product_id, new_status):
    if new_status not in ("approved", "rejected", "suspended", "recalled"):
        abort(404)
    product = admin_db.session.get(MedicineProduct, product_id)
    if not product:
        abort(404)
    product.status = new_status
    reason = request.form.get("reason", "").strip() or None
    if new_status == "recalled":
        admin_db.session.add(Recall(product_id=product.id, batch_number=product.batch_number, reason=reason or "Admin recall"))
    _marketplace_audit(f"product_{new_status}", "product", product.id, reason)
    admin_db.session.commit()
    flash("Product moderation decision saved.", "success")
    return redirect(url_for("admin_products"))


@app.route("/admin/marketplace/documents/<int:document_id>/file")
@admin_panel_login_required
def admin_marketplace_document(document_id):
    document = admin_db.session.get(PharmacyDocument, document_id)
    if not document:
        document = admin_db.session.get(PharmacistDocument, document_id)
    if not document:
        abort(404)
    return send_file(document.file_path, as_attachment=False, download_name=document.filename)


@app.route("/admin/marketplace/pharmacist-documents/<int:document_id>/file")
@admin_panel_login_required
def admin_pharmacist_document(document_id):
    document = admin_db.session.get(PharmacistDocument, document_id)
    if not document:
        abort(404)
    return send_file(document.file_path, as_attachment=False, download_name=document.filename)


@app.route("/pharmacy/orders/<int:order_id>/status/<new_status>", methods=["POST"])
@verified_seller_required
def seller_order_status(order_id, new_status):
    if new_status not in ("processing", "shipped", "completed", "cancelled"):
        abort(404)
    seller = admin_db.session.get(PharmacyCompany, session["seller_id"])
    order = admin_db.session.get(MedicineOrder, order_id)
    if not order or order.seller_id != seller.id:
        abort(403)
    if order.prescription_verification_status == "rejected" and new_status != "cancelled":
        flash("A rejected prescription order cannot be fulfilled.", "danger")
        return redirect(url_for("seller_orders"))
    order.order_status = new_status
    admin_db.session.commit()
    flash("Order status updated.", "success")
    return redirect(url_for("seller_orders"))


@app.route("/admin/marketplace/reports")
@admin_panel_login_required
def admin_marketplace_reports():
    reports = admin_db.session.query(ProductReport).join(MedicineProduct).order_by(ProductReport.created_at.desc()).all()
    return render_template("admin/reports.html", reports=reports)


@app.route("/admin/marketplace/reports/<int:report_id>/<action>", methods=["POST"])
@admin_panel_login_required
def admin_marketplace_report_action(report_id, action):
    if action not in ("resolve", "dismiss"):
        abort(404)
    report = admin_db.session.get(ProductReport, report_id)
    if not report:
        abort(404)
    report.status = "resolved" if action == "resolve" else "dismissed"
    report.resolved_at = datetime.utcnow()
    _marketplace_audit(f"report_{action}", "report", report.id, request.form.get("reason", "").strip() or None)
    admin_db.session.commit()
    flash("Product report updated.", "success")
    return redirect(url_for("admin_marketplace_reports"))


def _resume_pending_verifications():
    """Recover jobs left pending by a process restart without restarting on page refresh."""
    try:
        with app.app_context():
            pending_ids = [
                record.id
                for record in admin_db.session.query(DocumentVerification).filter(
                    DocumentVerification.ai_status.in_(["pending_ai_review", "ai_failed"])
                ).all()
            ]
            for verification_id in pending_ids:
                _queue_document_verification(verification_id)
    except Exception as exc:
        app.logger.warning("Pending verification recovery skipped: %s", exc)


try:
    _resume_pending_verifications()
except Exception as _resume_error:
    app.logger.warning("Verification recovery unavailable: %s", _resume_error)


@app.route("/admin/emergency-dispatch")
@admin_panel_login_required
def admin_emergency_dispatch():
    case_statuses = ACTIVE_EMERGENCY_STATUSES + (
        "escalated", "no_doctor_available", "searching"
    )
    cases = admin_db.session.query(EmergencyRequest).filter(
        EmergencyRequest.status.in_(case_statuses)
    ).order_by(EmergencyRequest.updated_at.desc()).limit(100).all()
    case_rows = [
        (case, admin_db.session.get(Doctor, case.current_doctor_id)
         if case.current_doctor_id else None)
        for case in cases
    ]
    opted_in = admin_db.session.query(Doctor).filter_by(
        emergency_duty_opt_in=True
    ).order_by(Doctor.full_name).all()
    duty_rows = []
    for doctor in opted_in:
        eligible, reason = _doctor_is_on_emergency_duty(doctor)
        location = admin_db.session.get(DoctorLiveLocation, doctor.id)
        duty_rows.append({
            "doctor": doctor,
            "eligible": eligible,
            "reason": reason,
            "location_fresh": _doctor_location_is_fresh(location),
            "location_updated_at": (
                local_datetime(location.updated_at)
                if _doctor_location_is_fresh(location) else None
            ),
        })
    return render_template(
        "admin/emergency_dispatch.html",
        case_rows=case_rows,
        duty_rows=duty_rows,
        csrf_token=_review_csrf_token(),
    )


@app.route("/admin/emergency/<int:request_id>/reassign", methods=["POST"])
@admin_panel_login_required
def admin_reassign_emergency(request_id):
    if not _valid_review_csrf_token(request.form.get("csrf_token", "")):
        abort(400)
    emergency = admin_db.session.query(EmergencyRequest).filter(
        EmergencyRequest.id == request_id,
        EmergencyRequest.status.in_(
            ("escalated", "no_doctor_available", "searching")
        ),
    ).with_for_update().first_or_404()
    emergency.status = "searching"
    _record_emergency_event(
        emergency,
        "searching",
        "Administrator requested a new search among currently eligible doctors.",
        actor_type="admin",
        actor_id=session.get("admin_id"),
    )
    sent = _dispatch_emergency_request(
        emergency,
        actor_type="admin",
        actor_id=session.get("admin_id"),
    )
    admin_db.session.commit()
    flash(
        "The next eligible doctor was notified."
        if sent else "No eligible doctor with a recent on-duty location is available.",
        "success" if sent else "warning",
    )
    return redirect(url_for("admin_emergency_dispatch"))


register_wellness_routes(
    app,
    admin_db,
    WellnessCategory,
    WellnessArticle,
    WellnessQuizQuestion,
    login_required,
    admin_panel_login_required,
)


if not app.extensions.get("emergency_escalation_worker"):
    escalation_thread = threading.Thread(
        target=_emergency_escalation_worker,
        name="emergency-escalation",
        daemon=True,
    )
    escalation_thread.start()
    app.extensions["emergency_escalation_worker"] = escalation_thread


if __name__ == "__main__":
    init_db()
    with app.app_context():
        admin_db.create_all()
        seed_admin_panel()
        seed_wellness_content()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)