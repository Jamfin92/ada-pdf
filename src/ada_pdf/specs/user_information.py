"""Generic user-information form template."""

from ada_pdf.spec import Field, FieldType, FormSpec, Section

USER_INFORMATION = FormSpec(
    id="user_information",
    title="User Information Form",
    lang="en-US",
    intro="Complete all sections. Required fields are marked.",
    sections=(
        Section(
            id="personal",
            title="Personal Information",
            fields=(
                Field("first_name", "First name", required=True),
                Field("last_name", "Last name", required=True),
                Field("middle_name", "Middle name"),
                Field("suffix", "Suffix", hint="e.g. Jr., III"),
                Field(
                    "date_of_birth",
                    "Date of birth",
                    type=FieldType.DATE,
                    hint="MM/DD/YYYY",
                    required=True,
                ),
                Field("preferred_name", "Preferred name"),
            ),
        ),
        Section(
            id="contact",
            title="Contact Information",
            fields=(
                Field("email", "Email address", required=True),
                Field("phone", "Phone number", hint="555-555-5555", required=True),
                Field(
                    "ok_voicemail",
                    "OK to leave a voicemail",
                    type=FieldType.CHECKBOX,
                    width=2,
                ),
                Field(
                    "ok_email",
                    "OK to contact by email",
                    type=FieldType.CHECKBOX,
                    width=2,
                ),
            ),
        ),
        Section(
            id="address",
            title="Address",
            fields=(
                Field("street_address", "Street address", width=2, required=True),
                Field("unit", "Apartment or unit"),
                Field("city", "City", required=True),
                Field("state", "State", hint="two-letter code", required=True),
                Field("zip", "ZIP code", required=True),
            ),
        ),
        Section(
            id="emergency",
            title="Emergency Contact",
            fields=(
                Field("emergency_name", "Contact name", required=True),
                Field("emergency_relationship", "Relationship"),
                Field(
                    "emergency_phone",
                    "Contact phone",
                    hint="555-555-5555",
                    required=True,
                ),
                Field("emergency_email", "Contact email"),
            ),
        ),
    ),
)
