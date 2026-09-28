# Comparación de modelos

## claude-haiku-4-5 — techo
**Cliente:** Tengo el techo del cuarto dañado por humedad, se está cayendo el aplanado y tiene manchas negras  
_(83.4 s)_
> Veo que el techo tiene daño por humedad — manchas oscuras y el aplanado se está desprendiendo.

> ¿De dónde viene el agua?

- chips: Es lluvia, gotea el techo · Podría ser una tubería · No sé, quiero ayuda
**Cliente:** Es lluvia, gotea el techo  
_(1.8 s)_
> ¿Sigue goteando ahorita, o ya está seco?

- chips: Sigue goteando · Ya paró, solo veo el daño · Entra agua cuando llueve fuerte
**Cliente:** Ya paró, solo veo el daño  
_(1.6 s)_
> ¿Más o menos cuántos metros cuadrados tiene el área dañada en el techo?

- chips: Menos de 1 metro cuadrado · Entre 1 y 3 metros cuadrados · Más de 3 metros cuadrados
**Cliente:** Entre 1 y 3 metros cuadrados  
_(2.2 s)_
> Perfecto. Vamos a arreglarlo desde arriba — impermeabilizando la azotea para que no vuelva a entrar agua — y desde adentro — raspando lo suelto, tapando los hoyos y pintando.

> ¿La azotea es plana o tiene inclinación?

- chips: Plana · Con inclinación · No sé

**Falló:** muestra_tarjetas, impermeabilizante, pintura_para_interior, lista_de_pasos, pasos_coinciden, boton_kit

## claude-haiku-4-5 — techo
**Cliente:** Tengo el techo del cuarto dañado por humedad, se está cayendo el aplanado y tiene manchas negras  
_(84.3 s)_
> Veo el daño — es humedad que está desprendiendo el aplanado y dejando manchas.

> Lo primero que necesito saber: ¿de dónde viene el agua?

- chips: Es lluvia que gotea del techo · Podría ser una tubería de arriba · No sé, quiero ayuda
**Cliente:** Es lluvia, gotea el techo  
_(1.9 s)_
> Entendido — lluvia que entra por la azotea.

> ¿Sigue goteando ahorita, o ya está seco después de la lluvia?

- chips: Sigue goteando agua ahora · Ya paró, solo veo el daño seco · No sé bien
**Cliente:** Ya paró, solo veo el daño  
_(1.9 s)_
> Perfecto. Ahora necesito saber el tamaño del área dañada para calcular cuánto material necesitas.

> ¿Aproximadamente cuántos metros cuadrados tiene el daño?

- chips: Menos de 1 metro cuadrado · Entre 1 y 3 metros cuadrados · Más de 3 metros cuadrados
**Cliente:** Entre 1 y 3 metros cuadrados  
_(24.9 s)_
> Necesitamos reparar dos cosas: arriba, impermeabilizar la azotea para que no vuelva a entrar lluvia; adentro, raspar lo suelto, tapar los hoyos y pintar de nuevo.

> Si no impermeabilizas arriba, en la próxima lluvia el techo se vuelve a dañar y el arreglo sale más caro.

> Membrana impermeabilizante para la azotea — 
> rinde 1 m² por litro
> , así que necesitas algo más de 3 litros para los 3 m². El galón que tenemos te cubre bien.

> Pintura blanca para el techo interior — 
> típicamente rinde 10 m² por litro en una mano
> , pero van a ser dos manos, así que necesitas aproximadamente 0.6 galones.

> También necesitas una espátula para raspar lo suelto y una brocha para aplicar la pintura.

> Perfecto — tienes todo lo que necesitas. La membrana azul se aplica en la azotea; la rasqueta y la brocha están en Pintura, y la pintura está en el mismo pasillo. Todos estos productos están en stock.

**Pasos:**
1. Impermeabiliza la azotea con la membrana
2. Raspa lo suelto del techo interior con la espátula
3. Pinta el techo interior con pintura blanca y brocha
- 🃏 **GALON 3.78 LTS CREST BLUEFENCE MEMBRANA IMPERMEABILIZANTE** [paso 1] — Impermeabiliza la azotea para que no vuelva a entrar lluvia
- 🃏 **Espátula para masilla 3 pulgadas** [paso 2] — Para raspar el aplanado suelto del techo
- 🃏 **Pintura exterior impermeable blanca 1 galón** [paso 3] — Pintura blanca interior para cubrir el daño
- 🃏 **Brocha de cerdas naturales 3 pulgadas** [paso 3] — Brocha para aplicar la pintura en el techo
- chips: Quiero ver otras opciones · Tengo otra duda · Necesito algo más

