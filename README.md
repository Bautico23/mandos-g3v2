# mandos-g3v2

Configurador para mandos **Machenike G3 V2**, que hoy solo se configuran con la app Keylinker del teléfono. Hay dos versiones con el mismo protocolo y el mismo formato de respaldo:

- **Versión web** (`web/index.html`): una sola página que se abre en Chrome en el teléfono Android y habla con el mando por Web Bluetooth. No necesita PC.
- **App de PC** (`g3v2/`): ventana para Windows y línea de comandos en Python. Necesita Bluetooth en la PC.

## Estado (13/12/2026)
App completa para PC: ventana para Windows y línea de comandos. Lee todos los ajustes que el G3 V2 informa, guarda un respaldo antes de cualquier cambio, escribe y vuelve a leer para confirmar.

| Ajuste | Lectura | Escritura | Probado en un G3 V2 real |
|---|---|---|---|
| Luz (color, brillo, respiración) | `0xB7` | `0x37` | **Sí** (verde y de vuelta a rojo) |
| Vibración (motor izquierdo y derecho) | `0xB3` | `0x33` | No |
| Palancas (zona muerta, rango, invertir X/Y, intercambiar) | `0xB1` | `0x31` | No |
| Gatillos (zona muerta, rango, intercambiar) | `0xB2` | `0x32` | No |
| Turbo (manual/automático por botón, intervalo) | `0xB0` tipo 4 + `0xB4` | `0x34` | No |
| Reasignar botones | `0xB0` tipo 3 + `0xB6` | `0x36` | No |
| Macros M1/M2 | — | — | No implementado: siguen en Keylinker |
| Ecualizador | — | — | No implementado |

Lo "no probado" usa exactamente el mismo armado de paquetes que la luz (que sí funcionó en tu mando) y el formato de datos que usa Keylinker 3.66, sacado de su código. Además, para palancas, gatillos, vibración y turbo, la app parte de lo que el mando devuelve al leer y solo cambia los campos que elegís. Igual, la primera vez que uses cada pestaña conviene tener a mano el respaldo.

Todo está probado contra un mando simulado armado con los datos reales del tuyo (`tests/`).

## Versión web (Chrome en el teléfono)
`web/index.html` es una página sola, sin servidor ni instalación. Usa Web Bluetooth, así que:

- Hay que abrirla en **Chrome** (Android, o Chrome/Edge en una PC con Bluetooth), con una dirección **https**. No funciona dentro de otras apps ni metida en otra página.
- Se publica fácil con GitHub Pages: repositorio público → Settings → Pages → «Deploy from a branch», rama `main`, carpeta `/ (root)`. El `index.html` de la raíz lleva a `web/`.

Qué hace al conectar: pide la versión y el menú (como Keylinker), lee el ajuste de la pestaña abierta y lo muestra. Antes del primer cambio guarda un respaldo de todos los ajustes en el teléfono (pestaña Respaldo, se puede descargar como archivo). Escribe **con respuesta**, el único modo que el G3 V2 contesta, y después de cada cambio vuelve a leer para confirmar. Los respaldos de la web y de la app de PC son el mismo archivo JSON.

Seguridad: la página solo pide al navegador el servicio de configuración (`d7f010e0-…`, o `ff00` en la variante KRLY). El servicio de firmware (`2de516f0-…`) y el `ff12` no se piden, así que Chrome no deja que la página los toque. Además el código solo arma las lecturas y escrituras de la tabla de arriba; `0x16`, `0x1D`, `0x1E` y cualquier otro opcode se rechazan.

Pruebas: `node web/test_core.mjs` comprueba el núcleo con los paquetes verificados en tu mando y con el mismo mando simulado que las pruebas de Python. Cada paquete que arma la web es idéntico al de la app de PC.

## Cómo usarlo en Windows
1. **La PC necesita Bluetooth LE.** Si no tiene, conectá un adaptador USB Bluetooth 4.0 o más nuevo. El dongle 2.4G del mando no sirve para configurar.
2. Instalá Python 3.10 o más nuevo desde python.org (marcá «Add python.exe to PATH»).
3. Descomprimí el zip y hacé doble clic en `iniciar.bat`. La primera vez instala la librería `bleak`.
4. Cerrá Keylinker en el teléfono, prendé el mando en Bluetooth, tocá «Buscar mandos», elegilo y «Conectar».
5. Cada pestaña muestra lo que tiene el mando ahora. Cambiá lo que quieras y tocá «Aplicar al mando».

