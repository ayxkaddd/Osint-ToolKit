import shutil

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services import key_checks, plugin_loader, tool_setup
from utils import debug_log
from utils.config import get_setting, update_env

router = APIRouter(prefix="/api/settings")


def allowed_setting_keys() -> set[str]:
    """Only keys that resources.json declares, or a plugin under its own
    name, can be edited here (never ROOT_PASSWORD, JWT_SECRET, ...)."""
    return plugin_loader.builtin_setting_keys() | plugin_loader.setting_keys()


def _module_fields() -> dict[str, dict]:
    """KEY -> its declaration in resources.json (type, label, options, help)."""
    return {key.upper(): config for owner in plugin_loader.with_settings()
            for key, config in (owner.get("settings") or {}).items()}


@router.post("/update")
def update_settings(settings: dict[str, str]):
    allowed = allowed_setting_keys()
    rejected = sorted(key for key in settings if key.upper() not in allowed)
    if rejected:
        raise HTTPException(status_code=400, detail=f"Not an editable setting: {', '.join(rejected)}")

    # A blank field means "keep the current value", not "erase the key"
    updates = {key.upper(): value.strip() for key, value in settings.items() if value and value.strip()}
    fields = _module_fields()
    for key, value in updates.items():
        config = fields.get(key) or {}
        if config.get("type") == "select" and value not in [option[0] for option in config.get("options") or []]:
            raise HTTPException(status_code=400, detail=f"{config.get('label', key)}: not one of the choices")
        if config.get("type") == "checkbox" and value not in ("true", "false"):
            raise HTTPException(status_code=400, detail=f"{config.get('label', key)}: true or false")
    if "DEBUG_LOG" in updates and not debug_log.switch(updates["DEBUG_LOG"] == "true"):
        raise HTTPException(status_code=400, detail="debug.log can't be written in the toolkit's folder")
    if updates:
        try:
            update_env(updates)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
    return {"success": True, "updated": sorted(updates)}


class KeyCheck(BaseModel):
    key: str
    value: str = ""


@router.post("/check")
def check_key(body: KeyCheck):
    """Ask the service whether a key works: the one typed, else the saved one."""
    if body.key not in key_checks.CHECKS:
        raise HTTPException(status_code=400, detail="This setting can't be checked")
    value = body.value.strip() or get_setting(body.key) or ""
    if not value:
        return {"valid": False, "message": "Enter a key first"}
    return key_checks.check_key(body.key, value)


class ToolInstall(BaseModel):
    key: str


@router.post("/install-tool")
def install_tool(body: ToolInstall):
    """Install a Go tool and save where it is. Takes a few minutes."""
    if body.key not in tool_setup.GO_TOOLS:
        raise HTTPException(status_code=400, detail="This tool can't be installed from here")
    result = tool_setup.install_go_tool(body.key)
    if result["success"]:
        update_env({body.key: result["path"]})
    return result


def _install_offer(key: str) -> dict:
    """``install``: "go" when Settings can install the missing tool, "needs_go" when Go is missing too."""
    if key not in tool_setup.GO_TOOLS or not tool_setup.tool_missing(key):
        return {}
    return {"install": "go" if shutil.which("go") else "needs_go"}


def _mask(value: str) -> str:
    """Never send stored secrets back: just enough to recognise which key it is."""
    if not value:
        return ""
    return "••••" + value[-4:] if len(value) > 8 else "••••"


@router.get("")
def list_settings():
    """Editable settings per module with whether each is configured (values masked)."""
    out = []
    for module in plugin_loader.with_settings():
        fields = []
        for key, config in (module.get("settings") or {}).items():
            value = get_setting(key.upper()) or ""
            if key.upper() == "DEBUG_LOG":      # as it is now: --debug turns it on without the setting
                value = "true" if debug_log.active() else "false"
            kind = config.get("type", "text")
            if kind == "select" and config.get("options"):
                value = value if value in [o[0] for o in config["options"]] else config["options"][0][0]
            elif kind == "checkbox":   # unset: its default (off unless the field says "true")
                value = "true" if (value or str(config.get("default") or "")).lower() == "true" else "false"
            fields.append({
                "key": key.upper(),
                "label": config.get("label", key),
                "type": kind,
                "configured": bool(value),
                "display": _mask(value) if kind == "password" else value,
                **({"options": config["options"]} if config.get("options") else {}),
                **({"help": config["help"]} if config.get("help") else {}),
                **({"option_help": config["option_help"]} if config.get("option_help") else {}),
                **({"show_if": config["show_if"]} if config.get("show_if") else {}),
                **({"check": True} if key.upper() in key_checks.CHECKS else {}),
                **_install_offer(key.upper()),
            })
        if fields:
            out.append({"module": module.get("name"), "endpoint": module.get("endpoint"), "icon": module.get("icon"),
                        "fields": fields})
    own_keys = plugin_loader.setting_keys()
    for plugin in plugin_loader.refresh().values():
        fields = []
        for field in plugin.public()["settings"]:
            if field["key"] not in own_keys:
                continue   # another module's key: edited with that module
            value = get_setting(field["key"]) or ""
            fields.append({
                "key": field["key"],
                "label": field["label"],
                "type": "password" if field["secret"] else "text",
                "configured": bool(value),
                "display": _mask(value) if field["secret"] else value,
                "help": field["help"],
            })
        if fields:
            out.append({"module": plugin.name, "endpoint": f"/plugins/{plugin.id}", "icon": plugin.public().get("icon"),
                        "fields": fields, "plugin": True})
    return {"modules": out}
