"""Shapes of the JSON bodies the API accepts, with validation."""

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app import config

# One plain address only: no spaces, commas or angle brackets.
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+$")


def clean_email(value: str) -> str:
    value = value.strip()
    if len(value) > config.EMAIL_MAX or not EMAIL_PATTERN.match(value):
        raise ValueError("Please enter a valid email address.")
    return value


def in_allowed_domain(domain: str) -> bool:
    """Is this the university's domain (ALLOWED_EMAIL_DOMAINS) or a subdomain of it?
    No list means every domain is allowed."""
    domain = domain.lower()
    return not config.ALLOWED_EMAIL_DOMAINS or any(
        domain == allowed or domain.endswith("." + allowed) for allowed in config.ALLOWED_EMAIL_DOMAINS)


def clean_university_email(value: str) -> str:
    """A valid address, in lower case, from an allowed domain."""
    value = clean_email(value).lower()
    if not in_allowed_domain(value.rsplit("@", 1)[1]):
        raise ValueError("Please use your university email address.")
    return value


def clean_name(value: str, problem: str) -> str:
    """A name without extra spaces, not empty and not too long."""
    value = " ".join(value.split())
    if not value:
        raise ValueError(problem)
    if len(value) > config.NAME_MAX:
        raise ValueError(f"The name is too long (max {config.NAME_MAX} characters).")
    return value


def clean_text(value: str, problem: str) -> str:
    """Shared check for messages: not empty, not longer than the limit."""
    value = value.strip()
    if not value:
        raise ValueError(problem)
    if len(value) > config.MESSAGE_MAX:
        raise ValueError(f"The text is too long (max {config.MESSAGE_MAX} characters).")
    return value


def check_new_password(value: str) -> str:
    """Length is what makes a password strong, so only the length is checked."""
    if len(value) < config.PASSWORD_MIN:
        raise ValueError(f"The password must have at least {config.PASSWORD_MIN} characters.")
    if len(value) > config.PASSWORD_MAX:
        raise ValueError(f"The password is too long (max {config.PASSWORD_MAX} characters).")
    return value