Si al conectar dice que el mando no respondió, hacé doble clic en `diagnostico.bat`: solo lee la versión y el menú del mando (no cambia nada), prueba los dos modos de escritura Bluetooth y deja todo en `diagnostico.txt`.

Los respaldos quedan en la carpeta `mandos-g3v2-respaldos` dentro de tu usuario. Desde la pestaña «Respaldo» se guarda uno a mano o se vuelve a cargar uno anterior.

## Lo que sabemos
- Keylinker es de ShenZhen ZhiXu Technology y usa un protocolo compartido por Machenike, EasySMX, abxylute y KiiBoom.
- El proyecto x20ctl / Voltgeist ya descifró ese protocolo para el EasySMX X20: Bluetooth LE, servicio `d7f010e0-660d-46e9-96c3-19c4148bdab5` (escribir `...e1`, avisos `...e2`), paquetes de hasta 20 bytes con CRC-8 y un cifrado simple. `g3v2/protocol.py` es un port a Python de su código y pasa sus mismas pruebas.
- Los ajustes van por Bluetooth LE aunque juegues con el dongle 2.4G. En los mandos de esta familia que ya se estudiaron, el dongle no lleva canal de configuración, y por cable el mando expone un bootloader (modo de actualización de firmware). Por eso este programa no escribe por USB.
- **Dongle del G3 V2 en una PC con Windows (13/12/2026, `python -m g3v2 usb`):** aparece como `045E:028E` "Controller (XBOX 360 For Windows)", que es solo el mando XInput para jugar, y como `1A34:F517` "Receiver Update" (página `0xFF00`), que es el canal de actualización de firmware del receptor. No hay canal de configuración por el dongle, y la app nunca abre ni escribe en la interfaz de actualización.
- **Por cable (13/12/2026):** el G3 V2 aparece como `413D:2131` con dos interfaces: la 0 es el mando XInput para jugar y la 1 es de fabricante (página `0xFF10`). No se usa: Keylinker 3.66 no tiene ningún código de configuración por USB (no pide permisos ni usa la API USB de Android; solo Bluetooth LE), no hay documentación pública de esa interfaz, y en el EasySMX X20, de la misma familia, la interfaz de fabricante por cable es la del bootloader (x20ctl). Mandarle algo podría dejar el mando en modo de actualización, así que la app no la abre ni le escribe.
- **La PC necesita Bluetooth LE.** Si no tiene, sirve un adaptador USB Bluetooth 4.0 o más nuevo.
- **Keylinker 3.66 por dentro** (análisis estático del APK oficial, sin ejecutarlo): usa los mismos servicios BLE (`d7f010e0`, y `FF00`/`FF01`/`FF02` como variante), la misma tabla CRC y el mismo cifrado que este proyecto. No trae ningún modelo escrito: los identifica al conectarse.
- Keylinker tiene **dos protocolos**. Al conectarse lee la versión (opcode `0x91`). Si el último byte trae generación 2, usa el protocolo "Host" (lecturas `0xB0`-`0xB7`, escrituras `0x31`-`0x37`), que es el que ya está descifrado. Si no, usa uno antiguo basado en `0x1D` (páginas de modo), `0x18` (guardar botones) y otros.
- **G3 V2 verificado (2026-12-13):** respondió por `d7f010e0` con VID `1006`, PID `2011`, firmware `1.48`, banderas `0x41` (generación 2, modelo 1). Keylinker usa con él el protocolo "Host", el mismo que ya está descifrado. La escritura de la luz funcionó en este modelo.
- **Desde Windows 11 (13/12/2026, diagnóstico):** con un adaptador USB Bluetooth, el mando aparece como `G3V2 APP`, responde a la versión y al menú solo si se escribe **con respuesta** (`write`); las escrituras sin respuesta se pierden sin error. La app usa siempre ese modo. Ese mando informó banderas `0x42` (modelo 2) y el mismo menú. Tiene además un servicio `0000ff12` que la app no usa.

