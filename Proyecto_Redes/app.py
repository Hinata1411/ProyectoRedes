# app.py (robusto ante cierre del servidor/cliente) — con logs estilo server
from flask import Flask, render_template, request, jsonify, Response
import threading
import time
import socket
import uuid
import struct
from collections import deque
import errno

from protocolo import capa_aplicacion, capa_transporte, capa_red, capa_enlace, desencapsular

app = Flask(__name__, template_folder='.')

app.config['MAX_CONTENT_LENGTH'] = 200 * 1024 * 1024
app.config['JSON_AS_ASCII'] = False

# ===== Estado global (protegido con lock) =====
transmisiones_activas = []
servidor_conectado = False
servidor_socket = None
socket_lock = threading.Lock()
ultimo_ip_servidor = None
ultimo_puerto_servidor = None

inbox = deque(maxlen=2000)     
received_files = {}              
rx_thread = None

# ===== Logs estilo server =====
logs = deque(maxlen=2000)       
LOG_EXCLUDE_LEVELS = set()       

def _ts_str():
    return time.strftime("%H:%M:%S")

def log_event(lvl="INFO", msg="", **kw):
    """
    Formato compatible con server_index.html:
      ts (HH:MM:SS), lvl, from, tipo, nombre, size_latin1, msg, contenido
    """
    lvl = (lvl or "LOG").upper()
    if lvl in LOG_EXCLUDE_LEVELS:
        return
    item = {"ts": _ts_str(), "lvl": lvl}
    if msg:
        item["msg"] = msg
    # copiar solo claves que nos interesan
    for k in ("from", "tipo", "nombre", "size_latin1", "contenido"):
        if k in kw and kw[k] is not None:
            item[k] = kw[k]
    logs.append(item)

# ===== Framing =====
PKT_MAGIC = b"PX1\x00"
PKT_HDR_LEN = 8
MAX_PACKET = 256 * 1024 * 1024

def _send_all(sock: socket.socket, data: bytes):
    view = memoryview(data)
    while view:
        n = sock.send(view)
        view = view[n:]

def send_packet(sock: socket.socket, payload: bytes):
    if not isinstance(payload, (bytes, bytearray)):
        raise TypeError("payload must be bytes")
    n = len(payload)
    if n > MAX_PACKET:
        raise ValueError(f"Packet too large ({n} > {MAX_PACKET})")
    header = PKT_MAGIC + struct.pack("!I", n)
    _send_all(sock, header)
    _send_all(sock, payload)

def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except OSError as e:
            # socket cerrado durante recv
            raise ConnectionError(f"recv_exact OSError: {e.errno}") from e
        if not chunk:
            raise ConnectionError("Socket closed while receiving")
        buf.extend(chunk)
    return bytes(buf)

def recv_packet(sock: socket.socket) -> bytes:
    header = _recv_exact(sock, PKT_HDR_LEN)
    if header[:4] != PKT_MAGIC:
        raise ValueError("Invalid packet magic")
    length = struct.unpack("!I", header[4:8])[0]
    if length > MAX_PACKET:
        raise ValueError(f"Packet too large: {length}")
    return _recv_exact(sock, length)

def _is_bad_sock_oserr(e: OSError) -> bool:
    # Linux: EBADF(9), ENOTSOCK(88) — Windows: WSAENOTSOCK(10038)
    return e.errno in (errno.EBADF, errno.ENOTSOCK, 10038)

def recv_next(sock: socket.socket, peek_timeout=2.0):
    """
    Lee siguiente elemento:
      - Devuelve ('ACK', None) si leyó 'ACK' (sin framing).
      - Devuelve ('PKT', payload) si hay paquete con framing.
      - Lanza ConnectionError si EOF o socket inválido.
    Usa MSG_PEEK + timeouts y maneja OSError comunes.
    """
    prev_to = sock.gettimeout()
    try:
        sock.settimeout(peek_timeout)
        try:
            peek = sock.recv(4, socket.MSG_PEEK)
        except socket.timeout:
            raise TimeoutError("peek timeout")
        except OSError as e:
            if _is_bad_sock_oserr(e):
                raise ConnectionError("Socket inválido/close durante peek") from e
            raise

        if not peek:
            raise ConnectionError("Socket closed (EOF)")

        if peek.startswith(b'ACK'):
            _ = sock.recv(3)  
            return ('ACK', None)

        sock.settimeout(None)  
        payload = recv_packet(sock)
        return ('PKT', payload)
    finally:
        try:
            sock.settimeout(prev_to)
        except Exception:
            pass

