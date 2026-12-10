"""Caja del punto de venta (cliente TCP, en consola).

Uso:
    python cliente_tcp.py --caja CAJA-1
    python cliente_tcp.py --caja CAJA-2 --host 192.168.10.34

Además de la conexión TCP para las operaciones, arranca en segundo plano el
envío de latidos UDP (ver cliente_udp.py).
"""
import argparse
import json
import socket

import config
from cliente_udp import LatidoUDP


class ErrorConexion(Exception):
    pass


class ClienteTCP:
    def __init__(self, host=config.HOST_SERVIDOR, puerto=config.PUERTO_TCP, tiempo_espera=5):
        self.host = host
        self.puerto = puerto
        self.tiempo_espera = tiempo_espera
        self.sock = None
        self.archivo = None

    def conectar(self):
        try:
            self.sock = socket.create_connection((self.host, self.puerto), timeout=self.tiempo_espera)
        except OSError as e:
            self.sock = None
            raise ErrorConexion("No se pudo conectar con %s:%d (%s)" % (self.host, self.puerto, e))
        self.archivo = self.sock.makefile("rwb")

    def cerrar(self):
        if self.sock is None:
            return
        try:
            self.enviar("salir")
        except ErrorConexion:
            pass
        self._liberar()

    def _liberar(self):
        for objeto in (self.archivo, self.sock):
            try:
                if objeto is not None:
                    objeto.close()
            except OSError:
                pass
        self.archivo = None
        self.sock = None

    def enviar(self, accion, **datos):
        """Manda una petición y regresa la respuesta (dict).

        Si la conexión falla NO se reenvía sola: una venta podría haberse
        registrado aunque no llegara la respuesta, y reenviarla la duplicaría.
        """
        if self.sock is None:
            self.conectar()
        mensaje = dict(datos, accion=accion)
        try:
            self.archivo.write((json.dumps(mensaje) + "\n").encode("utf-8"))
            self.archivo.flush()
            linea = self.archivo.readline()
        except OSError as e:           # incluye timeout y conexión reiniciada
            self._liberar()
            raise ErrorConexion("Se perdió la comunicación con el servidor (%s)" % e)
        if not linea:
            self._liberar()
            raise ErrorConexion("El servidor cerró la conexión")
        try:
            return json.loads(linea.decode("utf-8"))
        except ValueError:
            self._liberar()
            raise ErrorConexion("Respuesta inválida del servidor")


# ---------------------------------------------------------------- consola
def leer_entero(texto, minimo=None):
    try:
        valor = int(input(texto).strip())
    except ValueError:
        print("  Debe ser un número entero.")
        return None
    if minimo is not None and valor < minimo:
        print("  Debe ser mayor o igual a %d." % minimo)
        return None
    return valor


def mostrar_productos(productos):
    print("\n  ID  %-20s %10s %7s" % ("Producto", "Precio", "Stock"))
    for p in productos:
        print("  %-3d %-20s %10.2f %7d" % (p["id"], p["nombre"], p["precio"], p["stock"]))


def mostrar_ticket(venta):
    print("\n  ---- Venta #%d (%s) %s ----" % (venta["num"], venta["caja"], venta["fecha"]))
    for d in venta["detalles"]:
        print("  %-18s %3d x %7.2f = %9.2f" % (d["nombre"], d["cantidad"], d["precio"], d["subtotal"]))
    print("  TOTAL: $%.2f" % venta["total"])


def pedir(cliente, accion, **datos):
    """Envía la petición y regresa los datos, o None si hubo un error."""
    try:
        respuesta = cliente.enviar(accion, **datos)
    except ErrorConexion as e:
        print("  [Error de red] %s" % e)
        return None
    if not respuesta.get("ok"):
        print("  [Error] %s" % respuesta.get("mensaje"))
        return None
    return respuesta["datos"]


