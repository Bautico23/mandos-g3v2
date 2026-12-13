# Guía: capturar lo que Keylinker le manda al mando

Sirve para ver los comandos exactos que usa tu G3 V2. Usa siempre el **mando de prueba** (el mismo en todos los pasos) y no toques nada que diga actualizar o firmware.

## 0. Anota el modo del mando
- Conecta el mando a Keylinker como lo haces siempre y anota cómo está conectado: Bluetooth al teléfono, dongle 2.4G a la PC o cable.
- Anota la versión de firmware que muestre Keylinker, si la muestra.

## 1. Activa el registro de Bluetooth en Android
1. Ajustes > Acerca del teléfono > toca 7 veces **Número de compilación** para activar las Opciones de desarrollador.
2. Ajustes > Sistema > Opciones de desarrollador > activa **Habilitar registro de rastreo de Bluetooth HCI** (en algunos teléfonos se elige "Habilitado" o "Completo", no "Filtrado").
3. Apaga y vuelve a encender el Bluetooth para que empiece a grabar.

## 2. Haz los cambios, uno por uno
Abre Keylinker, conecta el mando y haz **un solo cambio cada vez**, esperando unos 10 segundos entre cambios. Anota la hora exacta de cada uno:

| Hora | Qué cambié (de → a) |
|---|---|
| 14:02:10 | Solo conectar, sin cambiar nada |
| 14:02:30 | Color de luz: rojo → azul |
| 14:02:50 | Brillo: 100 → 50 |
| 14:03:10 | M1: nada → botón A |
| 14:03:30 | Vibración: fuerte → débil |
| 14:03:50 | Zona muerta del stick izquierdo: 5 → 10 |

Con 4 o 5 cambios alcanza para empezar. Al final, deja los ajustes como estaban.

## 3. Saca el archivo
- Opción A (con PC): instala las platform-tools de Android, conecta el teléfono con depuración USB activada y ejecuta `adb bugreport captura.zip`. El archivo está dentro del zip, en `FS/data/misc/bluetooth/logs/btsnoop_hci.log` (o una ruta parecida).
- Opción B (sin PC): Opciones de desarrollador > **Informe de errores** > Informe interactivo, y compártelo cuando termine.

Después apaga el registro de rastreo HCI.

## Si usas un Samsung
En algunos Samsung el archivo no aparece en el bugreport. Antes de seguir con la captura, prueba la consulta de `GUIA-NRF.md`, que no necesita ningún archivo. Si igual quieres la captura: con depuración USB activa, `adb shell dumpsys bluetooth_manager > bt.txt` guarda un resumen con los últimos paquetes (sección "BTSNOOP_LOG_SUMMARY"). Hazlo justo después de los cambios en Keylinker.

## 4. Mándamelo
Sube aquí el `btsnoop_hci.log` (o el zip completo) junto con la tabla de horas. El registro incluye todo el Bluetooth del teléfono en ese rato, así que mejor no usar otros dispositivos Bluetooth mientras grabas.

Si quieres verlo tú mismo: `python tools/decode_btsnoop.py btsnoop_hci.log` muestra cada paquete con su hora, o puedes abrirlo en Wireshark.