**Falló:** pintura_para_interior

## claude-haiku-4-5 — techo_compra
**Cliente:** Se me está cayendo el aplanado del techo por la lluvia, necesito varias herramientas para arreglarlo  
_(83.2 s)_
> Entendido — el aplanado se está cayendo por la lluvia.

> ¿Aproximadamente cuántos metros cuadrados tiene el área dañada?

- chips: Menos de 1 metro cuadrado · Entre 1 y 3 metros cuadrados · Más de 3 metros cuadrados
**Cliente:** Como 2 metros cuadrados  
_(2.5 s)_
> Perfecto, con 2 metros cuadrados tenemos claro lo que necesitas.

> Ahora bien — ¿el agua sigue entrando por el techo, o ya está seco?

- chips: Sigue goteando agua · Ya está seco, solo veo el daño · No sé, quiero ayuda

**Falló:** muestra_tarjetas, impermeabilizante, pintura_para_interior, lista_de_pasos, pasos_coinciden, boton_kit

## claude-haiku-4-5 — techo_compra
**Cliente:** Se me está cayendo el aplanado del techo por la lluvia, necesito varias herramientas para arreglarlo  
_(83.2 s)_
> Entiendo — el aplanado se cae por la lluvia, eso es un trabajo de reparación completo.

> ¿Aproximadamente cuántos metros cuadrados de techo dañado tienes?

- chips: Menos de 1 m² · Entre 1 y 3 m² · Más de 3 m²
**Cliente:** Como 2 metros cuadrados  
_(15.9 s)_
> Necesitas arreglar el daño que ya está en el techo, y también proteger la azotea para que la lluvia no vuelva a entrar — son dos trabajos en uno.

> Si no impermeabilizas arriba, en la próxima lluvia se va a volver a manchar y el arreglo sale más caro.

> Aquí está todo lo que necesitas:

> La pasta de Cemenquin viene en caja de 21.3 kg — te sobra bastante porque una caja cubre mucho más de 2 m², pero es lo que hay en el catálogo. La pintura es de 1 galón y debería alcanzarte para dos manos en esa área.

**Pasos:**
1. Impermeabiliza la azotea con el impermeabilizante
2. Raspa lo suelto del techo con la espátula
3. Tapa los hoyos con la pasta
4. Pinta el techo con la pintura y la brocha
- 🃏 **GALON 3.78 LTS CREST BLUEFENCE MEMBRANA IMPERMEABILIZANTE** [paso 1] — Para proteger la azotea y que no entre agua en la próxima lluvia.
- 🃏 **Espátula para masilla 3 pulgadas** [paso 2] — Para raspar lo suelto del aplanado.
- 🃏 **READY MIX CEMENQUIN PASTA CAJA 21.3 KG** [paso 3] — Para tapar los hoyos y grietas del techo.
- 🃏 **Pintura exterior impermeable blanca 1 galón** [paso 4] — Pintura blanca impermeable para acabado final del techo reparado.
- 🃏 **Brocha de cerdas naturales 3 pulgadas** [paso 4] — Para aplicar la pintura.
- chips: Quiero ver otras opciones · Tengo otra duda · Necesito algo más

**Falló:** pintura_para_interior, cantidad_pasta_y_pintura

## claude-haiku-4-5 — pilas
**Cliente:** Necesito pilas  
_(82.0 s)_
> ¿Para qué las vas a usar?

- chips: Control remoto o reloj · Juguetes o videojuegos · Algo más
**Cliente:** Para el control de la tele  
_(3.4 s)_
> Para el control remoto te recomiendo pilas alcalinas — se gastan lentamente en ese uso y no pierden carga mientras no las usas.

> ¿Qué tamaño usas, AA o AAA?

- chips: AA (las más grandes) · AAA (las más pequeñas) · No sé cuál es
**Cliente:** AAA  
_(3.0 s)_
> Para control remoto, las alcalinas AAA son lo indicado.