def hacer_venta(cliente, caja, contador):
    items = []
    print("  Captura productos (Enter vacío en el ID para terminar)")
    while True:
        texto = input("  ID del producto: ").strip()
        if texto == "":
            break
        try:
            id_producto = int(texto)
        except ValueError:
            print("  Debe ser un número entero.")
            continue
        cantidad = leer_entero("  Cantidad: ", 1)
        if cantidad is not None:
            items.append({"id": id_producto, "cantidad": cantidad})
    if not items:
        print("  Venta cancelada.")
        return
    venta = pedir(cliente, "registrar_venta", caja=caja, items=items)
    if venta:
        contador[0] += 1
        mostrar_ticket(venta)


def menu(cliente, caja, contador):
    while True:
        print("\n===== %s =====" % caja)
        print("1. Ver productos")
        print("2. Registrar venta")
        print("3. Agregar producto")
        print("4. Reabastecer producto")
        print("5. Historial de ventas")
        print("6. Productos con stock bajo")
        print("0. Salir")
        opcion = input("Opción: ").strip()

        if opcion == "1":
            productos = pedir(cliente, "listar_productos")
            if productos is not None:
                mostrar_productos(productos)
        elif opcion == "2":
            hacer_venta(cliente, caja, contador)
        elif opcion == "3":
            nombre = input("  Nombre: ").strip()
            try:
                precio = float(input("  Precio: ").strip())
            except ValueError:
                print("  El precio debe ser un número.")
                continue
            stock = leer_entero("  Stock inicial: ", 0)
            if stock is not None:
                nuevo = pedir(cliente, "agregar_producto", nombre=nombre, precio=precio, stock=stock)
                if nuevo:
                    print("  Producto agregado con id %d." % nuevo["id"])
        elif opcion == "4":
            id_producto = leer_entero("  ID del producto: ")
            cantidad = leer_entero("  Cantidad a agregar: ", 1)
            if id_producto is not None and cantidad is not None:
                producto = pedir(cliente, "reabastecer", id=id_producto, cantidad=cantidad)
                if producto:
                    print("  %s ahora tiene %d en stock." % (producto["nombre"], producto["stock"]))
        elif opcion == "5":
            ventas = pedir(cliente, "historial", limite=10)
            if ventas is not None:
                if not ventas:
                    print("  Todavía no hay ventas.")
                for v in ventas:
                    print("  #%d  %s  %s  $%.2f" % (v["num"], v["fecha"], v["caja"], v["total"]))
        elif opcion == "6":
            bajos = pedir(cliente, "stock_bajo")
            if bajos is not None:
                if bajos:
                    mostrar_productos(bajos)
                else:
                    print("  No hay productos con stock bajo.")
        elif opcion == "0":
            break
        else:
            print("  Opción no válida.")


def main():
    parser = argparse.ArgumentParser(description="Caja del punto de venta")
    parser.add_argument("--host", default=config.HOST_SERVIDOR, help="IP del servidor")
    parser.add_argument("--tcp", type=int, default=config.PUERTO_TCP)
    parser.add_argument("--udp", type=int, default=config.PUERTO_UDP)
    parser.add_argument("--caja", default="CAJA-1", help="nombre de esta caja (máx. 20 caracteres)")
    parser.add_argument("--sin-latido", action="store_true", help="no enviar latidos UDP")
    args = parser.parse_args()

    cliente = ClienteTCP(args.host, args.tcp)
    try:
        cliente.conectar()
    except ErrorConexion as e:
        print(e)
        return
    print("Conectado a %s:%d" % (args.host, args.tcp))

    contador = [0]      # ventas hechas en este turno (lista para poder modificarla desde otras funciones)
    latido = None
    if not args.sin_latido:
        latido = LatidoUDP(args.caja, args.host, args.udp, ventas=lambda: contador[0])
        latido.iniciar()

    try:
        menu(cliente, args.caja, contador)
    except (KeyboardInterrupt, EOFError):
        print()
    finally:
        if latido:
            latido.detener()
        cliente.cerrar()
        print("Caja cerrada.")


if __name__ == "__main__":
    main()
