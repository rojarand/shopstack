"""Read-only live inspection fields for a PrestaShop installation."""

from __future__ import annotations

import json

from pydantic import BaseModel, ConfigDict, ValidationError

PRESTASHOP_PROBE_SCRIPT = r"""
$root = getenv('SHOPSTACK_APP_ROOT') ?: '/var/www/html';
$result = [
    'database_reachable' => false,
    'database_error' => null,
    'installed' => false,
    'installer_present' => is_dir($root . '/install'),
    'admin_dir' => null,
    'admin_email' => null,
    'shop_domain' => null,
    'shop_domain_ssl' => null,
    'ssl_enabled' => null,
    'ssl_enabled_everywhere' => null,
    'db_prefix' => null,
    'application_version' => null,
    'theme' => null,
    'employee_count' => null,
    'employee_disabled_count' => null,
    'module_enabled_count' => null,
];

$entries = @scandir($root);
if (is_array($entries)) {
    $content_candidates = [];
    $name_candidates = [];
    foreach ($entries as $entry) {
        if ($entry === '.' || $entry === '..') {
            continue;
        }
        $path = $root . '/' . $entry;
        if (!is_dir($path) || !is_file($path . '/index.php')) {
            continue;
        }
        $head = @file_get_contents($path . '/index.php', false, null, 0, 32768);
        if ($head === false) {
            $head = '';
        }
        if (
            strpos($head, '_PS_ADMIN_DIR_') !== false
            || stripos($head, 'AdminController') !== false
        ) {
            $content_candidates[] = $entry;
        }
        if (stripos($entry, 'admin') === 0) {
            $name_candidates[] = $entry;
        }
    }
    if (count($content_candidates) === 1) {
        $result['admin_dir'] = $content_candidates[0];
    } elseif (count($name_candidates) === 1) {
        $result['admin_dir'] = $name_candidates[0];
    }
}

$version_file = $root . '/src/Core/Version.php';
if (is_file($version_file)) {
    $version_text = @file_get_contents($version_file);
    if (
        is_string($version_text)
        && preg_match("/const\\s+VERSION\\s*=\\s*['\"]([^'\"]+)['\"]/", $version_text, $match)
    ) {
        $result['application_version'] = $match[1];
    }
}

$host = getenv('DB_HOST') ?: 'db';
$port = getenv('DB_PORT') ?: '3306';
$name = getenv('DB_NAME') ?: 'prestashop';
$user = getenv('DB_USER') ?: 'shopstack';
$pass = getenv('DB_PASSWORD') ?: '';
$prefix = getenv('PS_DB_PREFIX') ?: 'ps_';
if (!preg_match('/^[A-Za-z0-9_]+$/', $prefix)) {
    $prefix = 'ps_';
}
$result['db_prefix'] = $prefix;

try {
    $options = [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_TIMEOUT => 3,
    ];
    $pdo = new PDO(
        "mysql:host=$host;port=$port;dbname=$name;charset=utf8mb4",
        $user,
        $pass,
        $options
    );
    $result['database_reachable'] = true;
    $table = '`' . $prefix . 'configuration`';
    $keys = [
        'PS_SHOP_DOMAIN',
        'PS_SHOP_DOMAIN_SSL',
        'PS_SSL_ENABLED',
        'PS_SSL_ENABLED_EVERYWHERE',
        'PS_INSTALL_VERSION',
        'PS_VERSION_DB',
        'PS_THEME_NAME',
    ];
    $quoted = implode(',', array_map(static fn($key) => "'" . $key . "'", $keys));
    $rows = $pdo
        ->query("SELECT name, value FROM $table WHERE name IN ($quoted)")
        ->fetchAll(PDO::FETCH_KEY_PAIR);
    $configuration = [];
    foreach ($rows as $key => $value) {
        $configuration[(string) $key] = (string) $value;
    }
    if (isset($configuration['PS_SHOP_DOMAIN'])) {
        $result['installed'] = $configuration['PS_SHOP_DOMAIN'] !== '';
    }
    if (isset($configuration['PS_SHOP_DOMAIN'])) {
        $result['shop_domain'] = $configuration['PS_SHOP_DOMAIN'] ?: null;
    }
    if (isset($configuration['PS_SHOP_DOMAIN_SSL'])) {
        $result['shop_domain_ssl'] = $configuration['PS_SHOP_DOMAIN_SSL'] ?: null;
    }
    if (isset($configuration['PS_SSL_ENABLED'])) {
        $result['ssl_enabled'] = $configuration['PS_SSL_ENABLED'] === '1';
    }
    if (isset($configuration['PS_SSL_ENABLED_EVERYWHERE'])) {
        $result['ssl_enabled_everywhere'] =
            $configuration['PS_SSL_ENABLED_EVERYWHERE'] === '1';
    }
    if (isset($configuration['PS_THEME_NAME']) && $configuration['PS_THEME_NAME'] !== '') {
        $result['theme'] = $configuration['PS_THEME_NAME'];
    }
    if ($result['application_version'] === null) {
        foreach (['PS_INSTALL_VERSION', 'PS_VERSION_DB'] as $key) {
            if (isset($configuration[$key]) && $configuration[$key] !== '') {
                $result['application_version'] = $configuration[$key];
                break;
            }
        }
    }

    $employee_table = '`' . $prefix . 'employee`';
    $email = $pdo
        ->query("SELECT email FROM $employee_table ORDER BY id_employee ASC LIMIT 1")
        ->fetchColumn();
    if (is_string($email) && $email !== '') {
        $result['admin_email'] = $email;
    }
    $employee_row = $pdo
        ->query(
            "SELECT COUNT(*) AS total, "
            . "COALESCE(SUM(CASE WHEN active = 0 THEN 1 ELSE 0 END), 0) AS disabled "
            . "FROM $employee_table"
        )
        ->fetch(PDO::FETCH_ASSOC);
    if (is_array($employee_row)) {
        $result['employee_count'] = (int) $employee_row['total'];
        $result['employee_disabled_count'] = (int) $employee_row['disabled'];
    }
    $module_table = '`' . $prefix . 'module`';
    $enabled = $pdo->query("SELECT COUNT(*) FROM $module_table WHERE active = 1")->fetchColumn();
    if ($enabled !== false) {
        $result['module_enabled_count'] = (int) $enabled;
    }
    if ($result['theme'] === null) {
        $shop_table = '`' . $prefix . 'shop`';
        $theme = $pdo->query("SELECT theme_name FROM $shop_table ORDER BY id_shop ASC LIMIT 1")
            ->fetchColumn();
        if (is_string($theme) && $theme !== '') {
            $result['theme'] = $theme;
        }
    }
} catch (Throwable $error) {
    $result['database_reachable'] = false;
    $result['database_error'] = 'database query failed';
}

echo json_encode($result, JSON_UNESCAPED_SLASHES);
"""


