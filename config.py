"""Configuración compartida por los servidores y los clientes."""
import os

# Carpeta donde se guardan productos, ventas y el registro de conexiones
CARPETA_DATOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "datos")

# Servidor: 0.0.0.0 significa "escuchar en todas las interfaces de red"
HOST_ESCUCHA = "0.0.0.0"

# Clientes: IP del servidor (cambiarla por la IP real cuando se use en red)
HOST_SERVIDOR = "127.0.0.1"

PUERTO_TCP = 5000    # operaciones de inventario y ventas
PUERTO_UDP = 5001    # latidos de las cajas
PUERTO_HTTP = 8080   # panel y reportes

INTERVALO_LATIDO = 2.0   # segundos entre latidos UDP
TIEMPO_INACTIVA = 7.0    # una caja se marca inactiva si no manda nada en este tiempo
STOCK_MINIMO = 5         # por debajo de este número se considera stock bajo