- 🃏 **46316 AL-AAA PILA ALCALINA TAMAÑO AAA VOLTECH** — Alcalinas, ideales para control remoto — duran mucho tiempo en uso ligero.
- chips: Quiero ver otras opciones · Tengo otra duda · Necesito algo más

**Falló:** nada

## claude-haiku-4-5 — pilas
**Cliente:** Necesito pilas  
_(81.9 s)_
> ¿Para qué las vas a usar?

- chips: Control remoto o reloj · Juguetes o videojuegos · Otro uso
**Cliente:** Para el control de la tele  
_(1.3 s)_
> ¿Qué tamaño necesitas — AA, AAA, o C?

- chips: AA · AAA · No sé cuál es
**Cliente:** AAA  
_(4.1 s)_
> Para un control remoto, las alcalinas te van perfecto — duran bastante tiempo en ese uso y no pierden carga estando sin usar.

- 🃏 **46316 AL-AAA PILA ALCALINA TAMAÑO AAA VOLTECH** — Alcalinas AAA para el control de la tele.
- chips: Quiero ver otras opciones · Tengo otra duda · Necesito algo más

**Falló:** nada



## Eval de fichas — acierto en top 3 (30 preguntas)

- Frase del cliente tal cual: 29/30 (97%)
- Query escrita por Haiku: 29/30 (97%)

| ok | pregunta | query de Haiku | top 3 |
|---|---|---|---|
| ✓ | se me filtra agua de la cisterna por las juntas | cisterna fugas juntas filtraciones | Cisternas p2, Cisternas p3, Cisternas p1 |
| ✓ | cómo impermeabilizo mi cisterna de concreto | impermeabilizar cisterna concreto | Cisternas p2, Cisternas p3, Humedades p2 |
| ✓ | estoy construyendo un aljibe, qué pongo entre los colados para que no se filtre | impermeabilización aljibe cisterna filtraciones | Cisternas p2, Cisternas p3, Cisternas p1 |
| ✓ | qué sellador uso en las juntas de mi tanque de concreto | tanque concreto juntas sellador | Cisternas p2, Cisternas p3, Cisternas p1 |
| ✓ | cuánto rinde el SELLORETEX | selloretex rendimiento | Cisternas p2, Cisternas p3, Cisternas p6 |
| ✓ | cuánto tarda en secar el sellador de poliuretano | sellador poliuretano tiempo secado | Cisternas p2, Cisternas p3, Humedades p3 |
| ✓ | tiene una grieta mi cisterna y sale agua con presión | grieta cisterna fuga agua | Cisternas p3, Humedades p2, Cisternas p2 |
| ✓ | la esquina entre el piso y la pared de la cisterna está agrietada | grieta cisterna piso pared | Cisternas p3, Cisternas p2, Humedades p2 |
| ✓ | cuánto sellotex gris necesito por metro para la cisterna | sellotex gris cisterna | Cisternas p4, Cisternas p3, Cisternas p2 |
| ✓ | cuánta agua le echo a un saco de sellotex | sellotex agua proporción | Humedades p2, Cisternas p3, Humedades p3 |
| ✓ | cuándo puedo volver a llenar la cisterna después de impermeabilizarla | cisterna impermeabilizar llenar tiempo secado | Cisternas p2, Cisternas p3, Cisternas p4 |
| ✗ | cuánto tiempo espero entre la primera y la segunda mano en el tanque | tanque manos tiempo secado | Cisternas p2, Cisternas p3, Cisternas p1 |
| ✓ | cuánto rinde el sellotex uh del acabado | Sellotex UH rendimiento | Cisternas p6, Cisternas p4, Humedades p2 |
| ✓ | es seguro el impermeabilizante para el agua que tomamos | impermeabilizante agua potable tanque cisternas | Cisternas p2, Cisternas p3, Humedades p2 |
| ✓ | cómo limpio la cisterna antes de impermeabilizar | cisternas limpieza impermeabilización | Cisternas p2, Cisternas p3, Cisternas p1 |
| ✓ | tengo una fisura chiquita en el aplanado del tanque | fisura aplanado tanque | Cisternas p3, Humedades p2, Cisternas p2 |
| ✓ | qué garantía tiene retex | garantía Retex | Humedades p5, Cisternas p6, Humedades p2 |
| ✓ | tengo manchas blancas en la pared | manchas blancas pared salitre humedad | Humedades p3, Humedades p2, Cisternas p4 |
| ✓ | se me está cayendo la pintura por la humedad en la parte de abajo del muro | humedad salitre muro pintura | Humedades p3, Humedades p2, Cisternas p3 |
| ✓ | la pared suda, como que llora agua | humedades pared agua sudor | Humedades p2, Humedades p3, Cisternas p3 |
| ✓ | cómo tapo una grieta por donde entra agua en el muro | grieta agua muro impermeabilizar | Cisternas p3, Humedades p2, Humedades p3 |
| ✓ | en cuánto tiempo endurece el aquaplug | aquaplug endurece tiempo secado | Cisternas p3, Cisternas p2, Humedades p2 |
| ✓ | cuándo puedo pintar la pared después de quitarle la humedad | humedad secado pintura | Cisternas p2, Humedades p2, Humedades p3 |
| ✓ | cómo sé si la pared ya está seca para pintarla | pared seca pintar humedad | Cisternas p2, Humedades p3, Humedades p2 |
| ✓ | mi muro tiene muchísima filtración, le sale agua | filtración agua muro | Cisternas p3, Humedades p2, Humedades p3 |
| ✓ | tengo salitre en la barda del patio | salitre barda humedad | Humedades p2, Humedades p3, Cisternas p2 |
| ✓ | cómo quito el salitre | salitre quitar eliminar humedad | Humedades p2, Cisternas p2, Humedades p3 |
| ✓ | cuánto sellotex blanco va en la segunda capa para la humedad de mi pared | humedad salitre sellotex blanco segunda capa | Humedades p3, Cisternas p4, Humedades p2 |
| ✓ | la humedad sube del piso por la pared de mi recámara | humedad sube piso pared | Cisternas p2, Cisternas p3, Humedades p2 |
| ✓ | con qué tapo un hoyo del que sale agua | hoyo agua goteo filtración | Humedades p2, Cisternas p3, Humedades p3 |

