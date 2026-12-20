# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Shared Studio project, import, and FilmInfo constraints."""

FIRST_CUSTOM_UID = 93
FIRST_CUSTOM_NATIVE_UID = 85
MAX_SELECTED_FILMS = 101  # The native category count label table ends at 101.
MAX_CUSTOM_FILMS = 101
MAX_ISOLATED_FILMS = 256 - FIRST_CUSTOM_NATIVE_UID
MAX_CUSTOM_UID = FIRST_CUSTOM_UID + MAX_CUSTOM_FILMS - 1
MAX_NOTES_UNITS = 4000
MAX_CUBE_BYTES = 24 * 1024 * 1024


class ProjectError(ValueError):
    def __init__(self, message, status=400, code=None):
        super().__init__(message)
        self.status = status
        self.code = code


def require(condition, message, status=400):
    if not condition:
        raise ProjectError(message, status)
