# Plan: Prototipo Américas

**Estado (2026-11-05):** construido y probado en local, sin commit y sin desplegar. Detalle de lo que quedó y sus límites en `CLAUDE.md`, sección «Prototipo Américas».

## Contexto

Materiales Américas quiere que el cliente haga su pedido **antes de llegar**, desde el link «en línea». El chat ya no enseña precios ni cobra: junta lo que el cliente necesita y sus datos. El vendedor lo ve en el panel, le marca al cliente y confirma la orden. Si no se confirma, el panel se lo recuerda.

Hoy pasa lo contrario: el chat enseña precios en tarjetas, carrito y ticket; el envío solo se paga con tarjeta; y el vendedor no tiene estado «confirmada», seguimiento, cancelación ni recordatorios.

## Decisiones

**Las tomaste tú:**
- Es un **interruptor por cliente** que solo ve el superadmin. Se prende para Américas y los demás clientes no cambian.
- El **recordatorio** sale a los **30 minutos** sin confirmar.
- La **factura** se pide como hoy: constancia, uso de CFDI, correo y aceptar el aviso.
- El seguimiento tiene botones separados, y las cancelaciones salen en **Analítica**: qué productos se cancelan, entre otros datos.

**Las propongo yo (dime si alguna no va):**
1. **Sin pago con tarjeta** con el interruptor prendido: si no hay precio, no hay qué cobrar. El vendedor acuerda precio y pago por teléfono.
2. **El vendedor sí ve los precios del catálogo** en su panel, como referencia para la llamada. Solo se esconden al cliente.
3. **«Sigue sin confirmar» regresa el aviso a las 2 horas**, para que una orden no se olvide. Es un número fácil de cambiar.
4. **Los datos se piden con la hoja del carrito que ya existe, sin cambiarle campos** (lo pediste tú). Solo se le quitan los montos. Por eso sigue pidiendo correo y «Quién recibe», que no estaban en tu lista.
5. **En la sucursal (QR) solo se quitan los precios.** El cliente está ahí, así que no hay teléfono, confirmación ni recordatorios.
6. **El chat no promete fechas** de entrega o recogida: las da el vendedor. **Sin cupones**, porque enseñan montos.
7. **Motivo al cancelar**, para que Analítica diga por qué: Por el precio / No había existencia / Ya no lo necesita / No se le localizó / Otro.

## Cómo queda

### Cliente, en el link en línea
- Tarjetas sin precio. En su lugar dice «El vendedor te confirma el precio». Así también se contesta «¿cuánto cuesta?».
- En el carrito: productos y cantidades, sin totales, y elige **Recoger** o **Envío**.
- **Recoger:** la hoja de hoy: sucursal (si hay varias), nombre, celular, correo y factura si la pide.
- **Envío:** la hoja de hoy: nombre, celular, correo, dirección con quién recibe y factura si la pide.
- Al terminar: «Recibimos tu pedido #N. Un vendedor te llamará al 55… para confirmarlo», con un ticket sin montos.

### Vendedor, en Órdenes

Los envíos también salen en este tablero, para trabajar todo en un solo lugar. Pedidos en línea sigue igual, con los mismos botones.

```
┌───────────────────────────────────────────┐
│ Orden #12  [ENVÍO]            Sin confirmar│
│ Juan Pérez            [Llamar 55 1234 5678]│
│ Calle 5 #20, Col. Centro, Chihuahua        │
│ Requiere factura · Ver datos               │
│ 2× Sellotex gris                  $1,105.00│
│ [        Confirmar orden        ]          │
│ [Ya llamé, sigue sin confirmar]            │
│ [El cliente canceló]                       │
│ Último seguimiento: Ana, 11:30             │
└───────────────────────────────────────────┘
```

