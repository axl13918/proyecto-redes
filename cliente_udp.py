"""Cliente UDP: envía latidos periódicos al servidor.

Se puede usar dentro de la caja (cliente_tcp.py lo arranca solo) o solo, para
probar el comportamiento de UDP con pérdida y desorden de paquetes:

    python cliente_udp.py --caja CAJA-2 --cantidad 30 --intervalo 0.3 --perdida 0.3 --desorden
"""
import argparse
import json
import random
import socket
import threading
import time

import config


class LatidoUDP:
    def __init__(self, caja, host=config.HOST_SERVIDOR, puerto=config.PUERTO_UDP,
                 intervalo=config.INTERVALO_LATIDO, ventas=None, perdida=0.0, desorden=False):
        self.caja = caja
        self.destino = (host, puerto)
        self.intervalo = intervalo
        self.ventas = ventas or (lambda: 0)   # función que devuelve las ventas del turno
        self.perdida = perdida                # probabilidad de "perder" un datagrama (simulación)
        self.desorden = desorden              # si es True, a veces se envían en otro orden
        self.sesion = "%06x" % random.randrange(16 ** 6)
        self.seq = 0
        self.enviados = 0
        self.retenido = None
        self._parar = threading.Event()
        self._hilo = None
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def _armar(self):
        self.seq += 1
        mensaje = {"caja": self.caja, "sesion": self.sesion, "seq": self.seq,
                   "ventas_turno": self.ventas()}
        return json.dumps(mensaje).encode("utf-8")

    def _mandar(self, datagrama):
        try:
            self.sock.sendto(datagrama, self.destino)
            self.enviados += 1
        except OSError:
            pass   # UDP no avisa si el servidor no está; el latido simplemente se pierde

    def enviar_uno(self):
        datagrama = self._armar()
        if random.random() < self.perdida:
            return                                  # simula un paquete perdido en la red
        if self.desorden and self.retenido is None and random.random() < 0.3:
            self.retenido = datagrama               # se manda después del siguiente
            return
        self._mandar(datagrama)
        if self.retenido is not None:
            self._mandar(self.retenido)
            self.retenido = None

    def iniciar(self):
        self._hilo = threading.Thread(target=self._bucle, daemon=True)
        self._hilo.start()

    def _bucle(self):
        self.enviar_uno()
        while not self._parar.wait(self.intervalo):
            self.enviar_uno()

    def detener(self):
        self._parar.set()
        if self._hilo is not None:
            self._hilo.join(timeout=2)
        self.sock.close()


def main():
    parser = argparse.ArgumentParser(description="Envía latidos UDP al servidor")
    parser.add_argument("--host", default=config.HOST_SERVIDOR)
    parser.add_argument("--puerto", type=int, default=config.PUERTO_UDP)
    parser.add_argument("--caja", default="CAJA-UDP")
    parser.add_argument("--intervalo", type=float, default=config.INTERVALO_LATIDO)
    parser.add_argument("--cantidad", type=int, default=0, help="cuántos latidos enviar (0 = hasta Ctrl+C)")
    parser.add_argument("--perdida", type=float, default=0.0, help="probabilidad de perder un paquete (0 a 1)")
    parser.add_argument("--desorden", action="store_true", help="enviar algunos paquetes en otro orden")
    args = parser.parse_args()

    latido = LatidoUDP(args.caja, args.host, args.puerto, args.intervalo,
                       perdida=args.perdida, desorden=args.desorden)
    print("Enviando latidos de %s a %s:%d (Ctrl+C para parar)" % (args.caja, args.host, args.puerto))
    try:
        enviados = 0
        while args.cantidad == 0 or enviados < args.cantidad:
            latido.enviar_uno()
            enviados += 1
            print("latido %d generado (datagramas enviados hasta ahora: %d)" % (latido.seq, latido.enviados))
            time.sleep(args.intervalo)
        # Si quedó un paquete retenido por la simulación de desorden, se manda al final
        if latido.retenido is not None:
            latido._mandar(latido.retenido)
    except KeyboardInterrupt:
        print("\nDetenido")
    finally:
        latido.sock.close()


if __name__ == "__main__":
    main()
