# server_ui.py
import socket
import threading
import time
import uuid
import struct
from collections import deque, defaultdict
from flask import Flask, render_template, request, jsonify, Response

# Tu protocolo (mantén tu implementación existente)
from protocolo import capa_aplicacion, capa_transporte, capa_red, capa_enlace, desencapsular

app = Flask(__name__, template_folder='.')

# =========================
#  CONFIG LOGS / HANDSHAKE
# =========================
HANDSHAKE_LOG_LEVEL = "WARN"
RL_WINDOW = 300.0  # rate-limit por IP para avisos de handshake (segundos)
LOG_EXCLUDE_LEVELS = {"DEBUG", "WARN", "ERROR"}  # ocultar niveles técnicos en el dashboard

def log_event(event: dict):
    event["ts"] = time.strftime("%H:%M:%S")
    logs.append(event)

def log_handshake(level, msg):
    if HANDSHAKE_LOG_LEVEL is None:
        return
    log_event({"lvl": level, "msg": msg})

# =========================
#  ESTADO DEL SERVIDOR TCP
# =========================
HOST_DEFAULT = "0.0.0.0"
PORT_DEFAULT = 55000

srv_lock = threading.Lock()
srv_running = False
srv_host = HOST_DEFAULT
srv_port = PORT_DEFAULT
srv_sock = None
accept_thread = None

# client_id -> {"conn": socket, "addr": (ip, port), "last_seen": ts}
clients = {}
# ip -> client_id (para deduplicar)
ip_index = {}
# logs para UI
logs = deque(maxlen=2000)
# rate-limit handshake: ip -> último_ts
handshake_rl = defaultdict(float)

# Inbox (chat) y archivos recibidos (para descargas desde UI)
inbox = deque(maxlen=2000)   # {"tipo":"texto"/"archivo", ...}
received_files = {}          # fid -> {"name": str, "latin1": str}

# ====== Historial de Transmisiones (como en cliente/app) ======
transmisiones_activas = deque(maxlen=1000)  # historial (FIFO)
_tx_id = 0
def _next_tx_id():
    global _tx_id
    _tx_id += 1
    return _tx_id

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

def _preview_from(tipo, contenido_real, nombre_archivo=None):
    if tipo == 'archivo':
        name = nombre_archivo or 'archivo.bin'
        return f"[Archivo] {name} (latin1 chars: {len(str(contenido_real))})"
    s = str(contenido_real or "")
    return s[:100] + ("..." if len(s) > 100 else "")

def _simular_capas_en_transmision(t: Transmision, origen_ip="SERVER", destino_ip="clientes"):
    # Igual que en app/cliente (sin sleeps para no bloquear)
    t.estado = "aplicacion"; t.agregar_capa("Capa de Aplicación", {
        "tipo": t.tipo,
        "nombre_archivo": (t.nombre_archivo if t.tipo == "archivo" else None),
        "contenido_preview": t.contenido_preview
    })
    t.estado = "transporte"; t.agregar_capa("Capa de Transporte", {"secuencia": 1, "total": 1, "checksum": "MD5:(calc)"})
    t.estado = "red";        t.agregar_capa("Capa de Red", {"origen": origen_ip, "destino": destino_ip, "protocolo": "IP"})
    t.estado = "enlace";     t.agregar_capa("Capa de Enlace", {"delimitador_inicio": "|INICIO|", "delimitador_fin": "|FIN|"})
    t.estado = "completada"

def _registrar_tx(tipo, contenido_real, origen, destino, nombre_archivo=None):
    """Crea y guarda una Transmision en el historial."""
    contenido_preview = _preview_from(tipo, contenido_real, nombre_archivo)
    t = Transmision(
        id=_next_tx_id(),
        tipo=tipo,
        contenido_preview=contenido_preview,
        origen=origen,
        destino=destino,
        servidor_ip=f"{srv_host}:{srv_port}",
        nombre_archivo=nombre_archivo
    )
    _simular_capas_en_transmision(t, origen_ip=origen, destino_ip=destino)
    transmisiones_activas.append(t)