- **Confirmar orden** la pasa a «En proceso» como «Confirmada». De ahí se completa como hoy, o se usa «El cliente canceló».
- **Ya llamé, sigue sin confirmar** guarda quién y a qué hora, y apaga el aviso por 2 horas.
- **El cliente canceló** pide el motivo. La orden sale del tablero y queda en el historial y en Analítica.
- **Recordatorio:** una franja arriba de **todas las pantallas** del panel («2 órdenes sin confirmar: #12 Juan Pérez, #15 María López»), con liga a Órdenes. La tarjeta se marca también.

### Analítica

Una sección nueva, «Pedidos por confirmar», que solo sale si hay esos pedidos en el periodo elegido:
- Recibidos, confirmados, cancelados y sin confirmar.
- Productos más cancelados (veces y piezas).
- Motivos de cancelación.

## Implementación

**0. Guardar el plan** como `hardware/PLAN-PROTOTIPO-AMERICAS.md`.

**1. Migración `schema/031_prototipo_americas.sql`**
- `tenants.sin_precios boolean NOT NULL DEFAULT false`.
- `orders.followup_at`, `followup_by`, `cancelled_at`, `cancelled_by`, `cancel_reason`.
- `orders.payment` acepta `'acordar'`, y `orders_envio_link_chk` pasa a permitir envío con `link` o `acordar`.

No hace falta un estado nuevo para confirmar: en estos pedidos, **tomar es confirmar** (`status='taken'`). Se reusan el candado contra dos vendedores a la vez y la validación de nombre de `take_order`, y solo cambia el texto del botón. Lo único nuevo es `status='cancelled'`. `orders.payment = 'acordar'` marca qué pedidos llevan este flujo, así el panel no necesita consultar el interruptor en cada orden.

**2. Interruptor**
- `db._STORE_COLS` + `agent.Store.sin_precios`.
- `admin_routes.set_online` y un switch en `/superadmin/[tid]/en-linea`.
- `/api/me.features` agrega `"sin_precios"`, para que solo esos clientes consulten recordatorios.

**3. Quitar precios desde el servidor**, no solo escondiéndolos, para que no se vean ni en las herramientas del navegador:
- `show_product_card`: `precio: None`. `search_catalog_queries`: sin `price`, así el modelo no lo conoce.
- `build_system_store` + `_SIN_PRECIOS_PROMPT`: nunca dar ni estimar un precio; si lo preguntan, enseñar la tarjeta. Mismo patrón que `_SIN_PEDIDOS_PROMPT`: sin el interruptor, el prompt queda idéntico y no rompe el caché. No se espeja en `main.ipynb`.
- `_pedidos_en_linea` (`agent.py`) sin costos ni fechas. `ORDEN` con textos nuevos, sin total. `build_campaign` sin cupón.
- `/public/config`: `sinPrecios`, `payLink` en falso y sin costos de envío en `online`.
- `db._online_config`: envío disponible aunque no haya pago con tarjeta.
- `POST /public/orders` y `GET /public/orders/{id}`: sin montos ni precio por línea.
- `/public/coupons/check` da 403, y `_crear_link` da 409.

**4. `orders_routes.py`**
- `en_linea()`: con el interruptor, `payment='acordar'`, sin costo de envío, sin fechas y sin exigir tarjeta.
- `CustomerIn`, `ShippingIn` y `factura()` no cambian: se reusan tal cual.
- `build_lines`: un producto sin precio se acepta con $0. Con el interruptor no hay forma de distinguirlo en el chat y el vendedor lo cotiza.
- `POST /{id}/followup` y `POST /{id}/cancel` (`operador`, `motivo`), con las validaciones de `take_order`.
- `GET /reminders`. La regla vive en una sola expresión SQL dentro de `_ORDER_COLS` (`recordar`): 30 min desde la creación, o 2 h desde el último seguimiento. Constantes `RECORDATORIO_MIN` y `REPETIR_HORAS`.
- `list_orders`: incluye envíos con `acordar` y `o.shipping`, y excluye canceladas.
- Excel: estado cancelado y columna de motivo.
- Revisar cada lectura de `status`: `ESTADOS`, `/stats`, `analytics_routes`, `admin_routes.estadisticas`, `online-orders.tsx`. La brecha «creadas − completadas» de Analítica no debe contar canceladas como pendientes.

**5. `dashboard/public/chat.html`**
- `BRAND.sinPrecios` condiciona los lugares que usan `money()`: barra del carrito, renglones, total, envío, hoja de datos, botones, mensajes y ticket.
- La hoja de datos, Recoger/Envío y los pasos de factura se reusan: mismos campos y validaciones (`renderDelivery`, `openCheckout`). En Envío solo cambia que no exige tarjeta, y el botón final manda el pedido sin pago.
- Sin botón de cupón y sin fechas. Agregar al carrito no depende de `card.precio`.
- Cada texto nuevo lleva `t()` y su línea en `EN`.

**6. Panel**
- `orders-board.tsx`: los botones de arriba, liga `tel:`, etiqueta ENVÍO/RECOGER, dirección y marca de recordatorio. Sin la caja «Cobrar en mostrador» en estos pedidos. Los datos de factura se reusan con `FacturaInfo`.
- `online-orders.tsx`: ya muestra entrega, dirección, teléfono y factura; solo se le agregan los botones nuevos y el estado cancelado.
- Nuevo `components/recordatorios.tsx`: la franja, con consulta cada 30 s. Se monta en `app/admin/layout.tsx` y `app/ordenes/layout.tsx`.
- `orders-actions.ts`: `followUp`, `cancelOrder`, `listReminders`.

**7. Analítica**
- `analytics_routes._sections`: bloque `confirmacion`, con los productos sacados de `orders.lines` (jsonb).
- `app/admin/analitica/view.tsx`: la sección. La usa también el superadmin. Sin candado de plan: depende del interruptor.

**8. Documentación:** sección «Prototipo Américas» en `hardware/CLAUDE.md`.

## Verificación

**Sin gastar tokens**
- `../venv/bin/python tests.py` con `test_prototipo_americas` nuevo:
  - Con el interruptor no sale precio en tarjeta, búsqueda, `/public/config` ni orden.
  - Sin el interruptor, el prompt queda byte por byte igual.
  - Envío sin tarjeta aceptado.
  - La regla de `recordar`, en 30 min y 2 h.
  - Las transiciones de cancelar.
- `python orders_routes.py`, que es el self-check de la orden.
- `cd dashboard && npm run build`.

**En local con `./dev.sh`, tenant de prueba con el interruptor prendido**
- Navegador en `<slug>.localhost:3000`: pedido de recoger y pedido de envío, con factura y sin ella. Revisar que `document.body.innerText` no traiga `$` en ningún paso.
- QR de sucursal: sin precios, y la orden llega como siempre.
- Panel: el recordatorio sale al adelantar `created_at` en la base local; probar los tres botones; revisar Analítica y el Excel.
- Otro tenant sin el interruptor: precios, tarjeta y cupones como hoy.

**Prueba en vivo con Claude:** preguntar precios («¿cuánto cuesta el sellotex?», «¿cuál es el más barato?») y un pedido normal, para confirmar que nunca dé un número. Máximo $0.50.

## Fuera de esta entrega
- Sonido, notificaciones del navegador y WhatsApp: el aviso vive en el panel, como pediste. Se agregan si los vendedores no tienen el panel a la vista.
- Exportar a CSV la sección nueva de Analítica.

## Bloqueo antes de usarlo con clientes reales
`privacidad.html` todavía tiene corchetes sin llenar (domicilio, correo, plazos y más). Este flujo captura celular y dirección de cada pedido, así que **no se debe desplegar hasta llenarlos**.
