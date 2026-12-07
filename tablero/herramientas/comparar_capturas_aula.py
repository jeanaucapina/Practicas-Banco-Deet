#!/usr/bin/env python3
"""Compara capturas fijas sin modificarlas (requiere Pillow).

En esta fase el rig todavía no está montado en KukaLab: se compara toda la imagen.
Al integrarlo, añadir una máscara explícita del puesto para excluir sus píxeles.
"""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter


def comparar(antes: Path, despues: Path, umbral: int, mascara: Path | None = None) -> dict:
    with Image.open(antes) as origen, Image.open(despues) as destino:
        if origen.size != destino.size:
            raise ValueError(f"Resoluciones distintas: {antes.name}")
        diferencia = ImageChops.difference(origen.convert("RGB"), destino.convert("RGB"))
        datos = diferencia.tobytes()
        seleccion = bytes([255]) * (origen.width * origen.height)
        if mascara is not None:
            with Image.open(mascara) as m:
                if m.size != origen.size:
                    raise ValueError("Máscara de distinto tamaño")
                # Excluir un píxel de borde para no confundir antialias con luz.
                seleccion = m.convert("L").filter(ImageFilter.MinFilter(3)).tobytes()
        total = sum(v > 127 for v in seleccion)
        if total == 0:
            raise ValueError("La máscara no contiene la planta")
        cambiados = sum(max(datos[i*3:i*3 + 3]) > umbral for i, v in enumerate(seleccion) if v > 127)
        return {"imagen": antes.name, "pixeles": total, "cambiados": cambiados,
                "porcentaje": 100 * cambiados / total}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("antes", type=Path)
    parser.add_argument("despues", type=Path)
    parser.add_argument("--umbral", type=int, default=8, choices=range(256), metavar="0..255")
    parser.add_argument("--mascaras", type=Path, help="Máscaras blancas de las mallas de cada planta")
    parser.add_argument("--excluir", nargs="*", default=[], help="Puestos cuyo aspecto sí se está modificando")
    args = parser.parse_args()
    originales = sorted(p for p in args.antes.glob("*.png") if p.stem not in args.excluir)
    if not originales:
        parser.error("No hay capturas PNG en el directorio de referencia")
    resultados = [comparar(p, args.despues / p.name, args.umbral,
                          args.mascaras / p.name if args.mascaras else None) for p in originales]
    print(json.dumps({"umbral_por_canal": args.umbral, "resultados": resultados}, indent=2))
    return int(any(r["porcentaje"] > 2.0 for r in resultados))


if __name__ == "__main__":
    raise SystemExit(main())
