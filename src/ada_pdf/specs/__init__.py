"""Registry of available form specs."""

from ada_pdf.spec import FormSpec
from ada_pdf.specs.user_information import USER_INFORMATION

REGISTRY: dict[str, FormSpec] = {
    USER_INFORMATION.id: USER_INFORMATION,
}
