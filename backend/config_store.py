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
}


def config_path():
    return os.environ.get("BYGONE_CONFIG", CONFIG_PATH)


def load_config():
    path = config_path()
    if not os.path.exists(path):
        save_config(dict(DEFAULTS))
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("Config file must be a JSON object")
    changed = False
    for key, value in DEFAULTS.items():
        if key not in data:
            data[key] = value
            changed = True
    storage = data.get("storage")
    if not isinstance(storage, dict):
        data["storage"] = dict(DEFAULTS["storage"])
        changed = True
    else:
        for key, value in DEFAULTS["storage"].items():
            if key not in storage:
                storage[key] = value
                changed = True
    if changed:
        save_config(data)
    return data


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
