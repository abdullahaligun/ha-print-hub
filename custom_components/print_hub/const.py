"""Constants for HA Print Hub."""

DOMAIN = "print_hub"
VERSION = "0.0.1"  # must match manifest.json (a test checks it); used to refresh the card in browsers
CARD_URL = "/print_hub_static/print-hub-card.js"

CONF_HOST = "host"
CONF_PORT = "port"
CONF_SSL = "ssl"
CONF_VERIFY_SSL = "verify_ssl"
CONF_USERNAME = "username"
CONF_PASSWORD = "password"

DEFAULT_PORT = 631
DEFAULT_SSL = False
DEFAULT_VERIFY_SSL = False

# Printer-wide settings kept in the config entry's options
OPTION_ADMIN_ONLY = "print_admin_only"  # only Home Assistant administrators may print from the card
OPTION_SCAN_PORT = "scan_port"
OPTION_SCAN_SSL = "scan_ssl"
DEFAULT_SCAN_PORT = 443  # most scanners serve eSCL over TLS; 80 is common too

ERROR_CANNOT_CONNECT = "cannot_connect"
ERROR_INVALID_AUTH = "invalid_auth"
ERROR_UNKNOWN = "unknown"
