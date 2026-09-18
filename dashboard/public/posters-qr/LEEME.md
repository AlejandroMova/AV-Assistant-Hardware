# Pósters QR — generador por tienda

Un solo diseño (`poster_plantilla.html`) + un JSON por tienda = un póster por sucursal,
con su QR, su logo y sus colores.

**Esto es para iterar el diseño en local.** La generación real por tenant (logo y
color de `/admin/marca`, QR de cada tienda) corre sola desde `hardware/poster_gen.py`
cada vez que cambia la marca, y sube el resultado a `/admin/impresos` — no toca
`tiendas.json`. Si cambias `poster_plantilla.html` aquí, ese cambio también aplica
al generador automático (lee el mismo archivo); si cambias `tiendas.json`, es solo
para tus pruebas locales.

## Instalación

```bash
pip install playwright
playwright install chromium
```

## Uso

1. Pon el QR de cada tienda en `plantilla/qr/<nombre>.png` (PNG cuadrado, fondo blanco).
2. Pon el logo en `assets/` (PNG con transparencia).
3. Agrega la tienda en `tiendas.json`.
4. Corre:

```bash
python generar_posters.py                   # PNG a 300 dpi (imprenta)
python generar_posters.py --formato pdf     # PDF carta
python generar_posters.py --formato html    # solo HTML, sin Playwright
python generar_posters.py --tienda centro   # una sola tienda
```

Los archivos salen en `plantilla/salida/`.

## tiendas.json

`defaults` aplica a todas las tiendas; cada entrada de `tiendas` sobrescribe solo lo que cambie.

| Token | Para qué sirve |
|---|---|
| `nombre` | Nombre del archivo de salida |
| `LOGO`, `QR`, `MASCOTA` | Rutas de imagen (se incrustan en base64) |
| `ETIQUETA` | Texto pequeño arriba a la izquierda |
| `TITULAR_L1`, `TITULAR_L2` | Las dos líneas del titular |
| `TAM_TITULAR` | Tamaño del titular en px — bájalo si la frase es larga |
| `SUBTITULO` | Frase de apoyo |
| `CTA` | Texto junto al QR |
| `PIE_1`, `PIE_2`, `PIE_3` | Los tres puntos del pie |
| `COLOR_FONDO` | Fondo del póster |
| `COLOR_ACENTO` | CTA y puntos del pie |
| `COLOR_TITULAR`, `COLOR_SUB` | Texto del titular y del subtítulo |
| `COLOR_FONDO_PIE`, `COLOR_TEXTO_PIE`, `COLOR_LINEA_PIE` | Barra inferior |

## Dos reglas para que no se rompa

- **Contraste**: el titular y el subtítulo deben leerse sobre `COLOR_FONDO`. Fondo oscuro → texto blanco; fondo claro → texto oscuro.
- **Largo del titular**: dos líneas máximo. El área útil es de 656px, pero usa **620px como techo seguro**: si una línea lo pasa, se parte en una tercera y el diseño se descuadra. Referencia medida en Archivo Black: 80px para 12 caracteres, 70px para 16, 66px para 16 con espacios, 56px para 21. Si dudas, baja `TAM_TITULAR` o acorta la frase.

## Guía rápida de tamaños

816 × 1056 px = carta (8.5 × 11 in) a 96 dpi. El PNG sale a 300 dpi (2550 × 3300 px),
listo para imprenta. Para tabloide o A3 solo escala el PNG: el diseño es vectorial salvo
el logo, la mascota y el QR.
