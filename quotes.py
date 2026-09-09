"""Aritmética de una cotización — subtotal, descuentos, sales tax, total.

Un solo lugar. Lo llaman las rutas al guardar y el renderer al generar el PDF/XLSX;
el editor del dashboard duplica el cálculo en TypeScript SOLO para feedback en vivo
mientras escribes — el número que se imprime y se guarda es el de aquí.

Decimal, no float. Esto es un documento con valor comercial que alguien firma: un
0.1 + 0.2 = 0.30000000000000004 en un total no es un detalle cosmético. Las líneas
llegan con floats (vienen de JSON/jsonb) y se convierten por `str` — Decimal(0.1) es
0.1000000000000000055511151231257827, Decimal("0.1") es 0.1.

Mercado US: los porcentajes son sales tax, no IVA, y no hay retenciones.
"""
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def _d(v) -> Decimal:
    """A Decimal desde lo que venga en el jsonb (int, float, str, None)."""
    return Decimal(str(v)) if v is not None else Decimal(0)


def _money(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def line_total(line) -> Decimal:
    """qty * unit_price, menos el descuento de ESA línea. Se redondea a centavos
    aquí y no al final: es la cifra que el cliente ve en el renglón, y un total que
    no cuadra con la suma de los renglones impresos es una llamada del cliente."""
    bruto = _d(line.get("qty")) * _d(line.get("unit_price"))
    desc = bruto * _d(line.get("discount_pct")) / 100
    return _money(bruto - desc)


def compute_totals(lines, discount_pct=0, tax_rate=0) -> dict:
    """Todos los números de la cotización, en el orden en que se imprimen.

    El descuento global se aplica DESPUÉS de los de línea y ANTES del impuesto —
    que es el orden que espera un comprador y el que hace que el tax se calcule
    sobre lo que realmente se paga."""
    subtotal = _money(sum((line_total(l) for l in lines), Decimal(0)))
    descuento = _money(subtotal * _d(discount_pct) / 100)
    gravable = subtotal - descuento
    impuesto = _money(gravable * _d(tax_rate) / 100)
    return {
        "subtotal": float(subtotal),
        "discount": float(descuento),
        "taxable": float(gravable),
        "tax": float(impuesto),
        "total": float(_money(gravable + impuesto)),
    }


if __name__ == "__main__":
    # Self-check offline. Los casos son los que rompen una implementación con float.
    t = compute_totals([{"qty": 3, "unit_price": 0.335}], tax_rate=8.25)
    # 3 * 0.335 = 1.005 -> HALF_UP da 1.01 (con float da 1.00: 1.005 no es
    # representable y cae por debajo). 1.01 * 8.25% = 0.083325 -> 0.08.
    assert t["subtotal"] == 1.01, t
    assert t["tax"] == 0.08 and t["total"] == 1.09, t

    # Descuento por línea.
    assert line_total({"qty": 10, "unit_price": 5, "discount_pct": 10}) == Decimal("45.00")

    # Global sobre el ya descontado, y el impuesto sobre el neto — no sobre el bruto.
    t = compute_totals(
        [{"qty": 10, "unit_price": 5, "discount_pct": 10}], discount_pct=50, tax_rate=10
    )
    assert t["subtotal"] == 45.0 and t["discount"] == 22.5, t
    assert t["taxable"] == 22.5 and t["tax"] == 2.25 and t["total"] == 24.75, t

    # Cotización vacía: ceros, no una división por cero ni un None.
    assert compute_totals([]) == {
        "subtotal": 0.0, "discount": 0.0, "taxable": 0.0, "tax": 0.0, "total": 0.0
    }

    # Campos ausentes en una línea manual a medio capturar no deben tronar.
    assert line_total({"description": "Labor"}) == Decimal("0.00")

    # El total cuadra con la suma de los renglones impresos (el caso que genera la
    # llamada del cliente: "sus renglones no suman su total").
    lineas = [{"qty": 3, "unit_price": 0.335}, {"qty": 7, "unit_price": 1.115}]
    t = compute_totals(lineas)
    assert t["subtotal"] == float(sum(line_total(l) for l in lineas)), t

    print("quotes offline OK")