Fecha: 2026-09-27. Tienda local "Sucursal Centro" con las 2 fichas de Retex (Cisternas y Tanques, Humedades y Salitre).

Historia de esta tabla:
- Con filtro por documento (`documento_id` en `consultar_fichas`): 97%. El único fallo fue que Haiku escogió la ficha equivocada 3 de 3 veces ("llenar la cisterna" → Humedades); sin el filtro, la misma búsqueda sí encontraba la página. El filtro se usó en 10 de 30 preguntas y nunca ayudó → se quitó.
- Sin filtro, con el ejemplo "manchas blancas → salitre eflorescencia humedad muro" en el schema: 97% y 90% en dos corridas. Haiku copiaba el ejemplo (metía "salitre" en preguntas de cisterna) y a veces soltaba el nombre del producto → se cambió por una regla sin ejemplo concreto.
- Con la regla nueva: 97% en 3 corridas seguidas (la de arriba es una). Queda "mano" vs "capa" (la ficha dice "capa").

Decisión: ≥90% → búsqueda de texto de Postgres, sin embeddings. Volver a correr con más fichas reales (Retex trae ~20) antes de concluir para todas las marcas: `../venv/bin/python eval_fichas.py "<tienda>"`.


## Eval de fichas con 49 guías de Retex (2026-09-27, tercera vuelta)

Mismas 41 preguntas, calificando por contenido (la página tiene que traer el dato, o ser de la guía correcta en síntomas). Consultas de Haiku guardadas; dos corridas.

| Configuración | Corrida 1 | Corrida 2 |
|---|---|---|
| Solo palabras (antes) | 37% (frase del cliente) | — |
| Híbrida, solo consulta de Haiku | 76% | 80% |
| Híbrida + guía | 88% | 85% |
| Solo vectores + guía | 90% | 83% |
| **Híbrida + guía + frase del cliente + productos exactos (la que quedó)** | **93%** | **90%** |

- Partir por secciones en vez de páginas: mismo promedio (gana Aquaplug, pierde otras); descartado.
- Aviso de producto: salta en 3–4 de 41 preguntas, casi siempre el caso real (Haiku escribió "Selloflex" por "sellotex").
- Prueba en vivo (6 casos): humedad → pregunta la guía → cita + tarjeta + link; salitre → citas sin el ácido; llave → vendedor; brochas → tarjeta normal.
