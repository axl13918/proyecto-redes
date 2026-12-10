# Punto de venta en red (PDV)

Proyecto Final Integrador – Redes (1145C) – Instituto Tecnológico de Sonora

**Autor:** [tu nombre]

## ¿Qué hace?

Es la versión en red de un punto de venta de abarrotes. Varias **cajas** se
conectan a un **servidor central** para consultar el inventario y registrar
ventas. El servidor también recibe el estado de cada caja y publica un panel
y reportes para el **gerente**.

```
  Caja 1 ─┐   TCP 5000  (ventas, inventario)
  Caja 2 ─┼──────────────────────────────►  ┌───────────────┐
  Caja 3 ─┘   UDP 5001  (latidos)           │   SERVIDOR    │
                                            │ TCP+UDP+HTTP  │
  Gerente ─────  HTTP 8080 (panel, CSV) ──► └───────────────┘
```

| Servicio | Protocolo | Puerto | Por qué |
|---|---|---|---|
| Ventas e inventario | TCP | 5000 | Una venta no se puede perder ni llegar desordenada |
| Latidos de las cajas | UDP | 5001 | Se mandan cada 2 s; si se pierde uno, el siguiente lo reemplaza |
| Panel y reportes | HTTP | 8080 | El gerente consulta con navegador o cliente, sin instalar nada |

## Requisitos

- Python 3.8 o más reciente
- No se instala nada extra (solo librería estándar)

## Cómo ejecutarlo

Cada comando va en una terminal distinta, dentro de la carpeta `codigo/`.

```
python servidor.py                      # servidor (TCP + UDP + HTTP)
python cliente_tcp.py --caja CAJA-1     # caja con menú (también manda latidos UDP)
python cliente_tcp.py --caja CAJA-2     # otra caja al mismo tiempo
python cliente_http.py estado           # consulta del gerente por HTTP
python cliente_http.py descargar        # guarda ventas.csv
```

El panel web se abre en `http://IP_DEL_SERVIDOR:8080/`.

**En VS Code (sin escribir comandos):** abre la carpeta `proyecto-redes` completa,
instala la extensión *Python* de Microsoft, ve a *Ejecutar y depurar* (Ctrl+Shift+D),
elige una configuración de la lista y presiona F5. Primero "1. Servidor", luego
"2. Caja 1" (cada una abre su propia terminal dentro de VS Code).

**En red real:** en los clientes se usa `--host IP_DEL_SERVIDOR`, por ejemplo
`python cliente_tcp.py --caja CAJA-1 --host 192.168.1.20`. Los puertos se pueden
cambiar con `--tcp`, `--udp` y `--http` en el servidor (y `--tcp`/`--udp` o
`--puerto` en los clientes).

**Probar UDP con pérdida y desorden de paquetes:**

```
python cliente_udp.py --caja CAJA-9 --cantidad 30 --intervalo 0.3 --perdida 0.3 --desorden
```

En el panel se ve cuántos latidos se perdieron, llegaron fuera de orden o duplicados.

**Pruebas automáticas:**

```
python pruebas.py
```

## Formato de los mensajes

**TCP:** un JSON por línea (termina en `\n`).

```
→ {"accion": "registrar_venta", "caja": "CAJA-1", "items": [{"id": 1, "cantidad": 3}]}
← {"ok": true, "datos": {"num": 1, "total": 75.0, "detalles": [...]}}

→ {"accion": "registrar_venta", "caja": "CAJA-1", "items": [{"id": 3, "cantidad": 500}]}
← {"ok": false, "error": "stock_insuficiente", "mensaje": "Stock insuficiente de Leche: hay 40 y se pidieron 500"}
```

Acciones: `ping`, `listar_productos`, `agregar_producto`, `reabastecer`,
`registrar_venta`, `historial`, `stock_bajo`, `salir`.

**UDP:** un datagrama JSON con número de secuencia.

```
{"caja": "CAJA-1", "sesion": "a1b2c3", "seq": 12, "ventas_turno": 4}
```

Con `seq` el servidor detecta pérdidas (faltan números), desorden (llega uno
menor al más alto visto) y duplicados (llega uno ya recibido). `sesion` cambia
cada vez que se reinicia la caja para empezar la cuenta de nuevo.

**HTTP:** solo GET.

| Ruta | Respuesta |
|---|---|
| `/` | Panel de monitoreo |
| `/api/estado` | Estado general (JSON) |
| `/api/inventario` | Productos (JSON) |
| `/api/ventas?limite=N` | Últimas N ventas (JSON) |
| `/reporte.csv` | Ventas en CSV (descarga) |

## Estructura

```
proyecto-redes/
  README.md
  codigo/
    config.py          puertos e IP por defecto
    almacen.py         inventario, ventas y estadísticas (con candado para los hilos)
    servidor.py        arranca los tres servidores
    servidor_tcp.py    servidor TCP
    servidor_udp.py    servidor UDP
    servidor_http.py   servidor HTTP y panel
    cliente_tcp.py     caja (menú en consola)
    cliente_udp.py     latidos UDP (con simulación de pérdida)
    cliente_http.py    consulta del gerente
    pruebas.py         pruebas automáticas
  datos/               productos.json, ventas.json y conexiones.log (se crean solos)
  docs/                reporte, diagramas y capturas
  simulacion/          archivo .pkt de Packet Tracer
```

## Uso de inteligencia artificial

Se usó Claude (Anthropic) como apoyo para [describir aquí en qué]. Todo el
código fue revisado, ejecutado y probado por el autor, quien puede
explicarlo. Ver el detalle en el reporte técnico.
