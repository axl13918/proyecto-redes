"""Arranca el servidor completo: TCP + UDP + HTTP.

Uso:
    python servidor.py
    python servidor.py --tcp 6000 --udp 6001 --http 9090
"""
import argparse
import logging
import os
import socket
import time

import config
from almacen import Almacen
from servidor_http import ServidorHTTP
from servidor_tcp import ServidorTCP
from servidor_udp import ServidorUDP


def ip_local():
    """IP que usa este equipo en la red (no envía ningún paquete)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def configurar_log(carpeta):
    os.makedirs(carpeta, exist_ok=True)
    formato = logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S")
    archivo = logging.FileHandler(os.path.join(carpeta, "conexiones.log"), encoding="utf-8")
    consola = logging.StreamHandler()
    for manejador in (archivo, consola):
        manejador.setFormatter(formato)
    log = logging.getLogger("pdv")
    log.setLevel(logging.INFO)
    log.addHandler(archivo)
    log.addHandler(consola)


def main():
    parser = argparse.ArgumentParser(description="Servidor del punto de venta en red")
    parser.add_argument("--host", default=config.HOST_ESCUCHA, help="interfaz donde escuchar (por defecto todas)")
    parser.add_argument("--tcp", type=int, default=config.PUERTO_TCP)
    parser.add_argument("--udp", type=int, default=config.PUERTO_UDP)
    parser.add_argument("--http", type=int, default=config.PUERTO_HTTP)
    parser.add_argument("--datos", default=config.CARPETA_DATOS, help="carpeta de datos")
    args = parser.parse_args()

    configurar_log(args.datos)
    almacen = Almacen(args.datos)

    try:
        tcp = ServidorTCP(almacen, args.host, args.tcp)
        udp = ServidorUDP(almacen, args.host, args.udp)
        http = ServidorHTTP(almacen, args.host, args.http)
    except OSError as e:
        print("No se pudo abrir un puerto (¿ya hay otro servidor corriendo?): %s" % e)
        return

    tcp.iniciar()
    udp.iniciar()
    http.iniciar()

    ip = ip_local()
    print("=" * 52)
    print(" Servidor PDV en red")
    print(" IP de este equipo : %s" % ip)
    print(" TCP  (ventas)     : %d" % tcp.puerto)
    print(" UDP  (latidos)    : %d" % udp.puerto)
    print(" HTTP (panel)      : http://%s:%d/" % (ip, http.puerto))
    print(" Ctrl+C para detener")
    print("=" * 52)

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nDeteniendo servidor...")
    finally:
        tcp.detener()
        udp.detener()
        http.detener()


if __name__ == "__main__":
    main()
