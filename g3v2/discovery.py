"""Búsqueda del mando por Bluetooth LE y volcado de sus servicios GATT.

Nada de este archivo escribe en el mando: solo escanea y lista servicios.
"""

from __future__ import annotations

from .protocol import CONFIG_SERVICE, KRLY_SERVICE, OTA_SERVICE

KNOWN_SERVICES = {
    CONFIG_SERVICE: "KeyLinker (configuración)",
    KRLY_SERVICE: "KeyLinker variante KRLY (configuración)",
    OTA_SERVICE: "OTA / firmware (NO TOCAR)",
    "0000180f-0000-1000-8000-00805f9b34fb": "Batería",
    "00001812-0000-1000-8000-00805f9b34fb": "HID sobre GATT (entrada del juego)",
    "0000180a-0000-1000-8000-00805f9b34fb": "Información del dispositivo",
}

NAME_HINTS = ("machenike", "g3", "xpert", "keylinker")


def _bleak():
    try:
        import bleak  # noqa: F401
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("Falta bleak: ejecuta  pip install -r requirements.txt") from exc
    return bleak


def looks_like_pad(name: str, service_uuids) -> bool:
    n = (name or "").lower()
    uuids = {str(u).lower() for u in service_uuids or ()}
    return any(h in n for h in NAME_HINTS) or bool(uuids & {CONFIG_SERVICE, KRLY_SERVICE})


async def scan(timeout: float = 8.0, show_all: bool = False) -> list[dict]:
    bleak = _bleak()
    found = await bleak.BleakScanner.discover(timeout=timeout, return_adv=True)
    out = []
    for dev, adv in found.values():
        name = dev.name or adv.local_name or ""
        uuids = list(adv.service_uuids or [])
        if show_all or looks_like_pad(name, uuids):
            out.append({"address": dev.address, "name": name, "rssi": adv.rssi,
                        "service_uuids": uuids})
    return sorted(out, key=lambda d: -(d["rssi"] or -999))


async def dump_gatt(address: str, timeout: float = 15.0) -> list[dict]:
    """Conecta y lista servicios y características. Solo lectura de la tabla GATT."""
    bleak = _bleak()
    dev = await bleak.BleakScanner.find_device_by_address(address, timeout=timeout)
    if dev is None:
        raise SystemExit(
            "No encontré el mando. Despiértalo, cierra Keylinker en el teléfono "
            "(se queda con la conexión) y vuelve a intentar.")
    services = []
    async with bleak.BleakClient(dev) as client:
        for svc in client.services:
            services.append({
                "uuid": svc.uuid,
                "label": KNOWN_SERVICES.get(svc.uuid.lower(), ""),
                "characteristics": [
                    {"uuid": ch.uuid, "handle": ch.handle, "properties": list(ch.properties)}
                    for ch in svc.characteristics
                ],
            })
    return services