# ===== Modelo =====
class Transmision:
    def __init__(self, id, tipo, contenido_preview, origen, destino, servidor_ip, nombre_archivo=None):
        self.id = id
        self.tipo = tipo
        self.contenido_preview = contenido_preview
        self.origen = origen
        self.destino = destino
        self.servidor_ip = servidor_ip
        self.nombre_archivo = nombre_archivo
        self.estado = "iniciando"
        self.capas = []
        self.timestamp = time.time()
    def agregar_capa(self, capa, datos):
        self.capas.append({'nombre': capa, 'datos': datos, 'timestamp': time.time()})

def build_frame_texto(texto: str) -> bytes:
    app_data = capa_aplicacion("texto", texto)
    trans_data = capa_transporte(app_data)
    red_data = capa_red(trans_data)
    return capa_enlace(red_data)

def build_frame_archivo(nombre: str, latin1_data: str) -> bytes:
    app_data = capa_aplicacion("archivo", latin1_data, nombre)
    trans_data = capa_transporte(app_data)
    red_data = capa_red(trans_data)
    return capa_enlace(red_data)

def _enviar_frame_texto(sock, texto: str):
    send_packet(sock, build_frame_texto(texto))

def _cerrar_estado_conexion(motivo=""):
    """Cierra y marca desconectado (protegido con lock)."""
    global servidor_socket, servidor_conectado
    with socket_lock:
        s = servidor_socket
        servidor_socket = None
        servidor_conectado = False
        ip = ultimo_ip_servidor
        puerto = ultimo_puerto_servidor
    if s:
        try:
            try: s.shutdown(socket.SHUT_RDWR)
            except: pass
            s.close()
        except: pass
    if motivo:
        inbox.append({"tipo": "info", "detalle": motivo, "ts": time.time()})
        log_event("INFO", motivo, **({"from": f"{ip}:{puerto}"} if ip and puerto else {}))

def conectar_servidor(ip_servidor, puerto=55000):
    global servidor_socket, servidor_conectado, ultimo_ip_servidor, ultimo_puerto_servidor, rx_thread
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(6)
        s.connect((ip_servidor, puerto))
        _enviar_frame_texto(s, "__HELLO__")
        s.settimeout(3)
        typ, _ = recv_next(s)
        if typ != 'ACK':
            try: s.close()
            except: pass
            return False
        s.settimeout(None)
        try: s.settimeout(5.0)
        except: pass

        with socket_lock:
            servidor_socket = s
            servidor_conectado = True
            ultimo_ip_servidor = ip_servidor
            ultimo_puerto_servidor = puerto

        log_event("INFO", f"Cliente conectado", **{"from": f"{ip_servidor}:{puerto}"})

        def _rx_loop():
            """Loop de recepción robusto: maneja __SERVER_DOWN__, EOF, OSError/timeout."""
            while True:
                with socket_lock:
                    sock = servidor_socket
                    conectado = servidor_conectado

                if not conectado or not sock:
                    break

                try:
                    typ, payload = recv_next(sock, peek_timeout=2.0)

                except TimeoutError:
                    time.sleep(0.05)
                    continue
                except ConnectionError as e:
                    _cerrar_estado_conexion(f"Conexión cerrada: {e}")
                    break
                except OSError as e:
                    if _is_bad_sock_oserr(e):
                        _cerrar_estado_conexion("Socket inválido/cerrado (OSError)")
                        break
                    _cerrar_estado_conexion(f"RX OSError: {e}")
                    break
                except Exception as e:
                    _cerrar_estado_conexion(f"RX error: {e}")
                    break

                if typ == 'ACK':
                    continue

                try:
                    paquete = desencapsular(payload)
                    p = paquete["payload"]["data"]
                    t = p.get("tipo")
                    src = f"{ultimo_ip_servidor}:{ultimo_puerto_servidor}" if ultimo_ip_servidor and ultimo_puerto_servidor else "[SERVER]"

                    if t == "texto":
                        contenido = p.get("contenido", "")
                        if contenido == "__SERVER_DOWN__":
                            inbox.append({"tipo": "info", "detalle": "Servidor avisa: apagando…", "ts": time.time()})
                            log_event("INFO", "Servidor avisa: apagando…", **{"from": src, "tipo": "texto"})
                            _cerrar_estado_conexion("Conexión cerrada: servidor detenido")
                            break
                      
                        log_event("MSG", "", **{"from": src, "tipo": "texto", "contenido": contenido})
                        inbox.append({"tipo": "texto", "from": src, "contenido": contenido, "ts": time.time()})

                    elif t == "archivo":
                        name = p.get("nombre", "archivo")
                        latin1 = p.get("contenido", "")
                        fid = uuid.uuid4().hex[:12]
                        received_files[fid] = {"name": name, "latin1": latin1}
                        size = len(latin1)
                        log_event("MSG", "", **{"from": src, "tipo": "archivo", "nombre": name, "size_latin1": size})
                        inbox.append({"tipo": "archivo", "from": src, "nombre": name, "fid": fid, "size": size, "ts": time.time()})

                    else:
                        log_event("INFO", f"Paquete recibido tipo={t}", **{"from": src, "tipo": str(t)})
                        inbox.append({"tipo": "info", "detalle": f"Paquete recibido tipo={t}", "ts": time.time()})

                except Exception as e:
                    log_event("ERROR", f"Error al desencapsular: {e}")
                    inbox.append({"tipo": "error", "detalle": f"Error al desencapsular: {e}", "ts": time.time()})

                time.sleep(0.02)

            inbox.append({"tipo": "info", "detalle": "Conexión TCP cerrada", "ts": time.time()})
            log_event("INFO", "Conexión TCP cerrada", **({"from": f"{ultimo_ip_servidor}:{ultimo_puerto_servidor}"} if ultimo_ip_servidor and ultimo_puerto_servidor else {}))

        rx_thread = threading.Thread(target=_rx_loop, daemon=True)
        rx_thread.start()
        print(f"[WEB] Conectado (handshake OK) al servidor {ip_servidor}:{puerto}")
        return True

    except Exception as e:
        print(f"[ERROR] No se pudo conectar/handshake: {e}")
        _cerrar_estado_conexion("No se pudo conectar/handshake")
        return False

