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
        "RUN apt-get update \\\n"
        "    && apt-get install -y --no-install-recommends \\\n"
        "        libcurl4-openssl-dev libfreetype6-dev libicu-dev \\\n"
        "        libjpeg62-turbo-dev libonig-dev libpng-dev libzip-dev unzip \\\n"
        "    && docker-php-ext-configure gd --with-freetype --with-jpeg \\\n"
        '    && docker-php-ext-install -j"$(nproc)" \\\n'
        "        bcmath curl gd intl mbstring mysqli pdo_mysql zip \\\n"
        "    && a2enmod rewrite \\\n"
        "    && printf '%s\\n' \\\n"
        "        '<Directory /var/www/html>' \\\n"
        "        '    AllowOverride All' \\\n"
        "        '</Directory>' \\\n"
        "        'ServerName localhost' \\\n"
        "        > /etc/apache2/conf-available/shopstack.conf \\\n"
        "    && a2enconf shopstack \\\n"
        "    && rm -rf /var/lib/apt/lists/*\n"
        "COPY .shopstack-entrypoint.sh /usr/local/bin/shopstack-entrypoint\n"
        "RUN chmod +x /usr/local/bin/shopstack-entrypoint\n"
        "COPY . /var/www/html/\n"
        "RUN rm -f /var/www/html/.shopstack-entrypoint.sh\n"
        "WORKDIR /var/www/html\n"
        "EXPOSE 80\n"
        'ENTRYPOINT ["/usr/local/bin/shopstack-entrypoint"]\n'
        'CMD ["apache2-foreground"]\n'
    )


def render_entrypoint_script() -> str:
    """Render the PrestaShop container entrypoint.

    The entrypoint waits for the database, runs the non-interactive PrestaShop
    CLI installer when an administrator password is supplied, and removes the
    installer directory after installation. It is intentionally POSIX shell and
    keeps all configuration inputs in environment variables.
    """
    return r"""#!/bin/sh
set -eu

APP_ROOT=/var/www/html
MARKER="$APP_ROOT/var/.shopstack-installed"

if [ -n "${PS_ADMIN_PASSWORD:-}" ]; then
    admin_password_length=${#PS_ADMIN_PASSWORD}
    if [ "$admin_password_length" -lt 8 ] || [ "$admin_password_length" -gt 72 ]; then
        echo "shopstack: PS_ADMIN_PASSWORD must be between 8 and 72 characters" >&2
        exit 1
    fi
fi

mkdir -p "$APP_ROOT/var" "$APP_ROOT/img" "$APP_ROOT/upload" \
    "$APP_ROOT/download" "$APP_ROOT/app/config"
chown -R www-data:www-data \
    "$APP_ROOT/var" "$APP_ROOT/img" "$APP_ROOT/upload" \
    "$APP_ROOT/download" "$APP_ROOT/app/config" 2>/dev/null || true

for theme_dir in "$APP_ROOT"/themes/*; do
    [ -d "$theme_dir" ] || continue
    mkdir -p "$theme_dir/assets/cache"
    chown -R www-data:www-data "$theme_dir/assets/cache" 2>/dev/null || true
done

php -r '
$host = getenv("DB_HOST") ?: "db";
$port = getenv("DB_PORT") ?: "3306";
$name = getenv("DB_NAME") ?: "prestashop";
$user = getenv("DB_USER") ?: "shopstack";
$pass = getenv("DB_PASSWORD") ?: "";
for ($i = 0; $i < 60; $i++) {
    try {
        new PDO("mysql:host=$host;port=$port;dbname=$name", $user, $pass);
        exit(0);
    } catch (Throwable $error) {
        sleep(2);
    }
}
fwrite(STDERR, "shopstack: database did not become reachable\n");
exit(1);
'

if [ ! -f "$MARKER" ] && [ -f "$APP_ROOT/app/config/parameters.php" ]; then
    touch "$MARKER"
fi

if [ ! -f "$MARKER" ]; then
    if [ -n "${PS_ADMIN_PASSWORD:-}" ] && [ -f "$APP_ROOT/install/index_cli.php" ]; then
        echo "shopstack: running PrestaShop CLI installation"
        php "$APP_ROOT/install/index_cli.php" \
            --step=all \
            --language="${PS_LANGUAGE:-en}" \
            --country="${PS_COUNTRY:-us}" \
            --timezone="${PS_TIMEZONE:-UTC}" \
            --domain="${PS_DOMAIN:-localhost}" \
            --db_server="${DB_HOST:-db}" \
            --db_user="${DB_USER:-shopstack}" \
            --db_password="${DB_PASSWORD}" \
            --db_name="${DB_NAME:-prestashop}" \
            --db_clear=1 \
            --db_create=0 \
            --prefix="${PS_DB_PREFIX:-ps_}" \
            --engine=InnoDB \
            --name="${PS_SHOP_NAME:-Shopstack Shop}" \
            --activity="${PS_SHOP_ACTIVITY:-0}" \
            --firstname="${PS_ADMIN_FIRSTNAME:-Admin}" \
            --lastname="${PS_ADMIN_LASTNAME:-Shopstack}" \
            --password="${PS_ADMIN_PASSWORD}" \
            --email="${PS_ADMIN_EMAIL:-admin@${PS_DOMAIN:-localhost}}" \
            --ssl="${PS_ENABLE_SSL:-0}" \
            --rewrite=1 \
            --fixtures="${PS_FIXTURES:-1}"
        mkdir -p "$APP_ROOT/var"
        touch "$MARKER"
    else
        echo "shopstack: PS_ADMIN_PASSWORD is not set; leaving the web installer available" >&2
    fi
fi

if [ -f "$MARKER" ]; then
    rm -rf "$APP_ROOT/install"
fi

exec "$@"
"""


def extract_distribution(release_zip: Path, context_dir: Path) -> None:
    """Extract a PrestaShop release zip into a flat build context directory.

    PrestaShop publishes a wrapper zip containing an extraction/installer
    ``index.php`` and a nested ``prestashop.zip`` with the actual application.
    This function flattens the nested application into ``context_dir``. The
    nested application's ``index.php`` front controller is preserved; the outer
    installer wrapper is only used during extraction and is not copied into the
    artifact.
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

    landing = release_dir / "Install_PrestaShop.html"
    if landing.exists():
        shutil.copy2(landing, context_dir / "Install_PrestaShop.html")
