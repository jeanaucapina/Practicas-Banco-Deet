"""Guarda la URL de clase solo en las Quest por ADB, conservando otros ajustes."""
import argparse
import json
import re
import subprocess
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit


def actualizar(texto: str, url: str) -> str:
    lineas = texto.splitlines()
    lineas = [l for l in lineas if not (l.startswith("cat: files/pantalla_web.cfg:") and "No such file" in l)]
    inicio = next((i for i, l in enumerate(lineas) if l.strip() == "[clase]"), -1)
    if inicio < 0:
        lineas += ["", "[clase]"]
        inicio = len(lineas) - 1
    fin = next((i for i in range(inicio + 1, len(lineas)) if lineas[i].strip().startswith("[")), len(lineas))
    bloque = lineas[inicio + 1:fin]
    for clave, valor in {"url_personal": json.dumps(url), "on": "true", "version": "2"}.items():
        bloque = [l for l in bloque if not re.match(r"\s*" + clave + r"\s*=", l)]
        bloque.append(clave + "=" + valor)
    return "\n".join(lineas[:inicio + 1] + bloque + lineas[fin:]) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url-file", required=True, type=Path, help="Texto local con la URL; no se imprime")
    parser.add_argument("--paquete", default="org.ucuenca.teleoparm.win")
    args = parser.parse_args()
    url = args.url_file.read_text(encoding="utf-8-sig").strip()
    if urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
        raise SystemExit("La URL debe ser HTTPS")
    if not re.fullmatch(r"[A-Za-z0-9_.]+", args.paquete):
        raise SystemExit("Paquete no válido")
    dispositivos = subprocess.check_output(["adb", "devices"], text=True)
    ids = [l.split()[0] for l in dispositivos.splitlines()[1:] if len(l.split()) == 2 and l.split()[1] == "device"]
    if not ids:
        raise SystemExit("No hay Quest autorizadas por ADB")
    for serial in ids:
        adb = ["adb", "-s", serial]
        subprocess.run([*adb, "shell", "am", "force-stop", args.paquete], check=True)
        previo = subprocess.run([*adb, "exec-out", "run-as", args.paquete, "cat", "files/pantalla_web.cfg"], capture_output=True)
        contenido = previo.stdout.decode("utf-8")
        if previo.returncode:
            if "No such file" not in (previo.stdout + previo.stderr).decode(errors="replace"):
                raise SystemExit("No se puede leer la configuración de la app; no se sobrescribe")
            contenido = ""
        texto = actualizar(contenido, url)
        remoto = "/data/local/tmp/clase_" + uuid.uuid4().hex + ".cfg"
        with tempfile.TemporaryDirectory(prefix="clase_quest_") as carpeta:
            fichero = Path(carpeta) / "pantalla_web.cfg"
            fichero.write_text(texto, encoding="utf-8")
            try:
                subprocess.run([*adb, "push", str(fichero), remoto], check=True, capture_output=True)
                subprocess.run([*adb, "shell", "run-as", args.paquete, "cp", remoto, "files/pantalla_web.cfg"], check=True)
            finally:
                subprocess.run([*adb, "shell", "rm", "-f", remoto], check=False)
        subprocess.run([*adb, "shell", "am", "start", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER", "-p", args.paquete], check=True, capture_output=True)
        print("Clase configurada y app abierta en " + serial)


if __name__ == "__main__":
    main()
