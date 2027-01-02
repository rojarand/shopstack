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
        "        libjpeg62-turbo-dev libonig-dev libpng-dev libwebp-dev \\\n"
        "        libzip-dev unzip \\\n"
        "    && docker-php-ext-configure gd --with-freetype --with-jpeg --with-webp \\\n"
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
    CLI installer when an administrator password is supplied, removes the
    installer directory after installation, and synchronizes the persisted TLS
    configuration on every start. It is intentionally POSIX shell and keeps all
    configuration inputs in environment variables.
    """
    return r"""#!/bin/sh
set -eu

APP_ROOT=/var/www/html
MARKER="$APP_ROOT/var/.shopstack-installed"
LOG_FILE="$APP_ROOT/var/logs/shopstack-entrypoint.log"
FRESH_INSTALL=0

log() {
    timestamp=$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || echo unknown)
    mem_available_kb=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo 2>/dev/null || true)
    mem_total_kb=$(awk '/^MemTotal:/{print $2}' /proc/meminfo 2>/dev/null || true)
    load_average=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || true)
    line="$timestamp shopstack-app: $*"
    line="$line (mem=${mem_available_kb:-?}/${mem_total_kb:-?}kB load=${load_average:-?})"
    printf '%s\n' "$line" >&2
    if [ -d "$APP_ROOT/var/logs" ]; then
        printf '%s\n' "$line" >> "$LOG_FILE" 2>/dev/null || true
    fi
}