# =========================
#  FRAMING (length-prefix)
# =========================
PKT_MAGIC = b"PX1\x00"
PKT_HDR_LEN = 8  # 4 bytes magic + 4 bytes length
MAX_PACKET = 256 * 1024 * 1024  # 256 MB

def _send_all(conn: socket.socket, data: bytes):
    view = memoryview(data)
    while view:
        n = conn.send(view)
        view = view[n:]

def send_packet(conn: socket.socket, payload: bytes):
    """Enmarca y envía un payload (bytes) sobre TCP."""
    if not isinstance(payload, (bytes, bytearray)):
        raise TypeError("payload must be bytes")
    n = len(payload)
    if n > MAX_PACKET:
        raise ValueError(f"Packet too large ({n} > {MAX_PACKET})")
    header = PKT_MAGIC + struct.pack("!I", n)
    _send_all(conn, header); _send_all(conn, payload)

def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Socket closed while receiving")
        buf.extend(chunk)
    return bytes(buf)

def recv_packet(conn: socket.socket) -> bytes:
    header = _recv_exact(conn, PKT_HDR_LEN)
    if header[:4] != PKT_MAGIC:
        raise ValueError("Invalid packet magic")
    length = struct.unpack("!I", header[4:8])[0]
    if length > MAX_PACKET:
        raise ValueError(f"Packet too large: {length}")
    return _recv_exact(conn, length)

def recv_next(conn: socket.socket):
    """
    Distingue entre ACK sin framing y un paquete con framing.
    Retorna ('ACK', None) o ('PKT', payload_bytes).
    """
    peek = conn.recv(4, socket.MSG_PEEK)
    if not peek:
        raise ConnectionError("Socket closed")
    if peek.startswith(b'ACK'):
        _ = conn.recv(3)  # consume 'ACK'
        return ('ACK', None)
    payload = recv_packet(conn)
    return ('PKT', payload)

# =========================
#  HELPERS DE PROTOCOLO
# =========================
def build_frame_texto(texto: str) -> bytes:
    app_p = capa_aplicacion("texto", texto)
    trn = capa_transporte(app_p)
    red = capa_red(trn)
    return capa_enlace(red)

def build_frame_archivo(nombre: str, latin1_data: str) -> bytes:
    app_p = capa_aplicacion("archivo", latin1_data, nombre)
    trn = capa_transporte(app_p)
    red = capa_red(trn)
    return capa_enlace(red)

def _send_frame_to_conn(conn: socket.socket, frame: bytes):
    send_packet(conn, frame)

def _broadcast_frame(frame: bytes, skip_id=None):
    muertos = []
    for cid, info in list(clients.items()):
        if skip_id and cid == skip_id:
            continue
        try:
            _send_frame_to_conn(info["conn"], frame)
        except Exception as e:
            log_event({"lvl": "WARN", "msg": f"Fallo al enviar a {cid}: {e}"})
            muertos.append(cid)
    # limpia desconectados
    for cid in muertos:
        try:
            c = clients.pop(cid, None)
            if c:
                try: c["conn"].close()
                except: pass
        except: pass
    # limpia índice de IP coherente
    for ip, cid in list(ip_index.items()):
        if cid not in clients:
            ip_index.pop(ip, None)

def _dedup_ip(ip, new_cid):
    old_cid = ip_index.get(ip)
    if old_cid and old_cid in clients and old_cid != new_cid:
        try:
            old_conn = clients[old_cid]["conn"]
            try:
                old_conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
            except: pass
            try: old_conn.shutdown(socket.SHUT_RDWR)
            except: pass
            try: old_conn.close()
            except: pass
        except: pass
        clients.pop(old_cid, None)
        log_event({"lvl": "INFO", "msg": f"Conexión previa desde {ip} reemplazada (dedup)"})
    ip_index[ip] = new_cid

def _sender_tag(addr):
    ip, port = addr
    return f"{ip}:{port}"

