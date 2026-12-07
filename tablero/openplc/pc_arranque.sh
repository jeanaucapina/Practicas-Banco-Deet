#!/bin/sh
# PC del alumno, versión ligera: terminal web (ttyd, 7681) y convertidor USB-RS485
# en /dev/ttyUSB0. Sin escritorio (ver Dockerfile.pc). Si se pasa un comando (el atacante
# de la U6 lo hace), se ejecuta ese en lugar de la terminal del PC.
if [ $# -gt 0 ]; then exec "$@"; fi
# Prompt de la terminal con la IP del banco, como en el PC del laboratorio.
grep -q "PS1=.*alumno" /root/.bashrc 2>/dev/null || cat >> /root/.bashrc <<'EOF'
export PS1='alumno@pc-banco:\w\$ '
echo "PC del banco (versión ligera: solo terminal). Red: $(ip -4 -o addr show | awk '/192\.168\.1\./{print $2" "$4}' | head -1 || true)"
echo "Si no hay 192.168.1.x: enchufa en el 3D el cable del PC al switch del tablero."
echo "Editor de escalera, QModMaster y Wireshark gráfico: .\\lab.ps1 escritorio (en el PC anfitrión)."
EOF
mkdir -p /proyectos/ejemplos
cp -rn /ejemplos/* /proyectos/ejemplos/ 2>/dev/null
ttyd -p 7681 -W -t titleFixed="Terminal del PC (192.168.1.100)" bash -l &
# Convertidor USB-RS485: igual que en el PC completo (openplc/usb485.py); se reintenta solo.
(
    while true; do
        python3 /opt/banco/usb485.py
        sleep 2
    done
) &
wait
