"""Datos del punto de venta: productos, ventas, estado de las cajas y eventos.

Todos los servidores (TCP, UDP y HTTP) comparten un mismo Almacen, por eso
cada operación usa un candado (Lock) para que dos hilos no modifiquen el
inventario al mismo tiempo.
"""
import json
import logging
import os
import threading
import time
from collections import deque
from datetime import datetime

import config

log = logging.getLogger("pdv")

# Productos iniciales (los mismos del proyecto PDV en Java)
PRODUCTOS_INICIALES = [
    {"id": 1, "nombre": "Coca Cola", "precio": 25.0, "stock": 50},
    {"id": 2, "nombre": "Pan", "precio": 8.5, "stock": 30},
    {"id": 3, "nombre": "Leche", "precio": 22.0, "stock": 40},
    {"id": 4, "nombre": "Agua", "precio": 10.0, "stock": 60},
]


class ErrorPDV(Exception):
    """Error de negocio: se le avisa al cliente con un código y un mensaje."""
    codigo = "error"

    def __init__(self, mensaje):
        super().__init__(mensaje)
        self.mensaje = mensaje


class ProductoNoEncontrado(ErrorPDV):
    codigo = "producto_no_encontrado"


class StockInsuficiente(ErrorPDV):
    codigo = "stock_insuficiente"


class DatoInvalido(ErrorPDV):
    codigo = "dato_invalido"


def _es_entero(valor):
    # bool es subclase de int en Python, por eso se descarta aparte
    return isinstance(valor, int) and not isinstance(valor, bool)


def _es_numero(valor):
    return isinstance(valor, (int, float)) and not isinstance(valor, bool)


def _guardar_json(ruta, datos):
    # Se escribe en un archivo temporal y luego se reemplaza, así no queda
    # un archivo a medias si el programa se cierra justo al guardar.
    temporal = ruta + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)
    os.replace(temporal, ruta)


