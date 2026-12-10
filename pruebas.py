"""Pruebas automáticas del proyecto (levantan los servidores en puertos libres).

Ejecutar:
    python pruebas.py
"""
import http.client
import json
import shutil
import socket
import tempfile
import threading
import time
import unittest

from almacen import Almacen
from cliente_tcp import ClienteTCP, ErrorConexion
from cliente_udp import LatidoUDP
from servidor_http import ServidorHTTP
from servidor_tcp import ServidorTCP
from servidor_udp import ServidorUDP

LOCAL = "127.0.0.1"


def esperar(condicion, segundos=3):
    """Espera a que se cumpla una condición (los datagramas UDP llegan de forma asíncrona)."""
    limite = time.time() + segundos
    while time.time() < limite:
        if condicion():
            return True
        time.sleep(0.05)
    return condicion()


class PruebasPDV(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.carpeta = tempfile.mkdtemp()
        cls.almacen = Almacen(cls.carpeta)
        cls.tcp = ServidorTCP(cls.almacen, LOCAL, 0)
        cls.udp = ServidorUDP(cls.almacen, LOCAL, 0)
        cls.http = ServidorHTTP(cls.almacen, LOCAL, 0)
        for s in (cls.tcp, cls.udp, cls.http):
            s.iniciar()

    @classmethod
    def tearDownClass(cls):
        cls.tcp.detener()
        cls.udp.detener()
        cls.http.detener()
        shutil.rmtree(cls.carpeta, ignore_errors=True)

    def setUp(self):
        self.cliente = ClienteTCP(LOCAL, self.tcp.puerto)
        self.cliente.conectar()

    def tearDown(self):
        self.cliente.cerrar()

    def nuevo_producto(self, nombre, precio=10.0, stock=10):
        r = self.cliente.enviar("agregar_producto", nombre=nombre, precio=precio, stock=stock)
        self.assertTrue(r["ok"], r)
        return r["datos"]

    def stock_de(self, id_producto):
        productos = self.cliente.enviar("listar_productos")["datos"]
        return next(p["stock"] for p in productos if p["id"] == id_producto)

    # ---------------- TCP ----------------
    def test_tcp_ping(self):
        self.assertTrue(self.cliente.enviar("ping")["ok"])

    def test_tcp_listar_productos_iniciales(self):
        productos = self.cliente.enviar("listar_productos")["datos"]
        nombres = [p["nombre"] for p in productos]
        self.assertIn("Coca Cola", nombres)

    def test_tcp_venta_descuenta_stock_y_calcula_total(self):
        p = self.nuevo_producto("Galletas", 12.5, 10)
        r = self.cliente.enviar("registrar_venta", caja="CAJA-T", items=[{"id": p["id"], "cantidad": 4}])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["datos"]["total"], 50.0)
        self.assertEqual(self.stock_de(p["id"]), 6)

    def test_tcp_stock_insuficiente_no_cambia_inventario(self):
        p = self.nuevo_producto("Jugo", 15.0, 3)
        r = self.cliente.enviar("registrar_venta", caja="CAJA-T", items=[{"id": p["id"], "cantidad": 5}])
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "stock_insuficiente")
        self.assertEqual(self.stock_de(p["id"]), 3)

    def test_tcp_venta_con_un_renglon_malo_no_aplica_ninguno(self):
        p = self.nuevo_producto("Cafe", 30.0, 10)
        items = [{"id": p["id"], "cantidad": 2}, {"id": 9999, "cantidad": 1}]
        r = self.cliente.enviar("registrar_venta", caja="CAJA-T", items=items)
        self.assertEqual(r["error"], "producto_no_encontrado")
        self.assertEqual(self.stock_de(p["id"]), 10)

    def test_tcp_datos_invalidos(self):
        r = self.cliente.enviar("agregar_producto", nombre="Mal", precio=-5, stock=1)
        self.assertEqual(r["error"], "dato_invalido")
        r = self.cliente.enviar("registrar_venta", caja="CAJA-T", items=[{"id": 1, "cantidad": 0}])
        self.assertEqual(r["error"], "dato_invalido")

    def test_tcp_accion_desconocida(self):
        self.assertEqual(self.cliente.enviar("volar")["error"], "accion_desconocida")

    def test_tcp_json_invalido_no_tumba_la_conexion(self):
        s = socket.create_connection((LOCAL, self.tcp.puerto), timeout=3)
        f = s.makefile("rwb")
        f.write(b"esto no es json\n")
        f.flush()
        self.assertEqual(json.loads(f.readline())["error"], "json_invalido")
        f.write(b'{"accion": "ping"}\n')      # la misma conexión sigue funcionando
        f.flush()
        self.assertTrue(json.loads(f.readline())["ok"])
        f.close()
        s.close()

    def test_tcp_ventas_simultaneas_no_venden_de_mas(self):
        p = self.nuevo_producto("Chicles", 2.0, 5)
        resultados = []

        def comprar():
            c = ClienteTCP(LOCAL, self.tcp.puerto)
            c.conectar()
            resultados.append(c.enviar("registrar_venta", caja="CAJA-H",
                                       items=[{"id": p["id"], "cantidad": 1}])["ok"])
            c.cerrar()

        hilos = [threading.Thread(target=comprar) for _ in range(12)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        self.assertEqual(resultados.count(True), 5)
        self.assertEqual(self.stock_de(p["id"]), 0)

    def test_tcp_servidor_apagado(self):
        c = ClienteTCP(LOCAL, 1, tiempo_espera=1)     # puerto donde no hay nadie
        with self.assertRaises(ErrorConexion):
            c.conectar()

    # ---------------- UDP ----------------
    def mandar_latido(self, caja, sesion, seq):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        datos = json.dumps({"caja": caja, "sesion": sesion, "seq": seq, "ventas_turno": seq}).encode()
        s.sendto(datos, (LOCAL, self.udp.puerto))
        s.close()

    def estado_caja(self, caja):
        return next((c for c in self.almacen.estado_cajas() if c["caja"] == caja), None)

    def test_udp_perdida_desorden_y_duplicados(self):
        # Llegan 1, 2, 5, 4, 4 (el 3 todavía no llega)
        for seq in (1, 2, 5, 4, 4):
            self.mandar_latido("CAJA-U1", "s1", seq)
            time.sleep(0.02)
        self.assertTrue(esperar(lambda: (self.estado_caja("CAJA-U1") or {}).get("duplicados") == 1))
        c = self.estado_caja("CAJA-U1")
        self.assertEqual(c["recibidos"], 4)
        self.assertEqual(c["perdidos"], 1)          # falta el 3
        self.assertEqual(c["fuera_de_orden"], 1)    # el 4 llegó después del 5
        self.assertTrue(c["activa"])
        # El 3 llega tarde: ya no se cuenta como perdido
        self.mandar_latido("CAJA-U1", "s1", 3)
        self.assertTrue(esperar(lambda: self.estado_caja("CAJA-U1")["perdidos"] == 0))

    def test_udp_reinicio_de_caja_empieza_estadisticas_nuevas(self):
        for seq in (1, 2, 3):
            self.mandar_latido("CAJA-U2", "vieja", seq)
        self.assertTrue(esperar(lambda: (self.estado_caja("CAJA-U2") or {}).get("recibidos") == 3))
        self.mandar_latido("CAJA-U2", "nueva", 1)
        self.assertTrue(esperar(lambda: self.estado_caja("CAJA-U2")["recibidos"] == 1))

    def test_udp_datagrama_basura_no_tumba_el_servidor(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.sendto(b"\xff\xfe basura", (LOCAL, self.udp.puerto))
        s.sendto(b'{"caja": 5}', (LOCAL, self.udp.puerto))
        s.close()
        self.mandar_latido("CAJA-U3", "s1", 1)
        self.assertTrue(esperar(lambda: self.estado_caja("CAJA-U3") is not None))

    def test_udp_cliente_con_simulacion_de_perdida(self):
        latido = LatidoUDP("CAJA-U4", LOCAL, self.udp.puerto, intervalo=0.01, perdida=0.5, desorden=True)
        for _ in range(40):
            latido.enviar_uno()
        if latido.retenido is not None:
            latido._mandar(latido.retenido)
        latido.sock.close()
        esperar(lambda: (self.estado_caja("CAJA-U4") or {}).get("recibidos") == latido.enviados)
        c = self.estado_caja("CAJA-U4")
        self.assertIsNotNone(c)
        self.assertEqual(c["recibidos"], latido.enviados)
        self.assertLess(c["recibidos"], 40)          # se perdieron algunos

    # ---------------- HTTP ----------------
    def get(self, ruta, metodo="GET"):
        c = http.client.HTTPConnection(LOCAL, self.http.puerto, timeout=3)
        c.request(metodo, ruta)
        r = c.getresponse()
        cuerpo = r.read()
        c.close()
        return r, cuerpo

    def test_http_panel(self):
        r, cuerpo = self.get("/")
        self.assertEqual(r.status, 200)
        self.assertIn("text/html", r.getheader("Content-Type"))
        self.assertIn(b"Panel del punto de venta", cuerpo)

    def test_http_estado_inventario_y_ventas(self):
        r, cuerpo = self.get("/api/estado")
        self.assertEqual(r.status, 200)
        estado = json.loads(cuerpo)
        for clave in ("hora", "resumen", "cajas", "productos", "stock_bajo", "ultimas_ventas", "eventos"):
            self.assertIn(clave, estado)
        self.assertEqual(self.get("/api/inventario")[0].status, 200)
        self.assertEqual(self.get("/api/ventas?limite=5")[0].status, 200)

    def test_http_reporte_csv(self):
        p = self.nuevo_producto("Sopa", 18.0, 5)
        self.cliente.enviar("registrar_venta", caja="CAJA-C", items=[{"id": p["id"], "cantidad": 2}])
        r, cuerpo = self.get("/reporte.csv")
        self.assertEqual(r.status, 200)
        self.assertIn("attachment", r.getheader("Content-Disposition"))
        texto = cuerpo.decode("utf-8-sig")
        self.assertTrue(texto.startswith("venta,fecha,caja,producto"))
        self.assertIn("Sopa", texto)

    def test_http_ruta_inexistente_y_metodo_no_permitido(self):
        self.assertEqual(self.get("/nada")[0].status, 404)
        r, _ = self.get("/api/estado", "POST")
        self.assertEqual(r.status, 405)
        self.assertEqual(r.getheader("Allow"), "GET")


if __name__ == "__main__":
    unittest.main(verbosity=2)
