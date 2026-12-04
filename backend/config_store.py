import json
import os

CONFIG_PATH = os.path.join("config", "config.json")

DEFAULTS = {
    "database_dsn": "postgresql://bygone:bygone@127.0.0.1:5432/bygone",
    "storage": {
        "provider": "local",
        "oss_endpoint": "",
        "oss_bucket": "",
        "oss_access_key_id": "",
        "oss_access_key_secret": "",
    },
    # Off by default: the product promises that memories stay on this machine.
    # Turning this on sends the typed sentence (never photos or coordinates) to
    # that endpoint. DeepSeek is pre-filled as the default provider; add
    # ai.api_key in config.json to switch it on. config.json is gitignored.
    "ai": {
        "provider": "deepseek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "api_key": "",
        "timeout": 30,
    },
    # Caps and gates. The defaults live in backend.limits so there is exactly
    # one list of keys; importing it here is safe because limits.py only
    # reaches back into this module from inside a function.
    "limits": None,
}

# Sections whose missing keys get filled in from DEFAULTS on every load, so an
# operator who hand-edits config.json cannot break the app by dropping a key.
SECTION_KEYS = ("storage", "ai", "limits")


def _section_defaults(name):
    if name == "limits":
        from backend.limits import DEFAULTS as LIMIT_DEFAULTS

        return dict(LIMIT_DEFAULTS)
    value = DEFAULTS.get(name)
    return dict(value) if isinstance(value, dict) else {}


# Keys whose value must never be read back over the API. They are written to
# config.json by an operator and read from the environment or from disk by the
# code that needs them; nothing ever needs to see them again, so the honest
# answer to "what is my OSS secret" is "I am not going to tell you".
SECRET_KEYS = frozenset({"oss_access_key_secret", "api_key"})


def mask_secrets(section):
    """Copy of a config section with every secret value replaced by "".

    Key *names* survive, so a UI can still render the right fields; values do
    not. A masked empty string is not the same as an absent key: an absent key
    would make a settings form think the field does not exist.
    """
    if not isinstance(section, dict):
        return section
    masked = dict(section)
    for key in list(masked):
        if key in SECRET_KEYS and masked[key]:
            masked[key] = ""
    return masked


def config_path():
    return os.environ.get("BYGONE_CONFIG", CONFIG_PATH)


def load_config():
    path = config_path()
    if not os.path.exists(path):
        save_config(_with_defaults({}))
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("Config file must be a JSON object")
    filled, changed = _with_defaults(data)
    if changed:
        save_config(filled)
    return filled


def _with_defaults(data):
    """Fill in every missing top-level and section key. Returns (data, changed).

    The `limits` default is materialised here rather than stored in DEFAULTS so
    that `backend.limits.DEFAULTS` stays the single source of truth.
    """
    changed = False
    defaults = dict(DEFAULTS)
    defaults["limits"] = _section_defaults("limits")
    for key, value in defaults.items():
        if key not in data:
            data[key] = value
            changed = True
    for name in SECTION_KEYS:
        section = data.get(name)
        wanted = defaults.get(name) or _section_defaults(name)
        if not isinstance(section, dict):
            data[name] = dict(wanted)
            changed = True
            continue
        for key, value in wanted.items():
            if key not in section:
                section[key] = value
                changed = True
    return data, changed


def save_config(data):
    path = config_path()
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(temporary, path)


def get_config(key, default=None):
    data = load_config()
    if key in data:
        return data[key]
    if default is not None:
        return default
    if key in DEFAULTS:
        return DEFAULTS[key]
    raise KeyError(key)


def add_config(key, value):
    key = str(key).strip()
    if not key:
        raise ValueError("Config key is required")
    data = load_config()
    if key in data:
        raise ValueError("Config key already exists")
    data[key] = value
    save_config(data)
    return data


def update_config(key, value):
    key = str(key).strip()
    data = load_config()
    if key not in data:
        raise KeyError(key)
    data[key] = value
    save_config(data)
    return data


def set_config(key, value):
    key = str(key).strip()
    if not key:
        raise ValueError("Config key is required")
    data = load_config()
    data[key] = value
    save_config(data)
    return data


def delete_config(key):
    data = load_config()
    if key not in data:
        raise KeyError(key)
    if key in DEFAULTS or key == "storage":
        raise ValueError("Built-in config cannot be deleted")
    del data[key]
    save_config(data)
    return data