def enviar_mensaje_real(contenido_real, tipo="texto", nombre_archivo=None):
    with socket_lock:
        sock = servidor_socket
        conectado = servidor_conectado
        dst = f"{ultimo_ip_servidor}:{ultimo_puerto_servidor}" if ultimo_ip_servidor and ultimo_puerto_servidor else "[SERVER]"
    if not conectado or not sock:
        return False
    try:
        if tipo == "texto":
            frame = build_frame_texto(contenido_real)
        else:
            nombre = nombre_archivo or "archivo.bin"
            frame = build_frame_archivo(nombre, contenido_real)
        with socket_lock:
            if not servidor_socket or not servidor_conectado:
                return False
            send_packet(sock, frame)

        # Log TX al estilo server
        if tipo == "texto":
            log_event("TX", f"[CLIENTE] Unicast -> {dst}", **{"contenido": contenido_real})
        else:
            name = nombre_archivo or "archivo.bin"
            log_event("TX", f"[CLIENTE] Unicast -> {dst}", **{"tipo": "archivo", "nombre": name, "size_latin1": len(contenido_real)})

        return True
    except Exception as e:
        log_event("ERROR", f"Error al enviar: {e}")
        return False

# ===== Simulación UI =====
class TransmisionWrapper:
    pass

def simular_transmision(tipo, contenido_preview, origen, destino, servidor_ip, nombre_archivo=None):
    transmision_id = len(transmisiones_activas) + 1
    t = Transmision(transmision_id, tipo, contenido_preview, origen, destino, servidor_ip, nombre_archivo)
    transmisiones_activas.append(t)
    t.estado = "aplicacion"; t.agregar_capa("Capa de Aplicación", {"tipo": tipo, "nombre_archivo": (nombre_archivo if tipo == "archivo" else None), "contenido_preview": contenido_preview})
    time.sleep(0.1); t.estado = "transporte"; t.agregar_capa("Capa de Transporte", {"secuencia": 1, "total": 1, "checksum": "MD5:(calc)"})
    time.sleep(0.1); t.estado = "red"; t.agregar_capa("Capa de Red", {"origen": origen, "destino": destino, "protocolo": "IP"})
    time.sleep(0.1); t.estado = "enlace"; t.agregar_capa("Capa de Enlace", {"delimitador_inicio": "|INICIO|", "delimitador_fin": "|FIN|"})
    time.sleep(0.1); t.estado = "completada"
    return t

# ===== Rutas =====
@app.route('/')
def index():
    return render_template('index.html')

@app.post('/api/conectar')
def conectar_servidor_api():
    data = request.get_json(silent=True) or {}
    ip_servidor = data.get('ip_servidor', '127.0.0.1')
    puerto = int(data.get('puerto', 55000))
    ok = conectar_servidor(ip_servidor, puerto)
    if ok:
        return jsonify({'status': 'conectado', 'ip': ip_servidor, 'puerto': puerto})
    else:
        return jsonify({'status': 'error', 'mensaje': 'No se pudo conectar al servidor TCP o falló el handshake'}), 400

@app.post('/api/desconectar')
def desconectar_servidor_api():
    _cerrar_estado_conexion("Desconectado manualmente")
    return jsonify({'status': 'desconectado'})

