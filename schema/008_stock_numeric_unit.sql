-- stock era integer -- material a granel (KG/M3/MTS) trae existencia fraccionaria
-- ("21.4 KG") y el INSERT completo tronaba en vez de solo esa fila (ver agent.py,
-- que ya castea a float en parse_catalog). numeric, igual que price.
ALTER TABLE catalog_items ALTER COLUMN stock TYPE numeric;

-- Unidad de medida del stock (PZ, KG, MTS, M3, PU, ...) -- sin esto "21.4" es
-- ambiguo para el cliente y para el agente al armar la respuesta. NULL si el CSV
-- no la trae (la mayoría de exports no la separan de la existencia).
ALTER TABLE catalog_items ADD COLUMN unit text;
