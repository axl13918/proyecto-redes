"""Servidor UDP: recibe los "latidos" que mandan las cajas.

Un latido es un datagrama JSON pequeño con el estado de la caja:
  {"caja": "CAJA-1", "sesion": "a1b2c3", "seq": 12, "ventas_turno": 4}

Se usa UDP porque se mandan muy seguido y perder uno no importa: el siguiente
trae la información actualizada. Retransmitir un latido viejo no serviría de
nada, así que aquí la rapidez pesa más que la fiabilidad.
"""
import json
import socket
import threading

import config


class ServidorUDP:
    def __init__(self, almacen, host=config.HOST_ESCUCHA, puerto=config.PUERTO_UDP):
        self.almacen = almacen
        self.activo = False
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, puerto))
        self.sock.settimeout(1.0)       # para poder revisar si ya hay que detenerse
        self.puerto = self.sock.getsockname()[1]

    def iniciar(self):
        self.activo = True
        threading.Thread(target=self._recibir, daemon=True).start()

    def detener(self):
        self.activo = False
        self.sock.close()

    def _recibir(self):
        while self.activo:
            try:
                datos, direccion = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                # En Windows un ICMP "puerto inalcanzable" puede levantar un error
                # aquí aunque el socket siga bien, por eso solo se sale al detener.
                if not self.activo:
                    break
                continue
            self._procesar(datos, direccion)

    def _procesar(self, datos, direccion):
        ip = direccion[0]
        try:
            mensaje = json.loads(datos.decode("utf-8"))
            caja = mensaje["caja"]
            sesion = mensaje["sesion"]
            seq = mensaje["seq"]
            ventas = mensaje.get("ventas_turno", 0)
        except (UnicodeDecodeError, ValueError, KeyError, TypeError):
            self.almacen.registrar_evento("UDP", "Datagrama inválido de " + ip)
            return

        valido = (isinstance(caja, str) and 0 < len(caja) <= 20
                  and isinstance(sesion, str) and 0 < len(sesion) <= 20
                  and isinstance(seq, int) and not isinstance(seq, bool) and seq >= 1
                  and isinstance(ventas, int) and not isinstance(ventas, bool))
        if not valido:
            self.almacen.registrar_evento("UDP", "Datagrama con campos inválidos de " + ip)
            return
        self.almacen.registrar_latido(caja, sesion, seq, ventas, ip)
