"""Lista las interfaces HID por USB (dongle 2.4G o cable). Solo enumera: no abre
ni envía nada.

En los mandos KeyLinker conocidos (EasySMX X20) el dongle 2.4G no lleva canal de
configuración, y por cable el mando expone un bootloader. Por eso este programa
no escribe por USB. Esta lista solo sirve para ver si el dongle del G3 V2 trae
una interfaz de fabricante (usage page 0xFF00 o mayor) que valga la pena estudiar
con una captura.

Visto en una PC con Windows (13/12/2026), con el dongle del G3 V2 conectado:
- 045E:028E "Controller (XBOX 360 For Windows)": solo el mando XInput (juego).
- 1A34:F517 "Receiver Update", página 0xFF00: canal de ACTUALIZACIÓN de firmware
  del receptor. Nunca se abre ni se le envía nada.
Por cable el mando aparece como 413D:2131: interfaz 0 = XInput, interfaz 1 =
fabricante (página 0xFF10). Keylinker nunca configura por USB y en el X20 esa
interfaz es el bootloader: tampoco se abre ni se le envía nada.
"""

from __future__ import annotations

# Interfaces que son de actualización de firmware: se marcan y nunca se tocan.
FIRMWARE_UPDATE_IDS = {"1A34:F517"}
UNKNOWN_DO_NOT_TOUCH = {("413D:2131", "0xFF10")}


def list_hid() -> list[dict]:
    try:
        import hid
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("Falta hidapi: ejecuta  pip install -r requirements.txt") from exc
    out = []
    for d in hid.enumerate():
        page = d.get("usage_page") or 0
        out.append({
            "vid_pid": f"{d.get('vendor_id', 0):04X}:{d.get('product_id', 0):04X}",
            "producto": d.get("product_string") or "",
            "fabricante": d.get("manufacturer_string") or "",
            "interfaz": d.get("interface_number"),
            "usage_page": f"0x{page:04X}",
            "usage": f"0x{(d.get('usage') or 0):04X}",
            "interfaz_de_fabricante": page >= 0xFF00,
        })
        if out[-1]["vid_pid"] in FIRMWARE_UPDATE_IDS:
            out[-1]["nota"] = "actualización de firmware del receptor: NO TOCAR"
        elif (out[-1]["vid_pid"], out[-1]["usage_page"]) in UNKNOWN_DO_NOT_TOUCH:
            out[-1]["nota"] = "interfaz de fabricante por cable, sin documentar (posible bootloader): NO TOCAR"
    return out