# =========================
#  HILOS TCP
# =========================
def _perform_handshake(conn, addr):
    """
    Espera un paquete framed con texto '__HELLO__' y responde ACK (sin framing).
    """
    ip = addr[0]
    t_end = time.time() + 3.0
    try:
        conn.settimeout(0.5)
        while time.time() < t_end:
            try:
                typ, payload = recv_next(conn)
                if typ == 'ACK':
                    continue
                paquete = desencapsular(payload)
                data = paquete.get("payload", {}).get("data", {})
                if data.get("tipo") == "texto" and data.get("contenido") == "__HELLO__":
                    conn.sendall(b"ACK")
                    return True
            except socket.timeout:
                continue
            except Exception as e:
                now = time.time()
                if now - handshake_rl[ip] >= RL_WINDOW:
                    log_handshake("WARN", f"Handshake inválido {addr}: {e}")
                    handshake_rl[ip] = now
                return False
        now = time.time()
        if now - handshake_rl[ip] >= RL_WINDOW:
            log_handshake("WARN", f"Handshake: sin datos iniciales desde {addr}")
            handshake_rl[ip] = now
        return False
    finally:
        try: conn.settimeout(300)
        except: pass

def _client_thread(cid: str, conn: socket.socket, addr):
    ip = addr[0]
    if not _perform_handshake(conn, addr):
        try:
            try:
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
            except: pass
            conn.close()
        except: pass
        return

    with srv_lock:
        _dedup_ip(ip, cid)
        clients[cid] = {"conn": conn, "addr": addr, "last_seen": time.time()}
    log_event({"lvl": "INFO", "msg": f"Cliente conectado", "from": _sender_tag(addr)})

    try:
        conn.settimeout(300)
        while True:
            typ, payload = recv_next(conn)
            if typ == 'ACK':
                continue

            with srv_lock:
                if cid in clients:
                    clients[cid]["last_seen"] = time.time()

            try:
                paquete = desencapsular(payload)
                data = paquete["payload"]["data"]
                t = data.get("tipo")

                if t == "texto":
                    contenido = data.get("contenido", "")
                    if contenido != "__PING__":
                        log_event({"lvl": "MSG", "from": _sender_tag(addr), "tipo": "texto", "contenido": contenido})
                        inbox.append({"tipo": "texto", "from": _sender_tag(addr), "contenido": contenido, "ts": time.time()})
                        # Historial: entrada de cliente -> servidor
                        _registrar_tx(
                            tipo="texto",
                            contenido_real=contenido,
                            origen=_sender_tag(addr),
                            destino="SERVER",
                            nombre_archivo=None
                        )
                elif t == "archivo":
                    name = data.get("nombre", "")
                    latin1 = data.get("contenido", "")
                    fid = uuid.uuid4().hex[:12]
                    received_files[fid] = {"name": name, "latin1": latin1}
                    log_event({"lvl": "MSG", "from": _sender_tag(addr), "tipo": "archivo", "nombre": name, "size_latin1": len(latin1)})
                    inbox.append({"tipo": "archivo", "from": _sender_tag(addr), "nombre": name, "fid": fid, "size": len(latin1), "ts": time.time()})
                    # Historial: archivo de cliente -> servidor
                    _registrar_tx(
                        tipo="archivo",
                        contenido_real=f"(archivo {name}, {len(latin1)} chars latin1)",
                        origen=_sender_tag(addr),
                        destino="SERVER",
                        nombre_archivo=name
                    )
                else:
                    log_event({"lvl": "MSG", "from": _sender_tag(addr), "tipo": str(t)})

            except Exception as e:
                log_event({"lvl": "DEBUG", "msg": f"Frame no reconocido de {addr}: {e}"})

            try:
                conn.sendall(b"ACK")
            except Exception as e:
                log_event({"lvl": "WARN", "msg": f"No se pudo enviar ACK a {cid}: {e}"})

            _broadcast_frame(payload, skip_id=cid)

    except (socket.timeout, ConnectionError):
        log_event({"lvl": "INFO", "msg": f"Timeout/Desconexión cliente", "from": _sender_tag(addr)})
    except Exception as e:
        log_event({"lvl": "WARN", "msg": f"Hilo cliente: {e}", "from": _sender_tag(addr)})
    finally:
        with srv_lock:
            try: conn.close()
            except: pass
            clients.pop(cid, None)
            if ip_index.get(ip) == cid:
                ip_index.pop(ip, None)
        log_event({"lvl": "INFO", "msg": f"Cliente desconectado", "from": _sender_tag(addr)})