class PrestashopLiveFields(BaseModel):
    """Read-only fields observed directly from a running PrestaShop container."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    database_reachable: bool = False
    database_error: str | None = None
    installed: bool = False
    installer_present: bool = False
    admin_dir: str | None = None
    admin_email: str | None = None
    shop_domain: str | None = None
    shop_domain_ssl: str | None = None
    ssl_enabled: bool | None = None
    ssl_enabled_everywhere: bool | None = None
    db_prefix: str | None = None
    application_version: str | None = None
    theme: str | None = None
    employee_count: int | None = None
    employee_disabled_count: int | None = None
    module_enabled_count: int | None = None


def parse_prestashop_probe(output: str) -> PrestashopLiveFields:
    """Parse the JSON emitted by the read-only PrestaShop probe."""
    text = output.strip()
    if not text:
        raise ValueError("application probe returned no output")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        lines = [line for line in text.splitlines() if line.strip()]
        if not lines:
            raise ValueError("application probe returned no output") from None
        try:
            data = json.loads(lines[-1])
        except json.JSONDecodeError as exc:
            raise ValueError("application probe returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("application probe returned unexpected JSON")
    try:
        return PrestashopLiveFields.model_validate(data)
    except ValidationError as exc:
        raise ValueError("application probe returned invalid fields") from exc
