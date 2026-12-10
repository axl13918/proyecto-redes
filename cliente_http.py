"""Cliente HTTP del gerente: consulta los reportes del servidor.

Uso:
    python cliente_http.py estado
    python cliente_http.py inventario
    python cliente_http.py ventas
    python cliente_http.py descargar --salida ventas.csv
    python cliente_http.py estado --host 192.168.10.34
"""
import argparse
import http.client
import json

import config


def pedir(host, puerto, ruta):
    """Hace un GET y regresa (código, cuerpo en bytes)."""
    conexion = http.client.HTTPConnection(host, puerto, timeout=5)
    try:
        conexion.request("GET", ruta)
        respuesta = conexion.getresponse()
        cuerpo = respuesta.read()
        print("GET %s -> %d %s" % (ruta, respuesta.status, respuesta.reason))
        return respuesta.status, cuerpo
    finally:
        conexion.close()


def pedir_json(host, puerto, ruta):
    codigo, cuerpo = pedir(host, puerto, ruta)
    if codigo != 200:
        return None
    return json.loads(cuerpo.decode("utf-8"))


def mostrar_estado(e):
    r = e["resumen"]
    print("\nActualizado: %s" % e["hora"])
    print("Ventas: %d   Total vendido: $%.2f   Productos: %d" % (r["num_ventas"], r["total_vendido"], r["num_productos"]))
    print("\nCajas:")
    if not e["cajas"]:
        print("  (ninguna ha mandado latidos)")
    for c in e["cajas"]:
        print("  %-10s %-15s %-9s recibidos=%d perdidos=%d fuera_de_orden=%d duplicados=%d ventas=%d"
              % (c["caja"], c["ip"], "ACTIVA" if c["activa"] else "INACTIVA", c["recibidos"],
                 c["perdidos"], c["fuera_de_orden"], c["duplicados"], c["ventas_turno"]))
    print("\nStock bajo:")
    if not e["stock_bajo"]:
        print("  (ninguno)")
    for p in e["stock_bajo"]:
        print("  %-20s quedan %d" % (p["nombre"], p["stock"]))


def main():
    parser = argparse.ArgumentParser(description="Consulta de reportes del punto de venta (HTTP)")
    parser.add_argument("comando", choices=["estado", "inventario", "ventas", "descargar"])
    parser.add_argument("--host", default=config.HOST_SERVIDOR)
    parser.add_argument("--puerto", type=int, default=config.PUERTO_HTTP)
    parser.add_argument("--salida", default="ventas.csv", help="archivo donde guardar el CSV")
    args = parser.parse_args()

    try:
        if args.comando == "estado":
            estado = pedir_json(args.host, args.puerto, "/api/estado")
            if estado:
                mostrar_estado(estado)
        elif args.comando == "inventario":
            productos = pedir_json(args.host, args.puerto, "/api/inventario")
            for p in productos or []:
                print("  %-3d %-20s %8.2f  stock=%d" % (p["id"], p["nombre"], p["precio"], p["stock"]))
        elif args.comando == "ventas":
            ventas = pedir_json(args.host, args.puerto, "/api/ventas?limite=20")
            if ventas is not None and not ventas:
                print("  Todavía no hay ventas.")
            for v in ventas or []:
                print("  #%d  %s  %s  $%.2f" % (v["num"], v["fecha"], v["caja"], v["total"]))
        else:
            codigo, cuerpo = pedir(args.host, args.puerto, "/reporte.csv")
            if codigo == 200:
                with open(args.salida, "wb") as f:
                    f.write(cuerpo)
                print("Reporte guardado en %s (%d bytes)" % (args.salida, len(cuerpo)))
    except (OSError, http.client.HTTPException) as e:
        print("No se pudo consultar el servidor HTTP en %s:%d (%s)" % (args.host, args.puerto, e))


if __name__ == "__main__":
    main()
