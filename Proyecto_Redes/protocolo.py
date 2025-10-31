import json
import hashlib

# ---------------------------
# Simulación de MODELO EN CAPAS
# ---------------------------

def capa_aplicacion(tipo, contenido, nombre_archivo=None):
    """Genera encabezado de aplicación"""
    paquete = {
        "tipo": tipo,  # texto o archivo
        "nombre": nombre_archivo,
        "contenido": contenido
    }
    return paquete

def capa_transporte(data, seq=1, total=1):
    """Agrega encabezado de transporte con número de secuencia y checksum"""
    checksum = hashlib.md5(json.dumps(data).encode()).hexdigest()
    paquete = {
        "seq": seq,
        "total": total,
        "checksum": checksum,
        "data": data
    }
    return paquete

def capa_red(data, origen="192.168.0.10", destino="192.168.0.20"):
    """Encapsula en capa de red"""
    paquete = {
        "origen": origen,
        "destino": destino,
        "payload": data
    }
    return paquete

def capa_enlace(data):
    """Frame con delimitadores"""
    frame = f"|INICIO|{json.dumps(data)}|FIN|"
    return frame.encode()

def desencapsular(frame_bytes):
    """Proceso inverso: desencapsulación capa por capa"""
    frame_str = frame_bytes.decode()
    limpio = frame_str.replace("|INICIO|", "").replace("|FIN|", "")
    paquete = json.loads(limpio)
    return paquete