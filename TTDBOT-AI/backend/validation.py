"""Validation and duplicate-detection logic for pilgrim records and preferences."""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Optional

from .config import VALID_GENDERS, VALID_ID_TYPES


class ValidationError(ValueError):
    """Raised when pilgrim or preference input fails validation."""

    def __init__(self, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.field = field


def normalize_name(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip())


def normalize_id_number(id_number: str) -> str:
    return re.sub(r"[\s-]+", "", (id_number or "").strip()).upper()


def validate_pilgrim_payload(data: dict[str, Any], partial: bool = False) -> tuple[dict[str, Any], list[str]]:
    """Validate and clean pilgrim input. Returns (cleaned_data, warnings)."""
    cleaned: dict[str, Any] = {}
    warnings: list[str] = []

    if not partial or "full_name" in data:
        name = normalize_name(str(data.get("full_name", "")))
        if len(name) < 2:
            raise ValidationError("Full name must be at least 2 characters.", field="full_name")
        if len(name) > 120:
            raise ValidationError("Full name must be 120 characters or fewer.", field="full_name")
        cleaned["full_name"] = name

    if not partial or "age" in data:
        raw_age = data.get("age")
        if raw_age is None or raw_age == "":
            raise ValidationError("Age is required.", field="age")
        try:
            age = int(raw_age)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Age must be a whole number.", field="age") from exc
        if age < 0 or age > 120:
            raise ValidationError("Age must be between 0 and 120.", field="age")
        if age < 12:
            warnings.append("Children under 12 do not require a separate ₹300 Special Entry Darshan ticket; carry age proof.")
        cleaned["age"] = age

    if not partial or "gender" in data:
        gender_raw = str(data.get("gender", "")).strip()
        match = next((g for g in VALID_GENDERS if g.lower() == gender_raw.lower()), None)
        if not match:
            raise ValidationError(
                f"Gender must be one of: {', '.join(VALID_GENDERS)}.",
                field="gender",
            )
        cleaned["gender"] = match

    if not partial or "id_type" in data:
        id_type_raw = str(data.get("id_type", "")).strip()
        match = next((t for t in VALID_ID_TYPES if t.lower() == id_type_raw.lower()), None)
        if not match:
            # Friendly aliases
            alias_map = {
                "aadhaar": "Aadhaar Card",
                "aadhar": "Aadhaar Card",
                "aadhar card": "Aadhaar Card",
                "pan": "PAN Card",
                "voter": "Voter ID",
                "dl": "Driving Licence",
                "driving license": "Driving Licence",
                "passport": "Passport",
            }
            match = alias_map.get(id_type_raw.lower())
        if not match:
            raise ValidationError(
                f"ID document type must be one of: {', '.join(VALID_ID_TYPES)}.",
                field="id_type",
            )
        cleaned["id_type"] = match

    if not partial or "id_number" in data:
        id_num = str(data.get("id_number") or "").strip()
        if len(id_num) > 64:
            raise ValidationError("ID number must be 64 characters or fewer.", field="id_number")
        cleaned["id_number"] = id_num
        effective_type = cleaned.get("id_type") or data.get("id_type")
        if id_num and effective_type:
            hint = check_id_format_warning(str(effective_type), id_num)
            if hint:
                warnings.append(hint)

    for opt_field, max_len in (("gothram", 80), ("phone", 24), ("email", 120), ("notes", 300)):
        if not partial or opt_field in data:
            val = str(data.get(opt_field) or "").strip()
            if len(val) > max_len:
                raise ValidationError(f"{opt_field.capitalize()} must be {max_len} characters or fewer.", field=opt_field)
            if opt_field == "email" and val and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", val):
                raise ValidationError("Email address format looks invalid.", field="email")
            cleaned[opt_field] = val

    if not partial or "family_group_id" in data:
        fg = data.get("family_group_id")
        if fg is None or fg == "" or fg == 0:
            cleaned["family_group_id"] = None
        else:
            try:
                cleaned["family_group_id"] = int(fg)
            except (TypeError, ValueError) as exc:
                raise ValidationError("Invalid family group selection.", field="family_group_id") from exc

    return cleaned, warnings


def check_id_format_warning(id_type: str, id_number: str) -> Optional[str]:
    """Non-blocking format advisory so users catch typos before booking day."""
    norm = normalize_id_number(id_number)
    if id_type == "Aadhaar Card" and not re.fullmatch(r"\d{12}", norm):
        return "Aadhaar Card numbers are normally 12 digits. Please double-check."
    if id_type == "PAN Card" and not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", norm):
        return "PAN numbers are normally 10 characters (e.g. ABCDE1234F). Please double-check."
    if id_type == "Passport" and not (6 <= len(norm) <= 12 and norm.isalnum()):
        return "Passport numbers are normally 6–12 alphanumeric characters. Please double-check."
    return None


def validate_group_name(name: str) -> str:
    clean = normalize_name(name)
    if len(clean) < 1:
        raise ValidationError("Family group name cannot be empty.", field="name")
    if len(clean) > 80:
        raise ValidationError("Family group name must be 80 characters or fewer.", field="name")
    return clean


def validate_date_str(value: Optional[str], field_name: str) -> str:
    if not value or not str(value).strip():
        return ""
    s = str(value).strip()
    try:
        date.fromisoformat(s)
    except ValueError as exc:
        raise ValidationError(f"{field_name} must be in YYYY-MM-DD format.", field=field_name) from exc
    return s


def validate_preferences(data: dict[str, Any]) -> dict[str, str]:
    return {
        "primary_date": validate_date_str(data.get("primary_date"), "primary_date"),
        "secondary_date": validate_date_str(data.get("secondary_date"), "secondary_date"),
        "third_date": validate_date_str(data.get("third_date"), "third_date"),
        "preferred_slot": str(data.get("preferred_slot") or "").strip()[:80],
        "backup_slot": str(data.get("backup_slot") or "").strip()[:80],
        "notes": str(data.get("notes") or "").strip()[:300],
    }