class RequestIn(BaseModel):
    """A new request of a signed-in student: subject, description and optional supporting
    information. Name and email come from the account. The category is NOT sent - the AI decides it.
    sendUnclear: the student saw that the description does not look like real words and sends it anyway."""
    subject: str
    problem: str
    details: str | None = None
    sendUnclear: bool = False

    @field_validator("subject")
    @classmethod
    def check_subject(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Please enter a subject.")
        if len(value) > config.SUBJECT_MAX:
            raise ValueError(f"The subject is too long (max {config.SUBJECT_MAX} characters).")
        return value

    @field_validator("problem")
    @classmethod
    def check_problem(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Please describe your problem.")
        if len(value) < config.PROBLEM_MIN:
            raise ValueError("Please describe your problem in a little more detail.")
        if len(value) > config.PROBLEM_MAX:
            raise ValueError(f"The description is too long (max {config.PROBLEM_MAX} characters).")
        return value

    @field_validator("details")
    @classmethod
    def check_details(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        if len(value) > config.DETAILS_MAX:
            raise ValueError(f"The additional details are too long (max {config.DETAILS_MAX} characters).")
        return value or None


class StudentRegisterIn(BaseModel):
    """A new student account. Creating it means agreeing to the processing of personal data."""
    name: str
    email: str
    password: str
    # validate_default: a body that leaves the field out is refused as well
    consent: bool = Field(default=False, validate_default=True)

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        return clean_name(value, "Please enter your name.")

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return clean_university_email(value)

    @field_validator("password")
    @classmethod
    def check_password(cls, value: str) -> str:
        return check_new_password(value)

    @field_validator("consent")
    @classmethod
    def check_consent(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("Please agree to the processing of your personal data.")
        return value


class GoogleRegisterIn(BaseModel):
    """A new student account after signing in with Google: the email comes from Google,
    the student checks the name and agrees to the processing of personal data."""
    name: str
    consent: bool = Field(default=False, validate_default=True)

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        return clean_name(value, "Please enter your name.")

    @field_validator("consent")
    @classmethod
    def check_consent(cls, value: bool) -> bool:
        return StudentRegisterIn.check_consent(value)


class LoginIn(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return value.strip().lower()[:config.EMAIL_MAX]


class ForgotPasswordIn(BaseModel):
    """"I forgot my password": the email of a student or of a staff account."""
    email: str
    account: Literal["student", "staff"] = "student"

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return clean_email(value).lower()


class EmailIn(BaseModel):
    """Only an email: "send the confirmation link again"."""
    email: str

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return value.strip().lower()[:config.EMAIL_MAX]


class ResetTokenIn(BaseModel):
    """The secret from a link for a forgotten password."""
    token: str = Field(max_length=100)


class ResetPasswordIn(ResetTokenIn):
    password: str

    @field_validator("password")
    @classmethod
    def check_password(cls, value: str) -> str:
        return check_new_password(value)


class StudentPatch(BaseModel):
    """What an admin can change in a student account: switch it off or on."""
    active: bool


class PasswordIn(BaseModel):
    """A person replaces their own password."""
    current: str
    new: str

    @field_validator("new")
    @classmethod
    def check_new(cls, value: str) -> str:
        return check_new_password(value)


class AccountIn(BaseModel):
    """A new account, created by an admin. isAdmin = sees every department and manages accounts."""
    name: str
    email: str
    department: str | None = None
    isAdmin: bool = False

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        return clean_name(value, "Please enter the name of the person.")

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return clean_email(value).lower()

    @field_validator("department")
    @classmethod
    def check_department(cls, value: str | None) -> str | None:
        if value is not None and value not in config.DEPARTMENTS:
            raise ValueError("Choose a department from the list.")
        return value


class AccountPatch(BaseModel):
    """Changes an admin can make to an account. A field that is left out stays as it is."""
    name: str | None = None
    department: str | None = None
    isAdmin: bool | None = None
    active: bool | None = None

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str | None) -> str | None:
        return None if value is None else clean_name(value, "Please enter the name of the person.")

    @field_validator("department")
    @classmethod
    def check_department(cls, value: str | None) -> str | None:
        return AccountIn.check_department(value)


class RequestPatch(BaseModel):
    """Changes a department can make. Every field is optional."""
    status: str | None = None
    priority: str | None = None
    department: str | None = None


class AssignIn(BaseModel):
    """Who owns the request from now on. staffId null = nobody."""
    staffId: int | None = None


class MessageIn(BaseModel):
    """A message of the student in the conversation (also used to reopen a request)."""
    body: str

    @field_validator("body")
    @classmethod
    def check_body(cls, value: str) -> str:
        return clean_text(value, "Please write a message.")


class StaffMessageIn(BaseModel):
    """An answer of staff. internal = a note the student never sees."""
    body: str
    internal: bool = False
    then: str | None = None      # "wait" or "resolve"

    @field_validator("body")
    @classmethod
    def check_body(cls, value: str) -> str:
        return clean_text(value, "Please write an answer.")


class RatingIn(BaseModel):
    rating: int
    comment: str | None = None

    @field_validator("rating")
    @classmethod
    def check_rating(cls, value: int) -> int:
        if not 1 <= value <= 5:
            raise ValueError("The rating must be from 1 to 5.")
        return value

    @field_validator("comment")
    @classmethod
    def check_comment(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        if len(value) > 1000:
            raise ValueError("The comment is too long (max 1000 characters).")
        return value or None


class TemplateIn(BaseModel):
    """A ready answer. common = for all departments (only the admin can set it)."""
    title: str
    language: str
    body: str
    common: bool = False

    @field_validator("title")
    @classmethod
    def check_title(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Please give the template a title.")
        if len(value) > config.TEMPLATE_TITLE_MAX:
            raise ValueError(f"The title is too long (max {config.TEMPLATE_TITLE_MAX} characters).")
        return value

    @field_validator("language")
    @classmethod
    def check_language(cls, value: str) -> str:
        if value not in config.LANGUAGES:
            raise ValueError("Choose English, Russian or Kazakh.")
        return value

    @field_validator("body")
    @classmethod
    def check_body(cls, value: str) -> str:
        return clean_text(value, "Please write the text of the template.")


class FaqIn(BaseModel):
    """An answer to a frequent question, written by staff."""
    category: str
    language: str
    question: str
    answer: str
    published: bool = True

    @field_validator("category")
    @classmethod
    def check_category(cls, value: str) -> str:
        if value not in config.CATEGORIES:
            raise ValueError("Choose a category from the list.")
        return value

    @field_validator("language")
    @classmethod
    def check_language(cls, value: str) -> str:
        if value not in config.LANGUAGES:
            raise ValueError("Choose English, Russian or Kazakh.")
        return value

    @field_validator("question")
    @classmethod
    def check_question(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Please write the question.")
        if len(value) > config.FAQ_QUESTION_MAX:
            raise ValueError(f"The question is too long (max {config.FAQ_QUESTION_MAX} characters).")
        return value

    @field_validator("answer")
    @classmethod
    def check_answer(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Please write the answer.")
        if len(value) > config.FAQ_ANSWER_MAX:
            raise ValueError(f"The answer is too long (max {config.FAQ_ANSWER_MAX} characters).")
        return value


class FaqSearchIn(BaseModel):
    """Text a student typed; the server answers with similar FAQ entries. Nothing is stored."""
    text: str
    limit: int = config.FAQ_SUGGEST_LIMIT

    @field_validator("text")
    @classmethod
    def check_text(cls, value: str) -> str:
        return value.strip()[:config.PROBLEM_MAX]

    @field_validator("limit")
    @classmethod
    def check_limit(cls, value: int) -> int:
        return max(1, min(value, 20))


class FaqFeedbackIn(BaseModel):
    helpful: bool
    source: str = "faq"       # "form" = pressed under the request form, "faq" = on the FAQ page

    @field_validator("source")
    @classmethod
    def check_source(cls, value: str) -> str:
        if value not in ("faq", "form"):
            raise ValueError("Unknown source.")
        return value


class RoutingIn(BaseModel):
    """New routing rules from the Routing page (admins only). The checks are in app/routing.py."""
    rules: dict[str, str]                 # category -> department
    labels: dict[str, str]                # department -> the name people see
    triageDepartment: str                 # where uncertain requests go
    threshold: float | None = None        # None = the value chosen during training


class ClassifyIn(BaseModel):
    text: str

    @field_validator("text")
    @classmethod
    def check_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Type a request to classify.")
        return value[:config.PROBLEM_MAX]


class NextStepIn(BaseModel):
    """The next step of an example on the System check page (app/examples.py)."""
    behind: int = Field(ge=0)             # how many steps the page has seen


class SystemCheckIn(BaseModel):
    """Run the end-to-end check (app/system_check.py)."""
    defect: str | None = None             # a training defect, None = check the site as it is
