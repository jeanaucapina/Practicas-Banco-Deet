#!/usr/bin/env python3
"""Ejecuta prácticas automáticas con panel/credencial efímeros, sin usar la clave real.

Necesita Docker y la pasarela en marcha. Prepara/programa el banco de pruebas.
Uso: python prueba_autocorrector_aislado.py [L0 L1 L2 L3 L6 L7]
"""
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path


def main():
    raiz = Path(__file__).resolve().parents[2]
    identificador = uuid.uuid4().hex[:12]
    salida = raiz / "godot/.godot/fase2_integracion"
    prueba = salida / ("credenciales_prueba_" + identificador)
    prueba.mkdir(parents=True)
    clave = secrets.token_urlsafe(32)
    fichero = prueba / "clave_prueba.sha256"
    fichero.write_text(hashlib.sha256(clave.encode()).hexdigest(), encoding="utf-8")
    nombre = "tab-panel-prueba-aula-" + identificador
    creado = False
    ids = [p.upper() for p in sys.argv[1:]] or ["L0", "L1", "L2", "L3", "L6", "L7"]
    plc_hmi_prueba = False
    visor = None
    registro_visor = None
    compose = ["docker", "compose", "-f", str(raiz / "tablero/docker-compose.yml"), "--profile", "pasarela"]
    try:
        subprocess.run(["docker", "run", "--rm", "-d", "--name", nombre,
            "--label", "codex.prueba=aula", "--network", "tab_gestion", "--ip", "172.30.99.8",
            "-p", "127.0.0.1:8097:8090", "-v", str(raiz / "tablero") + ":/tablero",
            "-v", str(prueba) + ":/prueba", "-v", "/var/run/docker.sock:/var/run/docker.sock",
            "-e", "PANEL_PASARELA=172.30.99.1:7170", "-e", "PANEL_BROKER=172.30.99.50",
            "-e", "PANEL_CLAVE_ARCHIVO=/prueba/clave_prueba.sha256",
            "-e", "PANEL_SESIONES_ARCHIVO=/prueba/sesiones_prueba.json", "tablero-panel"],
            check=True, stdout=subprocess.DEVNULL)
        creado = True
        if "L2" in ids:
            # Serial2 responde a la IP fija del panel; dirigir SOLO el PLC de
            # prueba a .8, sin cambiar la autenticación ni archivos del panel real.
            override = prueba / "hmi_prueba.yml"
            override.write_text('services:\n  t1-controllino:\n    environment:\n      TAB_HMI_IP: "172.30.99.8"\n', encoding="utf-8")
            subprocess.run([*compose, "-f", str(override), "up", "-d", "--no-build", "--no-deps", "t1-controllino"], check=True)
            plc_hmi_prueba = True
            godot = os.environ.get("GODOT_EXE") or str(Path(os.environ["LOCALAPPDATA"]) / "Godot463/Godot_v4.6.3-stable_win64_console.exe")
            entorno_visor = os.environ.copy()
            entorno_visor["APPDATA"] = str(salida / "datos_3d")
            Path(entorno_visor["APPDATA"]).mkdir(exist_ok=True)
            registro_visor = (salida / "autocorrector_3d.txt").open("w", encoding="utf-8")
            visor = subprocess.Popen([godot, "--headless", "--xr-mode", "off", "--path", str(raiz / "godot"),
                "--log-file", str(salida / "autocorrector_3d.log"), "--max-fps", "72",
                "res://scenes/TableroLab.tscn", "--", "--pasarela=127.0.0.1"], env=entorno_visor,
                stdout=registro_visor, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        # Un puerto TCP abierto no basta; comprobar HTTP sin el proxy del PC.
        cliente = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for intento in range(30):
            try:
                with cliente.open("http://127.0.0.1:8097/", timeout=2) as respuesta:
                    if respuesta.status == 200:
                        break
            except OSError:
                if intento == 29:
                    raise RuntimeError("El panel de prueba no responde por HTTP")
                time.sleep(0.5)
        entorno = os.environ.copy()
        entorno.update(TAB_CLAVE_DOCENTE=clave, NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost",
                       PYTHONIOENCODING="utf-8")
        print("Autocorrector aislado: " + ", ".join(ids), flush=True)
        resultado = subprocess.run([sys.executable, "-u", str(Path(__file__).with_name("prueba_autocorrector.py")),
            "http://127.0.0.1:8097", *ids], env=entorno, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=1500)
        texto = (resultado.stdout + resultado.stderr).replace(clave, "[credencial efímera]")
        (salida / "autocorrector.txt").write_text(texto, encoding="utf-8")
        with cliente.open("http://127.0.0.1:8097/api/verificar_estado", timeout=5) as respuesta:
            informe = json.load(respuesta)
        (salida / ("autocorrector_" + ids[-1] + ".json")).write_text(json.dumps(informe, indent=2, ensure_ascii=False), encoding="utf-8")
        print(texto, flush=True)
        return resultado.returncode
    finally:
        if visor is not None:
            visor.terminate()
            try:
                visor.wait(timeout=5)
            except subprocess.TimeoutExpired:
                visor.kill()
        if registro_visor is not None:
            registro_visor.close()
        if plc_hmi_prueba:
            subprocess.run([*compose, "up", "-d", "--no-build", "--no-deps", "t1-controllino"], check=True)
        if creado:
            subprocess.run(["docker", "rm", "-f", nombre], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        fichero.unlink(missing_ok=True)
        (prueba / "sesiones_prueba.json").unlink(missing_ok=True)
        (prueba / "hmi_prueba.yml").unlink(missing_ok=True)
        if not any(prueba.iterdir()):
            prueba.rmdir()


if __name__ == "__main__":
    raise SystemExit(main())
