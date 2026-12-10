"""Servidor HTTP del punto de venta (protocolo de la capa de aplicación).

Sirve un panel web y los reportes para que el gerente los consulte desde
otro equipo de la red. Solo responde peticiones GET.

  GET /                 panel de monitoreo (HTML)
  GET /api/estado       estado general en JSON
  GET /api/inventario   productos en JSON
  GET /api/ventas       ventas en JSON (?limite=N)
  GET /reporte.csv      ventas en CSV para descargar
"""
import csv
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import config

PAGINA = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Panel PDV en red</title>
<style>
  body { font-family: Arial, sans-serif; margin: 20px; color: #222; background: #f5f5f5; }
  h1 { font-size: 22px; margin-bottom: 4px; }
  h2 { font-size: 16px; margin: 20px 0 6px; }
  table { border-collapse: collapse; width: 100%; background: #fff; }
  th, td { border: 1px solid #ccc; padding: 5px 8px; font-size: 14px; text-align: left; }
  th { background: #e8e8e8; }
  .activa { color: #176f2c; font-weight: bold; }
  .inactiva { color: #a11; font-weight: bold; }
  .bajo { background: #fde8e8; }
  #hora { color: #666; font-size: 13px; }
  .resumen span { display: inline-block; margin-right: 24px; }
</style>
</head>
<body>
<h1>Panel del punto de venta</h1>
<div id="hora">Cargando...</div>
<p class="resumen"><span>Ventas: <b id="n_ventas">-</b></span>
<span>Total vendido: <b id="total">-</b></span>
<span>Productos: <b id="n_prod">-</b></span></p>

<h2>Cajas (latidos UDP)</h2>
<table><thead><tr><th>Caja</th><th>IP</th><th>Estado</th><th>Último latido</th><th>Recibidos</th>
<th>Perdidos</th><th>Fuera de orden</th><th>Duplicados</th><th>Ventas del turno</th></tr></thead>
<tbody id="cajas"></tbody></table>

<h2>Inventario</h2>
<table><thead><tr><th>ID</th><th>Producto</th><th>Precio</th><th>Stock</th></tr></thead>
<tbody id="productos"></tbody></table>

<h2>Últimas ventas</h2>
<table><thead><tr><th>#</th><th>Fecha</th><th>Caja</th><th>Total</th></tr></thead>
<tbody id="ventas"></tbody></table>

<h2>Registro de conexiones y eventos</h2>
<table><thead><tr><th>Hora</th><th>Origen</th><th>Evento</th></tr></thead>
<tbody id="eventos"></tbody></table>

<script>
// Todo el texto se inserta con textContent para que nada recibido por la red
// se interprete como HTML.
function llenar(id, filas) {
  const cuerpo = document.getElementById(id);
  cuerpo.replaceChildren();
  for (const fila of filas) {
    const tr = document.createElement('tr');
    if (fila.clase) tr.className = fila.clase;
    fila.celdas.forEach((texto, i) => {
      const td = document.createElement('td');
      td.textContent = texto;
      if (fila.estiloCelda && fila.estiloCelda[i]) td.className = fila.estiloCelda[i];
      tr.appendChild(td);
    });
    cuerpo.appendChild(tr);
  }
}
const dinero = n => '$' + Number(n).toFixed(2);

async function actualizar() {
  try {
    const r = await fetch('/api/estado');
    const e = await r.json();
    document.getElementById('hora').textContent = 'Actualizado: ' + e.hora;
    document.getElementById('n_ventas').textContent = e.resumen.num_ventas;
    document.getElementById('total').textContent = dinero(e.resumen.total_vendido);
    document.getElementById('n_prod').textContent = e.resumen.num_productos;

    llenar('cajas', e.cajas.map(c => ({
      celdas: [c.caja, c.ip, c.activa ? 'ACTIVA' : 'INACTIVA', 'hace ' + c.hace_segundos + ' s',
               c.recibidos, c.perdidos, c.fuera_de_orden, c.duplicados, c.ventas_turno],
      estiloCelda: {2: c.activa ? 'activa' : 'inactiva'}
    })));
    llenar('productos', e.productos.map(p => ({
      celdas: [p.id, p.nombre, dinero(p.precio), p.stock],
      clase: e.stock_bajo.some(b => b.id === p.id) ? 'bajo' : ''
    })));
    llenar('ventas', e.ultimas_ventas.map(v => ({ celdas: [v.num, v.fecha, v.caja, dinero(v.total)] })));
    llenar('eventos', e.eventos.map(ev => ({ celdas: [ev.hora, ev.origen, ev.texto] })));
  } catch (err) {
    document.getElementById('hora').textContent = 'Sin conexión con el servidor';
  }
}
actualizar();
setInterval(actualizar, 3000);
</script>
</body>
</html>
"""


class ServidorHTTP(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, almacen, host=config.HOST_ESCUCHA, puerto=config.PUERTO_HTTP):
        super().__init__((host, puerto), ManejadorHTTP)
        self.almacen = almacen
        self.puerto = self.server_address[1]

    def iniciar(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def detener(self):
        self.shutdown()
        self.server_close()


class ManejadorHTTP(BaseHTTPRequestHandler):
    server_version = "PDVServidor/1.0"

    def do_GET(self):
        url = urlparse(self.path)
        almacen = self.server.almacen

        if url.path == "/":
            self._enviar(200, PAGINA.encode("utf-8"), "text/html; charset=utf-8")
        elif url.path == "/api/estado":
            self._enviar_json(almacen.estado_general())
        elif url.path == "/api/inventario":
            self._enviar_json(almacen.listar_productos())
        elif url.path == "/api/ventas":
            limite = self._entero(parse_qs(url.query).get("limite", ["50"])[0], 50)
            self._enviar_json(almacen.historial(limite))
        elif url.path == "/reporte.csv":
            self._enviar_csv(almacen)
        else:
            self._enviar_json({"error": "No encontrado"}, 404)

    # Cualquier otro método se rechaza: el servidor es de solo lectura
    def _no_permitido(self):
        self._enviar_json({"error": "Método no permitido"}, 405, {"Allow": "GET"})

    do_POST = do_PUT = do_DELETE = do_PATCH = _no_permitido

    @staticmethod
    def _entero(texto, defecto):
        try:
            valor = int(texto)
        except ValueError:
            return defecto
        return valor if 0 < valor <= 1000 else defecto

    def _enviar_csv(self, almacen):
        salida = io.StringIO()
        escritor = csv.writer(salida)
        escritor.writerow(["venta", "fecha", "caja", "producto", "precio", "cantidad", "subtotal", "total_venta"])
        for venta in almacen.historial(1000000):
            for d in venta["detalles"]:
                escritor.writerow([venta["num"], venta["fecha"], venta["caja"], d["nombre"],
                                   d["precio"], d["cantidad"], d["subtotal"], venta["total"]])
        # utf-8-sig para que Excel muestre bien los acentos
        cuerpo = salida.getvalue().encode("utf-8-sig")
        self._enviar(200, cuerpo, "text/csv; charset=utf-8",
                     {"Content-Disposition": 'attachment; filename="ventas.csv"'})

    def _enviar_json(self, datos, codigo=200, extra=None):
        cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
        self._enviar(codigo, cuerpo, "application/json; charset=utf-8", extra)

    def _enviar(self, codigo, cuerpo, tipo, extra=None):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        for nombre, valor in (extra or {}).items():
            self.send_header(nombre, valor)
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, formato, *args):
        # El panel consulta /api/estado cada 3 s; no se registra para no llenar el log
        if self.path.startswith("/api/estado"):
            return
        self.server.almacen.registrar_evento(
            "HTTP", "%s %s (%s)" % (self.client_address[0], self.requestline, args[1] if len(args) > 1 else "-"))
