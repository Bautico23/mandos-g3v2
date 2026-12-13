# Guía: preguntarle al mando su versión con nRF Connect (sin PC ni captura)

Con esto sabemos qué protocolo usa tu G3 V2. Es una consulta de **solo lectura**: no cambia ningún ajuste.

## Antes de empezar
- Instala **nRF Connect for Mobile** (de Nordic Semiconductor) desde Play Store.
- Cierra Keylinker por completo, porque se queda con la conexión del mando.
- Usa el mando de prueba, encendido y en modo Bluetooth.
- En nRF Connect **no toques** el botón DFU ni el servicio que empieza con `2de516f0` (es el de firmware).

## Pasos
1. En nRF Connect, pestaña **Scanner** > **Scan**. Busca tu mando (puede llamarse Machenike G3 V2 o tener otro nombre) y toca **Connect**.
2. Busca el servicio que empieza con **`d7f010e0`**. Si no aparece, mándame una captura de pantalla de la lista de servicios y paramos ahí.
3. Dentro de ese servicio:
   - En la característica **`d7f010e2`**, toca el ícono de las tres flechas hacia abajo para activar las notificaciones.
   - En la característica **`d7f010e1`**, toca la flecha hacia arriba (escribir), elige **BYTE ARRAY** y escribe exactamente:
     `57CB81C75E`
     Luego **Send**.
4. En `d7f010e2` aparece un valor nuevo en hex (por ejemplo `0x12-34-...`). Mándame ese valor tal cual, o una captura de pantalla.
5. Si no aparece nada en 5 segundos, prueba lo mismo escribiendo `56C881C73BFF` (pide el nombre del mando) y mándame lo que salga.
6. Toca **Disconnect** al terminar.

## Qué hago yo con la respuesta
La decodifico con `python -m g3v2 decode <hex>`. Me dice el firmware y si tu mando usa el protocolo nuevo (el mismo que ya está descifrado) o el antiguo.
