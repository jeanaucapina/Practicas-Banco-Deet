#!/usr/bin/env python3
"""Pruebas de concesión/suspensión. --real valida Docker por TCP 7070.

La prueba real conserva cables/energía y devuelve el banco a su estado inicial.
"""
import argparse
import asyncio
import json
import socket
import subprocess
import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pasarela"))
from sesion_aula import SesionAula


class DockerFalso:
    def __init__(self):
        self.estados = {n: False for n in SesionAula.LOGICA}
        self.estados["chirpstack-chirpstack-1"] = False
        self.llamadas = []
        self.falla = ""

    def __call__(self, *args):
        self.llamadas.append(args)
        accion = args[0]
        if accion == "ps":
            return 0, "\n".join(json.dumps({"Names": n, "State": "paused" if v else "running",
                "Labels": "com.docker.compose.project=" + ("chirpstack" if n.startswith("chirpstack") else "tablero")})
                for n, v in self.estados.items())
        n = args[-1]
        if n == self.falla and accion == "pause":
            return 1, "fallo inyectado"
        if accion in ("pause", "unpause"):
            self.estados[n] = accion == "pause"
        return 0, "true|" + str(self.estados[n]).lower()


class Pruebas(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.docker = DockerFalso()
        self.reloj = [0.0]
        self.aula = SesionAula(self.docker, reloj=lambda: self.reloj[0])
        self.dueno = object()
        self.base = {"sesion": "prueba-sesion-001", "id": 1}
        await self.pedir("adquirir")

    async def pedir(self, accion, dueno=None):
        return await self.aula.solicitar({**self.base, "accion": accion}, dueno or self.dueno)

    async def test_exclusion_y_ordenes_ajenas(self):
        self.assertFalse((await self.pedir("adquirir", object()))["ok"])
        self.assertFalse((await self.pedir("pausar", object()))["ok"])

    async def test_pausa_confirmada_e_idempotente(self):
        self.assertTrue((await self.pedir("pausar"))["ok"])
        self.assertTrue((await self.pedir("pausar"))["ok"])
        self.assertTrue(all(self.docker.estados[n] for n in SesionAula.LOGICA))
        self.assertFalse(self.docker.estados["chirpstack-chirpstack-1"])
        self.assertEqual(self.aula.estado, "parada")

    async def test_reanudar_no_enciende_apagados_por_otro(self):
        self.docker.estados["tab1-controllino"] = True
        await self.pedir("pausar")
        self.assertTrue((await self.pedir("reanudar"))["ok"])
        self.assertTrue(self.docker.estados["tab1-controllino"])
        self.assertFalse(self.docker.estados["tab2-controllino"])

    async def test_energia_manda_al_reanudar(self):
        await self.pedir("pausar")
        self.aula.puede_reanudar = lambda n: n != "tab2-controllino"
        await self.pedir("reanudar")
        self.assertTrue(self.docker.estados["tab2-controllino"])

    async def test_fallo_parcial_no_finge_exito(self):
        self.docker.falla = "tab2-controllino"
        self.assertFalse((await self.pedir("pausar"))["ok"])
        self.assertTrue(self.aula.suspendido)
        self.assertEqual(self.aula.estado, "error")
        self.docker.falla = ""
        self.assertTrue((await self.pedir("pausar"))["ok"])

    async def test_ausencia_de_equipos(self):
        self.docker.estados.pop("tab1-controllino")
        self.assertFalse((await self.pedir("reanudar"))["ok"])

    async def test_caducidad_suspende_y_libera(self):
        self.reloj[0] = 21
        await self.aula.caducar()
        self.assertIsNone(self.aula.propietario)
        self.assertTrue(self.aula.suspendido)

    async def test_desconexion_suspende(self):
        await self.aula.desconectar(self.dueno)
        self.assertIsNone(self.aula.propietario)
        self.assertEqual(self.aula.estado, "parada")


def real():
    sesion = "prueba-" + uuid.uuid4().hex
    with socket.create_connection(("127.0.0.1", 7070), timeout=30) as conexion:
        lector = conexion.makefile("rb")

        def recibir(tipo):
            while True:
                linea = lector.readline()
                if not linea:
                    raise RuntimeError("Pasarela desconectada")
                datos = json.loads(linea)
                if datos.get("t") == tipo:
                    return datos

        def pedir(accion):
            conexion.sendall((json.dumps({"t": "aula", "accion": accion,
                "sesion": sesion, "id": accion}) + "\n").encode())
            resultado = recibir("aula_resultado")
            assert resultado["ok"], resultado
            return resultado

        inicial = recibir("estado")
        assert inicial.get("aula", {}).get("version") == 1, "Falta contrato del aula"
        pedir("adquirir")
        try:
            pedir("pausar")
            for nombre in sorted(SesionAula.OBLIGATORIOS):
                salida = subprocess.check_output(["docker", "inspect", "-f", "{{.State.Paused}}", nombre], text=True)
                assert salida.strip() == "true", nombre
            pedir("reanudar")
            estado = recibir("estado")
            # Vaciar estados anteriores que se difundieron mientras Docker operaba.
            while estado["aula"]["estado"] != "activa":
                estado = recibir("estado")
            assert inicial["cables"] == estado["cables"], "Cambió el cableado"
            assert inicial["energia"] == estado["energia"], "Cambió la energía"
            print("REAL: pausa Docker confirmada, reanudación, cables y energía conservados")
        finally:
            pedir("devolver")


if __name__ == "__main__":
    if "--real" in sys.argv:
        real()
    else:
        unittest.main()