## Línea de comandos
```
pip install -r requirements.txt
python -m g3v2.gui             # abre la ventana
python -m g3v2.diagnostico     # diagnóstico de conexión (solo lecturas) en diagnostico.txt
python -m g3v2 estado <MAC>    # lee y muestra todos los ajustes
python -m g3v2 respaldo <MAC> [archivo.json]
python -m g3v2 restaurar <MAC> archivo.json [--solo iluminacion,vibracion]
python -m g3v2 luz <MAC> --color #00FF00 --brillo 200 --respiracion no
python -m g3v2 vibracion <MAC> --izquierdo 70 --derecho 40
python -m g3v2 palancas <MAC> --lado izquierda --zona-muerta 8 --invertir-y si
python -m g3v2 gatillos <MAC> --rango-max 180 --intercambiar no
python -m g3v2 turbo <MAC> --manual A,B --auto X --velocidad 5
python -m g3v2 botones <MAC> A=B B=A      # o --reset para quitar todas
python -m g3v2 scan            # busca mandos cercanos (no envía nada)
python -m g3v2 gatt <MAC>      # lista servicios BLE del mando (no envía nada)
python -m g3v2 info <MAC>      # consultas de solo lectura: nombre y versión
python -m g3v2 usb             # lista interfaces HID del dongle/cable (no envía nada)
python -m g3v2 decode <hex>    # decodifica un paquete (y la respuesta de versión)
python -m g3v2 consultas       # consultas de lectura en hex, para nRF Connect
python tools/decode_btsnoop.py btsnoop_hci.log
python -m unittest discover -s tests
```
Antes de conectar desde la PC, cierra Keylinker en el teléfono: se queda con la conexión.

## Seguridad: nada de firmware
- Este programa **nunca** envía comandos de actualización de firmware, DFU, bootloader ni flash.
- `protocol.build` rechaza los opcodes `0x1D` (cambia de página de modo; una de ellas entra a bootloader/OTA), `0x1E`, `0x16` y cualquier opcode desconocido.
- Nunca se escribe en el servicio OTA `2de516f0-50f5-45d5-a1b2-c3565de543ae`.
- Solo se envían las escrituras de ajustes `0x31`-`0x37` (sin `0x35`, macros), y solo las que el menú del mando dice que tiene.
- Antes de la primera escritura de cada conexión se guarda un respaldo completo; después de cada escritura se relee el mando.
- Un respaldo solo se restaura en un mando con el mismo menú.

## Próximos pasos
1. ~~Leer la versión del G3 V2~~ (hecho: protocolo Host).
2. ~~Leer el menú de funciones~~ (hecho, ver abajo).
3. ~~Respaldo de iluminación~~ (hecho, en `respaldo/`).
4. ~~Primera escritura: color de la luz~~ (verificada en un G3 V2 real: verde aplicado y releído).
5. ~~Escrituras de vibración, palancas, gatillos, turbo y botones~~ (hechas; sin probar en un mando real).
6. ~~Interfaz gráfica para Windows~~ (hecha: `iniciar.bat`).
7. Probar en el mando real cada pestaña que todavía dice «sin probar».
8. Macros M1/M2 (Keylinker usa otro armado de paquetes para ellas).

## Menú de funciones del G3 V2 (leído el 13/12/2026)
Respuesta `2F8EB19701446134CEC8C4856FE49736` → carga `0a 03 03 03 01 03 03 01 02 c0 00`, interpretada como Keylinker 3.66 (`HostActivity.initMenu`):
- Palancas izquierda y derecha; gatillos izquierdo y derecho.
- Dos motores de vibración (izquierdo y derecho).
- Turbo, reasignar botones, macros M1 y M2.
- Iluminación: una zona.
- Byte 8 = `02`: Keylinker muestra la página "Ecualizador" y usa el formato nuevo de macros.
- Byte 9 = `C0`: marcado como mando "Pro", sin ranuras NFC. Sin sensor de movimiento.

## Licencia y créditos
GPL-3.0-or-later, porque el formato de paquetes viene de x20ctl (https://github.com/AmjadAAYD/x20ctl), GPL-3.0-or-later. No está afiliado a Machenike ni a ZhiXu.