fix_ownership() {
    chown www-data:www-data "$APP_ROOT/config" 2>/dev/null || true
    chown -R www-data:www-data \
        "$APP_ROOT/var" "$APP_ROOT/img" "$APP_ROOT/upload" \
        "$APP_ROOT/download" "$APP_ROOT/app/config" \
        "$APP_ROOT/modules" "$APP_ROOT/override" \
        "$APP_ROOT/themes" "$APP_ROOT/translations" "$APP_ROOT/mails" \
        "$APP_ROOT/config/themes" 2>/dev/null || true
    for theme_dir in "$APP_ROOT"/themes/*; do
        [ -d "$theme_dir" ] || continue
        mkdir -p "$theme_dir/assets/cache"
        chown -R www-data:www-data "$theme_dir/assets/cache" 2>/dev/null || true
    done
}

log "starting application entrypoint"

ADMIN_DIR_FILE="$APP_ROOT/var/.shopstack-admin-dir"
mkdir -p "$APP_ROOT/var"
ADMIN_DIR_NAME=""
if [ -f "$ADMIN_DIR_FILE" ]; then
    ADMIN_DIR_NAME=$(tr -d '\r\n' < "$ADMIN_DIR_FILE")
    if ! printf '%s' "$ADMIN_DIR_NAME" | grep -Eq '^admin[A-Za-z0-9_-]{8,32}$'; then
        echo "shopstack: persisted admin directory name is invalid" >&2
        exit 1
    fi
fi

if [ -z "$ADMIN_DIR_NAME" ]; then
    if [ -d "$APP_ROOT/admin" ]; then
        admin_suffix=$(php -r 'echo bin2hex(random_bytes(8));')
        ADMIN_DIR_NAME="admin${admin_suffix}"
    else
        for candidate in "$APP_ROOT"/admin*/; do
            [ -d "$candidate" ] || continue
            candidate_name=$(basename "$candidate")
            [ "$candidate_name" = "admin" ] && continue
            [ -f "$candidate/index.php" ] || continue
            if grep -Eq '_PS_ADMIN_DIR_|AdminController' "$candidate/index.php"; then
                if [ -n "$ADMIN_DIR_NAME" ]; then
                    echo "shopstack: multiple non-default admin directories found" >&2
                    exit 1
                fi
                ADMIN_DIR_NAME="$candidate_name"
            fi
        done
        if [ -n "$ADMIN_DIR_NAME" ] \
            && ! printf '%s' "$ADMIN_DIR_NAME" \
                | grep -Eq '^admin[A-Za-z0-9_-]{8,32}$'; then
            echo "shopstack: existing admin directory name is not safe to persist" >&2
            exit 1
        fi
    fi
fi

if [ -z "$ADMIN_DIR_NAME" ]; then
    echo "shopstack: cannot determine PrestaShop admin directory" >&2
    exit 1
fi

ADMIN_DIR_TARGET="$APP_ROOT/$ADMIN_DIR_NAME"
if [ -d "$APP_ROOT/admin" ]; then
    if [ -e "$ADMIN_DIR_TARGET" ]; then
        echo "shopstack: both default and secured admin directories exist" >&2
        exit 1
    fi
    mv "$APP_ROOT/admin" "$ADMIN_DIR_TARGET"
    log "renamed default admin directory to a secure name"
elif [ ! -d "$ADMIN_DIR_TARGET" ]; then
    echo "shopstack: expected admin directory '$ADMIN_DIR_NAME' is missing" >&2
    exit 1
fi

if [ ! -f "$ADMIN_DIR_FILE" ]; then
    printf '%s\n' "$ADMIN_DIR_NAME" > "$ADMIN_DIR_FILE.tmp"
    chmod 600 "$ADMIN_DIR_FILE.tmp"
    mv "$ADMIN_DIR_FILE.tmp" "$ADMIN_DIR_FILE"
    log "persisted admin directory name"
fi

for admin_data_dir in backups import export; do
    mkdir -p "$APP_ROOT/var/$admin_data_dir"
    admin_data_link="$ADMIN_DIR_TARGET/$admin_data_dir"
    if [ -d "$admin_data_link" ] && [ ! -L "$admin_data_link" ]; then
        rm -rf "$admin_data_link"
    fi
    if [ ! -e "$admin_data_link" ]; then
        ln -s "$APP_ROOT/var/$admin_data_dir" "$admin_data_link"
    fi
done
if [ -d "$ADMIN_DIR_TARGET/autoupgrade/backup" ]; then
    mkdir -p "$APP_ROOT/var/autoupgrade-backup"
    rm -rf "$ADMIN_DIR_TARGET/autoupgrade/backup"
    ln -s "$APP_ROOT/var/autoupgrade-backup" "$ADMIN_DIR_TARGET/autoupgrade/backup"
fi
if [ ! -e "$APP_ROOT/robots.txt" ] && [ ! -L "$APP_ROOT/robots.txt" ]; then
    ln -s "$APP_ROOT/var/robots.txt" "$APP_ROOT/robots.txt"
fi
if [ ! -e "$APP_ROOT/config/settings_custom.inc.php" ] \
    && [ ! -L "$APP_ROOT/config/settings_custom.inc.php" ]; then
    ln -s "$APP_ROOT/var/settings_custom.inc.php" "$APP_ROOT/config/settings_custom.inc.php"
fi

if [ -n "${PS_ADMIN_PASSWORD:-}" ]; then
    admin_password_length=${#PS_ADMIN_PASSWORD}
    if [ "$admin_password_length" -lt 8 ] || [ "$admin_password_length" -gt 72 ]; then
        echo "shopstack: PS_ADMIN_PASSWORD must be between 8 and 72 characters" >&2
        exit 1
    fi
fi

mkdir -p "$APP_ROOT/var" "$APP_ROOT/var/logs" "$APP_ROOT/img" "$APP_ROOT/upload" \
    "$APP_ROOT/download" "$APP_ROOT/app/config" "$APP_ROOT/modules" \
    "$APP_ROOT/override" "$APP_ROOT/themes" "$APP_ROOT/translations" \
    "$APP_ROOT/mails" "$APP_ROOT/config/themes"
fix_ownership
log "runtime directories prepared"

log "waiting for database at ${DB_HOST:-db}:${DB_PORT:-3306}"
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
log "database is reachable"

if [ ! -f "$MARKER" ] && [ -f "$APP_ROOT/app/config/parameters.php" ]; then
    touch "$MARKER"
fi

if [ ! -f "$MARKER" ]; then
    if [ -n "${PS_ADMIN_PASSWORD:-}" ] && [ -f "$APP_ROOT/install/index_cli.php" ]; then
        log "running PrestaShop CLI installation"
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
        FRESH_INSTALL=1
        log "PrestaShop CLI installation finished"
    else
        log "PS_ADMIN_PASSWORD is not set; leaving the web installer available"
    fi
fi

SSL_CHANGED=0
if [ -f "$MARKER" ]; then
    fix_ownership
    log "synchronizing PrestaShop TLS configuration"
    SSL_CHANGED=$(php -r '
$host = getenv("DB_HOST") ?: "db";
$port = getenv("DB_PORT") ?: "3306";
$name = getenv("DB_NAME") ?: "prestashop";
$user = getenv("DB_USER") ?: "shopstack";
$pass = getenv("DB_PASSWORD") ?: "";
$prefix = getenv("PS_DB_PREFIX") ?: "ps_";
if (!preg_match("/^[A-Za-z0-9_]+$/", $prefix)) {
    fwrite(STDERR, "shopstack: invalid PS_DB_PREFIX\n");
    exit(1);
}
$desired = (getenv("PS_ENABLE_SSL") === "1") ? "1" : "0";
try {
    $options = [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION];
    $pdo = new PDO(
        "mysql:host=$host;port=$port;dbname=$name",
        $user,
        $pass,
        $options
    );
    $table = "`" . $prefix . "configuration`";
    $select = $pdo->query(
        "SELECT name, value FROM $table WHERE name IN ("
            . "\"PS_SSL_ENABLED\", \"PS_SSL_ENABLED_EVERYWHERE\")"
    );
    $current = [];
    foreach ($select->fetchAll(PDO::FETCH_KEY_PAIR) as $key => $value) {
        $current[$key] = (string) $value;
    }
    $changed = 0;
    $update = $pdo->prepare("UPDATE $table SET value = ?, date_upd = NOW() WHERE name = ?");
    foreach (["PS_SSL_ENABLED", "PS_SSL_ENABLED_EVERYWHERE"] as $key) {
        if (!array_key_exists($key, $current) || $current[$key] !== $desired) {
            $update->execute([$desired, $key]);
            $changed = 1;
        }
    }
} catch (Throwable $error) {
    fwrite(STDERR, "shopstack: failed to synchronize PrestaShop TLS configuration\n");
    exit(1);
}
echo $changed;
')
    rm -rf "$APP_ROOT/install"
    log "PrestaShop TLS configuration synchronized (changed=$SSL_CHANGED)"
    log "generating PrestaShop .htaccess"
    php -r '
require "/var/www/html/config/config.inc.php";
if (!Tools::generateHtaccess()) {
    fwrite(STDERR, "shopstack: failed to generate .htaccess\\n");
    exit(1);
}
'
    chown www-data:www-data "$APP_ROOT/.htaccess" 2>/dev/null || true
fi

if [ "$FRESH_INSTALL" = "1" ] || [ "$SSL_CHANGED" = "1" ]; then
    log "clearing PrestaShop production cache"
    rm -rf "$APP_ROOT/var/cache/prod"
fi

log "starting command: $*"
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
