"""Servidor TCP del punto de venta.

Protocolo: cada mensaje es un objeto JSON en una sola línea (termina en \\n).
  Petición:  {"accion": "registrar_venta", ...datos...}
  Respuesta: {"ok": true, "datos": ...}  o  {"ok": false, "error": codigo, "mensaje": texto}

Se usa TCP porque una venta o un cambio de inventario no se puede perder ni
llegar desordenado.
"""
import json
import logging
import socket
import threading

import config
from almacen import ErrorPDV

MAX_LINEA = 64 * 1024     # tamaño máximo de un mensaje
TIEMPO_ESPERA = 60        # segundos sin actividad antes de cerrar la conexión

log = logging.getLogger("pdv")


def _ok(datos=None):
    return {"ok": True, "datos": datos}


def _error(codigo, mensaje):
    return {"ok": False, "error": codigo, "mensaje": mensaje}


class ServidorTCP:
    def __init__(self, almacen, host=config.HOST_ESCUCHA, puerto=config.PUERTO_TCP):
        self.almacen = almacen
        self.activo = False
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Permite reiniciar el servidor sin esperar a que el puerto se libere
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, puerto))
        self.sock.listen(10)
        self.puerto = self.sock.getsockname()[1]

        self.acciones = {
            "ping": lambda m: {"pong": True},
            "listar_productos": lambda m: almacen.listar_productos(),
            "agregar_producto": lambda m: almacen.agregar_producto(m.get("nombre"), m.get("precio"), m.get("stock")),
            "reabastecer": lambda m: almacen.reabastecer(m.get("id"), m.get("cantidad")),
            "registrar_venta": lambda m: almacen.registrar_venta(m.get("caja"), m.get("items")),
            "historial": lambda m: almacen.historial(m.get("limite", 10)),
            "stock_bajo": lambda m: almacen.stock_bajo(m.get("umbral")),
        }

    def iniciar(self):
        self.activo = True
        threading.Thread(target=self._aceptar, daemon=True).start()

    def detener(self):
        self.activo = False
        self.sock.close()

    def _aceptar(self):
        while self.activo:
            try:
                cliente, direccion = self.sock.accept()
            except OSError:
                break
            # Un hilo por cliente para poder atender varias cajas a la vez
            threading.Thread(target=self._atender, args=(cliente, direccion), daemon=True).start()

    def _atender(self, cliente, direccion):
        origen = "%s:%d" % direccion
        self.almacen.registrar_evento("TCP", "Conexión abierta desde " + origen)
        cliente.settimeout(TIEMPO_ESPERA)
        archivo = cliente.makefile("rwb")
        try:
            while True:
                linea = archivo.readline(MAX_LINEA + 1)
                if not linea:
                    break                                   # el cliente cerró la conexión
                if len(linea) > MAX_LINEA or not linea.endswith(b"\n"):
                    self._responder(archivo, _error("mensaje_invalido", "Mensaje demasiado largo o incompleto"))
                    break
                respuesta = self._procesar(linea)
                self._responder(archivo, respuesta)
                if respuesta.get("datos") == "adios":
                    break
        except socket.timeout:
            self.almacen.registrar_evento("TCP", "Tiempo de espera agotado con " + origen)
        except OSError:
            self.almacen.registrar_evento("TCP", "Conexión perdida con " + origen)
        finally:
            try:
                archivo.close()
            except OSError:
                pass
            cliente.close()
            self.almacen.registrar_evento("TCP", "Conexión cerrada con " + origen)

    @staticmethod
    def _responder(archivo, respuesta):
        archivo.write((json.dumps(respuesta, ensure_ascii=False) + "\n").encode("utf-8"))
        archivo.flush()

    def _procesar(self, linea):
        try:
            mensaje = json.loads(linea.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return _error("json_invalido", "El mensaje no es un JSON válido")
        if not isinstance(mensaje, dict) or not isinstance(mensaje.get("accion"), str):
            return _error("mensaje_invalido", "Falta el campo 'accion' (texto)")

        accion = mensaje["accion"]
        if accion == "salir":
            return _ok("adios")
        funcion = self.acciones.get(accion)
        if funcion is None:
            return _error("accion_desconocida", "No existe la acción '%s'" % accion)
        try:
            return _ok(funcion(mensaje))
        except ErrorPDV as e:
            return _error(e.codigo, e.mensaje)
        except Exception:
            log.exception("Error interno al procesar %s", accion)
            return _error("error_interno", "Error interno del servidor")