def _accept_loop():
    global srv_running, srv_sock
    log_event({"lvl": "INFO", "msg": f"Escuchando en {srv_host}:{srv_port}"})
    try:
        while True:
            with srv_lock:
                if not srv_running or srv_sock is None:
                    break
                s = srv_sock
            try:
                conn, addr = s.accept()
            except OSError:
                break
            cid = uuid.uuid4().hex[:8]
            th = threading.Thread(target=_client_thread, args=(cid, conn, addr), daemon=True)
            th.start()
    except Exception as e:
        log_event({"lvl": "WARN", "msg": f"Loop aceptar: {e}"})
    finally:
        log_event({"lvl": "INFO", "msg": "Aceptador detenido"})

def start_server(host: str, port: int):
    global srv_running, srv_host, srv_port, srv_sock, accept_thread
    with srv_lock:
        if srv_running:
            return False, "Servidor ya está corriendo"
        srv_host, srv_port = host, port
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
        s.listen(50)
        srv_sock = s
        srv_running = True

    accept_thread = threading.Thread(target=_accept_loop, daemon=True)
    accept_thread.start()
    return True, "Servidor iniciado"

def stop_server():
    """
    Detiene el servidor con cierre GRÁCIL:
      1) Envía '__SERVER_DOWN__' framed a todos.
      2) shutdown(SHUT_WR) para dar EOF al cliente.
      3) Pequeña espera (150ms).
      4) close().
    """
    global srv_running, srv_sock
    with srv_lock:
        # 1) Aviso best-effort
        try:
            bye_frame = build_frame_texto("__SERVER_DOWN__")
            for cid, info in list(clients.items()):
                try: _send_frame_to_conn(info["conn"], bye_frame)
                except: pass
        except: pass

        # 2) Paramos aceptación
        srv_running = False

        # 3) Cerramos socket de escucha
        if srv_sock:
            try: srv_sock.close()
            except: pass
            srv_sock = None

        # 4) FIN a cada cliente para que reciban EOF
        for cid, info in list(clients.items()):
            try:
                conn = info["conn"]
                try: conn.shutdown(socket.SHUT_WR)   # FIN → recv() devuelve b''
                except: pass
            except: pass

        # 5) Espera breve para que llegue el EOF
        time.sleep(0.15)

        # 6) Cierre definitivo
        for cid, info in list(clients.items()):
            try:
                conn = info["conn"]
                try: conn.close()
                except: pass
            except: pass

        clients.clear()
        ip_index.clear()

    log_event({"lvl": "INFO", "msg": "Servidor detenido"})
    return True, "Servidor detenido"

# =========================
#  RUTAS FLASK
# =========================
@app.route("/")
def index():
    return render_template("server_index.html")

@app.get("/api/state")
def api_state():
    with srv_lock:
        state = {
            "running": srv_running,
            "host": srv_host,
            "port": srv_port,
            "clients": [{"id": cid, "ip": info["addr"][0], "port": info["addr"][1], "last": info["last_seen"]} for cid, info in clients.items()]
        }
    return jsonify(state)

@app.get("/api/logs")
def api_logs():
    # Solo mostramos niveles tipo “chat”: MSG, TX e INFO (se ocultan DEBUG/WARN/ERROR arriba)
    filtered = [e for e in list(logs) if (e.get("lvl") or "").upper() not in LOG_EXCLUDE_LEVELS]
    return jsonify(filtered)

@app.get("/api/inbox")
def api_inbox():
    return jsonify(list(inbox))

@app.get("/api/transmisiones")
def api_transmisiones():
    # Igual estructura que en app.py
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

@app.get("/api/file/<fid>")
def api_file(fid):
    info = received_files.get(fid)
    if not info:
        return jsonify({"ok": False, "msg": "Archivo no encontrado"}), 404
    name = info["name"]
    latin1 = info["latin1"]
    data = latin1.encode("latin1")
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    return Response(data, headers=headers, mimetype="application/octet-stream")

