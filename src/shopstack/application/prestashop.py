"""PrestaShop-specific distribution and artifact helpers."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from shopstack.application.errors import BuildError


def artifact_image_name(organisation_id: str, project_id: str, version: str) -> str:
    """Return the deterministic immutable artifact image name."""
    return f"shopstack-app-{organisation_id}-{project_id}:{version}"


def render_artifact_dockerfile(base_image: str) -> str:
    """Render a deterministic Dockerfile layering the application onto ``base_image``."""
    return (
        f"FROM {base_image}\n"
        "RUN a2enmod rewrite \\\n"
        "    && printf '%s\\n' \\\n"
        "        '<Directory /var/www/html>' \\\n"
        "        '    AllowOverride All' \\\n"
        "        '</Directory>' \\\n"
        "        > /etc/apache2/conf-available/shopstack.conf \\\n"
        "    && a2enconf shopstack\n"
        "COPY . /var/www/html/\n"
        "WORKDIR /var/www/html\n"
        "EXPOSE 80\n"
    )


def extract_distribution(release_zip: Path, context_dir: Path) -> None:
    """Extract a PrestaShop release zip into a flat build context directory.

    PrestaShop publishes a wrapper zip containing an installer ``index.php`` and
    a nested ``prestashop.zip`` with the actual application. This function flattens
    the nested application into ``context_dir`` and overlays the installer entry
    point so the artifact is ready to run without a runtime unzip step.
    """
    release_dir = release_zip.parent / "release"
    release_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(release_zip) as archive:
        archive.extractall(release_dir)

    nested_zip = release_dir / "prestashop.zip"
    if not nested_zip.exists():
        raise BuildError("release archive does not contain prestashop.zip")

    context_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(nested_zip) as archive:
        archive.extractall(context_dir)

    installer = release_dir / "index.php"
    if installer.exists():
        shutil.copy2(installer, context_dir / "index.php")
    landing = release_dir / "Install_PrestaShop.html"
    if landing.exists():
        shutil.copy2(landing, context_dir / "Install_PrestaShop.html")
