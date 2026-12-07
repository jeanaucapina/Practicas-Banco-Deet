"""Concesión de mando del aula y suspensión reversible del banco Docker.

La pasarela/panel/captura siguen vivos. No modifica cableado, volúmenes ni energía.
Todas las operaciones se llaman bajo el bloqueo de operaciones de la pasarela.
"""
import asyncio
import json
import time


class SesionAula:
    OBLIGATORIOS = {"tab1-controllino", "tab1-esp32plc", "tab2-controllino", "tab2-esp32plc"}
    LOGICA = OBLIGATORIOS | {"tab-broker", "tab-lora", "tab-s7", "tab-pnio",
                            "tab-nodered", "tab1-openplc", "tab2-openplc", "tab-fuxa", "tab-atacante"}
    CADUCIDAD = 20.0

    def __init__(self, docker, puede_reanudar=lambda nombre: True, reloj=time.monotonic):
        self.docker = docker
        self.puede_reanudar = puede_reanudar
        self.reloj = reloj
        self.propietario = None
        self.sesion = ""
        self.vence = 0.0
        self.suspendido = False
        self.pausados_por_aula = set()
        self.pausados_ajenos = set()
        self.estado = "libre"
        self.error = ""

    def foto(self):
        return {"version": 1, "ocupada": self.propietario is not None,
                "suspendido": self.suspendido, "estado": self.estado, "error": self.error}

    async def _docker(self, *args):
        codigo, salida = await asyncio.to_thread(self.docker, *args)
        if codigo:
            # No incorporar salida arbitraria del contenedor ni programas del alumno.
            raise RuntimeError("Docker no pudo ejecutar %s" % args[0])
        return salida

    async def _objetivos(self):
        filas = await self._docker("ps", "-a", "--format", "{{json .}}")
        objetivos = set()
        presentes = set()
        registros = [json.loads(linea) for linea in filas.splitlines()]
        raices = {"/tablero"}
        for fila in registros:
            etiquetas = dict(par.split("=", 1) for par in fila.get("Labels", "").split(",") if "=" in par)
            if etiquetas.get("com.docker.compose.project") == "tablero" and fila["Names"] in self.LOGICA:
                directorio = etiquetas.get("com.docker.compose.project.working_dir", "").replace("\\", "/").rstrip("/")
                if directorio:
                    raices.add(directorio)
        for fila in registros:
            nombre = fila["Names"]
            etiquetas = dict(par.split("=", 1) for par in fila.get("Labels", "").split(",") if "=" in par)
            proyecto = etiquetas.get("com.docker.compose.project", "")
            directorio = etiquetas.get("com.docker.compose.project.working_dir", "").replace("\\", "/")
            es_base = proyecto == "tablero" and nombre in self.LOGICA
            es_practica = any(directorio.startswith(r + "/run/pc/") or
                              (directorio.startswith(r + "/practicas/") and directorio.endswith("/pc"))
                              for r in raices)
            if not (es_base or es_practica):
                continue
            if fila.get("State") not in ("running", "paused"):
                if nombre in self.OBLIGATORIOS:
                    raise RuntimeError("Equipo del banco detenido: " + nombre)
                continue
            objetivos.add(nombre)
            presentes.add(nombre)
        if not self.OBLIGATORIOS <= presentes:
            raise RuntimeError("Faltan equipos del banco: " + ", ".join(sorted(self.OBLIGATORIOS - presentes)))
        return objetivos

    async def _pausado(self, nombre):
        estado = await self._docker("inspect", "-f", "{{.State.Running}}|{{.State.Paused}}", nombre)
        if not estado.startswith("true|"):
            raise RuntimeError("Equipo dejó de ejecutarse: " + nombre)
        return estado.strip() == "true|true"

    async def cambiar(self, suspender):
        self.error = ""
        self.estado = "parando" if suspender else "reanudando"
        # Mantener la barrera aunque falle Docker parcialmente: no anunciar éxito.
        self.suspendido = True
        try:
            objetivos = await self._objetivos()
            if suspender:
                for nombre in sorted(objetivos):
                    if await self._pausado(nombre):
                        if nombre not in self.pausados_por_aula:
                            self.pausados_ajenos.add(nombre)
                    else:
                        await self._docker("pause", nombre)
                        self.pausados_por_aula.add(nombre)
                if not all([await self._pausado(n) for n in sorted(objetivos)]):
                    raise RuntimeError("Pausa Docker sin confirmar")
            else:
                for nombre in sorted(self.pausados_por_aula & objetivos):
                    if self.puede_reanudar(nombre):
                        if await self._pausado(nombre):
                            await self._docker("unpause", nombre)
                        if await self._pausado(nombre):
                            raise RuntimeError("Reanudación Docker sin confirmar: " + nombre)
                self.pausados_por_aula.clear()
                self.suspendido = False
            self.estado = "parada" if suspender else "activa"
            return True
        except (RuntimeError, ValueError, KeyError) as error:
            self.estado = "error"
            self.error = str(error)
            return False

    async def solicitar(self, datos, propietario):
        accion = datos.get("accion")
        sesion = datos.get("sesion")
        respuesta = {"t": "aula_resultado", "id": datos.get("id"), "ok": False}
        if not isinstance(sesion, str) or not 8 <= len(sesion) <= 128:
            return {**respuesta, "error": "Sesión inválida", "aula": self.foto()}
        if accion == "adquirir":
            if self.propietario is not None and (self.propietario is not propietario or self.sesion != sesion):
                return {**respuesta, "error": "El banco está ocupado por otra sesión", "aula": self.foto()}
            self.propietario, self.sesion = propietario, sesion
        if self.propietario is not propietario or self.sesion != sesion:
            return {**respuesta, "error": "Esta conexión no tiene el mando del banco", "aula": self.foto()}
        self.vence = self.reloj() + self.CADUCIDAD
        if accion in ("adquirir", "latido"):
            respuesta["ok"] = True
        elif accion in ("pausar", "reanudar", "liberar", "devolver"):
            respuesta["ok"] = await self.cambiar(accion in ("pausar", "liberar"))
            if accion in ("liberar", "devolver") and respuesta["ok"]:
                self.propietario, self.sesion = None, ""
        else:
            self.error = "Acción del aula desconocida"
        return {**respuesta, "error": self.error, "aula": self.foto()}

    async def caducar(self):
        if self.propietario is not None and self.reloj() >= self.vence:
            if await self.cambiar(True):
                self.propietario, self.sesion = None, ""
            # Si falla, retener la barrera y volver a intentar; nunca fingir parada.

    async def desconectar(self, propietario):
        if self.propietario is propietario:
            self.vence = 0.0
            await self.caducar()