@app.get('/api/estado')
def estado_conexion():
    with socket_lock:
        conectado = servidor_conectado
        ip = ultimo_ip_servidor if conectado else None
        puerto = ultimo_puerto_servidor if conectado else None
    return jsonify({'conectado': conectado, 'ip_servidor': ip, 'puerto': puerto})

@app.post('/api/transmision')
def crear_transmision():
    data = request.get_json(silent=True) or {}
    tipo = data.get('tipo', 'texto')
    contenido_real = data.get('contenido', '')
    origen = data.get('origen', '192.168.0.10')
    destino = data.get('destino', '192.168.0.20')
    servidor_ip = data.get('servidor_ip', ultimo_ip_servidor or '127.0.0.1')
    nombre_archivo = data.get('nombre_archivo')

    if tipo == 'archivo' and nombre_archivo:
        contenido_preview = f"[Archivo] {nombre_archivo} (latin1 chars: {len(str(contenido_real))})"
    else:
        s = str(contenido_real)
        contenido_preview = s[:100] + "..." if len(s) > 100 else s

    threading.Thread(target=simular_transmision, args=(tipo, contenido_preview, origen, destino, servidor_ip, nombre_archivo), daemon=True).start()

    def enviar_real():
        ok = enviar_mensaje_real(contenido_real, tipo=tipo, nombre_archivo=nombre_archivo)
        inbox.append({"tipo": "info", "detalle": f"Envío {'OK' if ok else 'FALLÓ'} ({tipo})", "ts": time.time()})
        # también dejar constancia en logs
        log_event("INFO", f"Envío {'OK' if ok else 'FALLÓ'} ({tipo})", **({"from": f"{ultimo_ip_servidor}:{ultimo_puerto_servidor}"} if ultimo_ip_servidor and ultimo_puerto_servidor else {}))
    threading.Thread(target=enviar_real, daemon=True).start()

    return jsonify({'status': 'enviado'})

@app.get('/api/transmisiones')
def obtener_transmisiones():
    return jsonify([{
        'id': t.id,
        'tipo': t.tipo,
        'contenido': t.contenido_preview,
        'origen': t.origen,
        'destino': t.destino,
        'servidor_ip': t.servidor_ip,
        'nombre_archivo': t.nombre_archivo,
        'estado': t.estado,
        'capas': t.capas,
        'timestamp': t.timestamp
    } for t in transmisiones_activas])

@app.get('/api/inbox')
def api_inbox():
    return jsonify(list(inbox))

@app.get('/api/logs')
def api_logs():
    # Igual forma que el server: devolvemos tal cual los elementos ya formateados por keys
    return jsonify(list(logs))

@app.get('/api/file/<fid>')
def download_file(fid):
    info = received_files.get(fid)
    if not info:
        return jsonify({"error": "Archivo no encontrado"}), 404
    name = info["name"]
    latin1 = info["latin1"]
    data = latin1.encode('latin1')  # 1:1 perfecto
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    return Response(data, headers=headers, mimetype='application/octet-stream')

@app.get('/api/protocolo/info')
def info_protocolo():
    return jsonify({
        'capas': [
            {'nombre': 'Capa de Aplicación', 'funcion': 'Maneja datos de usuario', 'encabezado': 'Tipo, contenido, metadatos', 'ejemplo': 'HTTP, FTP, SMTP'},
            {'nombre': 'Capa de Transporte', 'funcion': 'Flujo, errores, segmentación', 'encabezado': 'Secuencia, checksum, puerto', 'ejemplo': 'TCP, UDP'},
            {'nombre': 'Capa de Red', 'funcion': 'Enrutamiento y direccionamiento', 'encabezado': 'IP origen/destino, TTL', 'ejemplo': 'IP, ICMP'},
            {'nombre': 'Capa de Enlace', 'funcion': 'Acceso al medio, errores', 'encabezado': 'Delimitadores, MAC', 'ejemplo': 'Ethernet, WiFi'}
        ],
        'tipos_transmision': [
            {'tipo': 'Unicast', 'descripcion': 'Punto a punto', 'caracteristicas': 'Un emisor, un receptor'},
            {'tipo': 'Broadcast', 'descripcion': 'A todos los nodos', 'caracteristicas': 'Un emisor, todos los receptores'},
            {'tipo': 'Multicast', 'descripcion': 'Grupo específico', 'caracteristicas': 'Un emisor, varios receptores'}
        ]
    })

if __name__ == '__main__':
    print("Interfaz Web Cliente en http://localhost:5001")
    app.run(debug=False, host='0.0.0.0', port=5001)