class Almacen:
    def __init__(self, carpeta=None):
        self.carpeta = carpeta or config.CARPETA_DATOS
        os.makedirs(self.carpeta, exist_ok=True)
        self._ruta_productos = os.path.join(self.carpeta, "productos.json")
        self._ruta_ventas = os.path.join(self.carpeta, "ventas.json")
        self._lock = threading.RLock()

        self.productos = {}          # id -> dict
        self.siguiente_id = 1
        self.ventas = []             # lista de dicts
        self.contador_ventas = 0
        self.cajas = {}              # nombre -> estadísticas de latidos UDP
        self.eventos = deque(maxlen=40)
        self._cargar()

    # ---------- persistencia ----------
    def _cargar(self):
        if os.path.exists(self._ruta_productos):
            with open(self._ruta_productos, encoding="utf-8") as f:
                datos = json.load(f)
            lista = datos["productos"]
            self.siguiente_id = datos["siguiente_id"]
        else:
            lista = PRODUCTOS_INICIALES
            self.siguiente_id = len(lista) + 1
        self.productos = {p["id"]: dict(p) for p in lista}

        if os.path.exists(self._ruta_ventas):
            with open(self._ruta_ventas, encoding="utf-8") as f:
                datos = json.load(f)
            self.ventas = datos["ventas"]
            self.contador_ventas = datos["contador"]

    def _guardar(self):
        _guardar_json(self._ruta_productos, {
            "siguiente_id": self.siguiente_id,
            "productos": self.listar_productos(),
        })
        _guardar_json(self._ruta_ventas, {
            "contador": self.contador_ventas,
            "ventas": self.ventas,
        })

    # ---------- eventos (se ven en el panel y en el log) ----------
    def registrar_evento(self, origen, texto):
        hora = datetime.now().strftime("%H:%M:%S")
        with self._lock:
            self.eventos.appendleft({"hora": hora, "origen": origen, "texto": texto})
        log.info("[%s] %s", origen, texto)

    # ---------- inventario ----------
    def listar_productos(self):
        with self._lock:
            return [dict(self.productos[i]) for i in sorted(self.productos)]

    def agregar_producto(self, nombre, precio, stock):
        if not isinstance(nombre, str) or not nombre.strip() or len(nombre.strip()) > 40:
            raise DatoInvalido("El nombre debe tener entre 1 y 40 caracteres")
        if not _es_numero(precio) or precio <= 0:
            raise DatoInvalido("El precio debe ser un número mayor que 0")
        if not _es_entero(stock) or stock < 0:
            raise DatoInvalido("El stock debe ser un entero mayor o igual a 0")
        with self._lock:
            producto = {"id": self.siguiente_id, "nombre": nombre.strip(),
                        "precio": round(float(precio), 2), "stock": stock}
            self.productos[producto["id"]] = producto
            self.siguiente_id += 1
            self._guardar()
        self.registrar_evento("INVENTARIO", "Producto nuevo: %s (id %d)" % (producto["nombre"], producto["id"]))
        return dict(producto)

    def reabastecer(self, id_producto, cantidad):
        if not _es_entero(id_producto):
            raise DatoInvalido("El id del producto debe ser un entero")
        if not _es_entero(cantidad) or cantidad <= 0:
            raise DatoInvalido("La cantidad debe ser un entero mayor que 0")
        with self._lock:
            producto = self.productos.get(id_producto)
            if producto is None:
                raise ProductoNoEncontrado("No existe el producto con id %d" % id_producto)
            producto["stock"] += cantidad
            self._guardar()
            resultado = dict(producto)
        self.registrar_evento("INVENTARIO", "Reabasto de %s: +%d" % (resultado["nombre"], cantidad))
        return resultado

    def stock_bajo(self, umbral=None):
        if umbral is None:
            umbral = config.STOCK_MINIMO
        if not _es_entero(umbral) or umbral < 0:
            raise DatoInvalido("El umbral debe ser un entero mayor o igual a 0")
        with self._lock:
            return [dict(p) for p in self.listar_productos() if p["stock"] < umbral]

    # ---------- ventas ----------
    def registrar_venta(self, caja, items):
        if not isinstance(caja, str) or not caja.strip() or len(caja) > 20:
            raise DatoInvalido("El nombre de la caja es obligatorio (máximo 20 caracteres)")
        if not isinstance(items, list) or not items:
            raise DatoInvalido("La venta debe tener al menos un producto")

        # Se juntan los renglones repetidos del mismo producto
        pedido = {}
        for item in items:
            if not isinstance(item, dict):
                raise DatoInvalido("Cada renglón debe tener id y cantidad")
            id_producto, cantidad = item.get("id"), item.get("cantidad")
            if not _es_entero(id_producto) or not _es_entero(cantidad) or cantidad <= 0:
                raise DatoInvalido("Cada renglón necesita un id y una cantidad enteros (cantidad > 0)")
            pedido[id_producto] = pedido.get(id_producto, 0) + cantidad

        with self._lock:
            # Primero se valida todo y después se descuenta, así una venta
            # nunca queda aplicada a medias.
            for id_producto, cantidad in pedido.items():
                producto = self.productos.get(id_producto)
                if producto is None:
                    raise ProductoNoEncontrado("No existe el producto con id %d" % id_producto)
                if producto["stock"] < cantidad:
                    raise StockInsuficiente("Stock insuficiente de %s: hay %d y se pidieron %d"
                                            % (producto["nombre"], producto["stock"], cantidad))

            detalles = []
            total = 0.0
            for id_producto, cantidad in pedido.items():
                producto = self.productos[id_producto]
                producto["stock"] -= cantidad
                subtotal = round(producto["precio"] * cantidad, 2)
                total += subtotal
                detalles.append({"id": id_producto, "nombre": producto["nombre"],
                                 "precio": producto["precio"], "cantidad": cantidad,
                                 "subtotal": subtotal})
            self.contador_ventas += 1
            venta = {"num": self.contador_ventas, "caja": caja.strip(),
                     "fecha": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                     "detalles": detalles, "total": round(total, 2)}
            self.ventas.append(venta)
            self._guardar()

        self.registrar_evento("VENTA", "Venta #%d en %s por $%.2f" % (venta["num"], venta["caja"], venta["total"]))
        return venta

    def historial(self, limite=10):
        if not _es_entero(limite) or limite <= 0:
            raise DatoInvalido("El límite debe ser un entero mayor que 0")
        with self._lock:
            return list(self.ventas[-limite:])

    def resumen(self):
        with self._lock:
            return {"num_ventas": len(self.ventas),
                    "total_vendido": round(sum(v["total"] for v in self.ventas), 2),
                    "num_productos": len(self.productos)}

    # ---------- latidos UDP ----------
    def registrar_latido(self, caja, sesion, seq, ventas_turno, ip):
        """Lleva la cuenta de los datagramas de cada caja.

        UDP no garantiza entrega ni orden, así que cada latido trae un número
        de secuencia. Con él se detecta:
          - pérdida: faltan números entre 1 y el mayor recibido
          - desorden: llega un número menor al mayor que ya se había visto
          - duplicado: llega un número que ya se había recibido
        """
        with self._lock:
            c = self.cajas.get(caja)
            if c is None or c["sesion"] != sesion:
                if c is None and len(self.cajas) >= 50:
                    return "ignorado"          # tope para que no se llene de cajas falsas
                c = {"sesion": sesion, "ip": ip, "vistos": set(), "max_seq": 0,
                     "fuera_de_orden": 0, "duplicados": 0, "ventas_turno": 0, "ultimo": 0}
                self.cajas[caja] = c
                nueva = True
            else:
                nueva = False

            c["ultimo"] = time.time()
            c["ip"] = ip

            if seq in c["vistos"]:
                c["duplicados"] += 1
                estado = "duplicado"
                mensaje = "%s: latido %d duplicado" % (caja, seq)
            else:
                c["vistos"].add(seq)
                if seq < c["max_seq"]:
                    c["fuera_de_orden"] += 1
                    estado = "fuera_de_orden"
                    mensaje = "%s: latido %d llegó fuera de orden" % (caja, seq)
                else:
                    faltan = seq - c["max_seq"] - 1
                    c["max_seq"] = seq
                    c["ventas_turno"] = ventas_turno
                    if faltan > 0:
                        estado = "salto"
                        mensaje = "%s: faltan %d latido(s) antes del %d" % (caja, faltan, seq)
                    else:
                        estado = "ok"
                        mensaje = None
            if nueva:
                estado = "nueva"
                mensaje = "%s se conectó desde %s" % (caja, ip)

        if mensaje:
            self.registrar_evento("UDP", mensaje)
        return estado

    def estado_cajas(self):
        ahora = time.time()
        with self._lock:
            lista = []
            for nombre in sorted(self.cajas):
                c = self.cajas[nombre]
                recibidos = len(c["vistos"])
                hace = ahora - c["ultimo"]
                lista.append({
                    "caja": nombre,
                    "ip": c["ip"],
                    "activa": hace <= config.TIEMPO_INACTIVA,
                    "hace_segundos": round(hace, 1),
                    "recibidos": recibidos,
                    "perdidos": c["max_seq"] - recibidos,
                    "fuera_de_orden": c["fuera_de_orden"],
                    "duplicados": c["duplicados"],
                    "ventas_turno": c["ventas_turno"],
                })
            return lista

    def estado_general(self):
        with self._lock:
            return {
                "hora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "resumen": self.resumen(),
                "cajas": self.estado_cajas(),
                "productos": self.listar_productos(),
                "stock_bajo": self.stock_bajo(),
                "ultimas_ventas": list(reversed(self.ventas[-5:])),
                "eventos": list(self.eventos),
            }
