"""PDF backend selection for the CLI and web service."""

import os
from shutil import which

from .util.pandoc_wrapper import pdf_engine

#: The PDF backends the CLI can pick. LaTeX renders through pandoc and the
#: Eisvogel template, WeasyPrint through the bundled print template.
PDF_BACKENDS = ("latex", "weasyprint")

#: The environment variable that the deployments set to pick the PDF backend.
#: The `--pdf-backend` flag wins over it.
PDF_BACKEND_ENV = "PDF_BACKEND"


class InvalidBackendError(ValueError):
    """The environment names a PDF backend that the renderer does not know."""


def resolve_pdf_backend(flag: str | None) -> str:
    """Return the PDF backend that a PDF render uses.

    The `--pdf-backend` flag wins over the `PDF_BACKEND` environment
    variable. Without both, the backend is WeasyPrint.

    :param flag: Value of the `--pdf-backend` flag, or None when the flag is
        absent.
    :returns: One of :data:`PDF_BACKENDS`.
    :raises InvalidBackendError: if the environment names an unknown backend.
    """
    if flag is not None:
        return flag
    from_env = os.environ.get(PDF_BACKEND_ENV)
    if from_env:
        if from_env not in PDF_BACKENDS:
            known = ", ".join(PDF_BACKENDS)
            raise InvalidBackendError(f"Invalid {PDF_BACKEND_ENV}: {from_env!r}. Choose one of: {known}")
        return from_env
    return "weasyprint"


class LatexUnavailableError(RuntimeError):
    """The selected LaTeX backend is missing a required tool."""


def require_latex_tools() -> None:
    """Check for the configured TeX engine and the LaTeX filter on PATH.

    :raises LatexUnavailableError: if either tool is missing.
    """
    missing = [tool for tool in (pdf_engine(), "pandoc-latex-environment") if which(tool) is None]
    if missing:
        raise LatexUnavailableError(
            f"LaTeX PDF tools are missing: {', '.join(missing)}. "
            "For container use, run 'make build-latex' and select RENDERKNECHT_IMAGE=renderknecht:latex. "
            "For local use, install the renderknecht[latex] extra, a TeX engine, and the Eisvogel template."
        )