@app.post("/api/start")
def api_start():
    data = request.get_json(silent=True) or {}
    host = data.get("host", HOST_DEFAULT)
    port = int(data.get("port", PORT_DEFAULT))
    ok, msg = start_server(host, port)
    code = 200 if ok else 400
    return jsonify({"ok": ok, "msg": msg}), code

@app.post("/api/stop")
def api_stop():
    ok, msg = stop_server()
    return jsonify({"ok": ok, "msg": msg})

@app.post("/api/broadcast/text")
def api_broadcast_text():
    data = request.get_json(silent=True) or {}
    texto = data.get("texto", "").strip()
    if not texto:
        return jsonify({"ok": False, "msg": "Texto vacío"}), 400
    frame = build_frame_texto(texto)
    _broadcast_frame(frame)
    log_event({"lvl": "TX", "from": "SERVER", "msg": f"Broadcast texto", "contenido": texto})
    inbox.append({"tipo": "texto", "from": "SERVER", "contenido": texto, "ts": time.time()})
    # Historial: broadcast server -> todos
    _registrar_tx(
        tipo="texto",
        contenido_real=texto,
        origen="SERVER",
        destino="BROADCAST(todos)",
        nombre_archivo=None
    )
    # Flag para limpiar el formulario en el frontend
    return jsonify({"ok": True, "msg": "Broadcast OK", "reset": True})

@app.post("/api/broadcast/file")
def api_broadcast_file():
    if "file" not in request.files:
        return jsonify({"ok": False, "msg": "No file"}), 400
    f = request.files["file"]
    raw = f.read()
    latin1 = raw.decode("latin1")
    frame = build_frame_archivo(f.filename, latin1)
    _broadcast_frame(frame)
    fid = uuid.uuid4().hex[:12]
    received_files[fid] = {"name": f.filename, "latin1": latin1}
    inbox.append({"tipo": "archivo", "from": "SERVER", "nombre": f.filename, "fid": fid, "size": len(latin1), "ts": time.time()})
    log_event({"lvl": "TX", "from": "SERVER", "msg": f"Broadcast archivo: {f.filename} ({len(latin1)} latin1)"})
    # Historial: broadcast archivo
    _registrar_tx(
        tipo="archivo",
        contenido_real=f"(archivo {f.filename}, {len(latin1)} chars latin1)",
        origen="SERVER",
        destino="BROADCAST(todos)",
        nombre_archivo=f.filename
    )
    # Flag para limpiar el formulario en el frontend
    return jsonify({"ok": True, "msg": "Broadcast archivo OK", "reset": True})

@app.post("/api/unicast/text")
def api_unicast_text():
    data = request.get_json(silent=True) or {}
    cid = data.get("client_id")
    texto = data.get("texto", "").strip()
    if not cid or not texto:
        return jsonify({"ok": False, "msg": "Falta client_id o texto"}), 400
    with srv_lock:
        info = clients.get(cid)
    if not info:
        return jsonify({"ok": False, "msg": "Cliente no existe"}), 404
    frame = build_frame_texto(texto)
    try:
        _send_frame_to_conn(info["conn"], frame)
        tag = _sender_tag(info["addr"])
        log_event({"lvl": "TX", "from": "SERVER", "msg": f"Unicast -> {tag}", "contenido": texto})
        inbox.append({"tipo": "texto", "from": f"SERVER→{tag}", "contenido": texto, "ts": time.time()})
        # Historial: unicast
        _registrar_tx(
            tipo="texto",
            contenido_real=texto,
            origen="SERVER",
            destino=tag,
            nombre_archivo=None
        )
        return jsonify({"ok": True, "msg": "Enviado"})
    except Exception as e:
        return jsonify({"ok": False, "msg": f"Error enviando: {e}"}), 500

if __name__ == "__main__":
    print("Servidor Web (dashboard): http://localhost:5002")
    app.run(host="0.0.0.0", port=5002, debug=False)
