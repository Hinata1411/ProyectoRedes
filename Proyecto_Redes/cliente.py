# client.py
import socket
import os
import threading
import sys
import time
import struct
import queue
from protocolo import capa_aplicacion, capa_transporte, capa_red, capa_enlace, desencapsular

DEFAULT_PORT = 55000

# ===== Heartbeat (para detectar cortes silenciosos) =====
HB_INTERVAL = 2.0
HB_TIMEOUT  = 3.0
last_ack_ts = 0.0

alive_lock = threading.Lock()
running = True

server_ip = None
server_port = DEFAULT_PORT

sock = None
sock_lock = threading.Lock()

# ===== Cola para input no bloqueante (evita quedar pegado en input()) =====
input_q = queue.Queue()

def _stdin_reader():
    while True:
        try:
            line = input()
        except EOFError:
            break
        except Exception:
            break
        input_q.put(line)

def get_user_line(prompt: str):
    """Lee del usuario sin bloquear indefinidamente; retorna None si running == False."""
    print(prompt, end='', flush=True)
    while True:
        with alive_lock:
            if not running:
                return None
        try:
            return input_q.get(timeout=0.2)
        except queue.Empty:
            continue

# =========================
#  FRAMING (length-prefix)
# =========================
PKT_MAGIC = b"PX1\x00"
PKT_HDR_LEN = 8
MAX_PACKET = 256 * 1024 * 1024

def _send_all(s: socket.socket, data: bytes):
    view = memoryview(data)
    while view:
        n = s.send(view)
        view = view[n:]

def send_packet(s: socket.socket, payload: bytes):
    if not isinstance(payload, (bytes, bytearray)):
        raise TypeError("payload must be bytes")
    n = len(payload)
    if n > MAX_PACKET:
        raise ValueError(f"Packet too large ({n} > {MAX_PACKET})")
    header = PKT_MAGIC + struct.pack("!I", n)
    _send_all(s, header); _send_all(s, payload)

def _recv_exact(s: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Socket closed while receiving")
        buf.extend(chunk)
    return bytes(buf)

def recv_packet(s: socket.socket) -> bytes:
    header = _recv_exact(s, PKT_HDR_LEN)
    if header[:4] != PKT_MAGIC:
        raise ValueError("Invalid packet magic")
    length = struct.unpack("!I", header[4:8])[0]
    if length > MAX_PACKET:
        raise ValueError(f"Packet too large: {length}")
    return _recv_exact(s, length)

def recv_next(s: socket.socket):
    """
    Bloqueante, pero si el server hizo shutdown(SHUT_WR) nos da EOF (b'') y lanzamos ConnectionError.
    Soporta ACK sin framing.
    """
    peek = s.recv(4, socket.MSG_PEEK)
    if not peek:
        raise ConnectionError("Socket closed")  # EOF
    if peek.startswith(b'ACK'):
        _ = s.recv(3)
        return ('ACK', None)
    payload = recv_packet(s)
    return ('PKT', payload)

# =========================
#  HELPERS DE PROTOCOLO
# =========================
def frame_texto(txt: str) -> bytes:
    app = capa_aplicacion("texto", txt)
    trn = capa_transporte(app)
    red = capa_red(trn)
    return capa_enlace(red)

def frame_archivo(nombre: str, latin1_str: str) -> bytes:
    app = capa_aplicacion("archivo", latin1_str, nombre)
    trn = capa_transporte(app)
    red = capa_red(trn)
    return capa_enlace(red)

# =========================
#  UTILIDAD
# =========================
def pedir_ip_y_puerto():
    global server_ip, server_port
    if len(sys.argv) >= 2:
        valor = sys.argv[1].strip()
    else:
        valor = input("IP del servidor (ej: 192.168.101.15 o 192.168.101.15:55000): ").strip()
    if ":" in valor:
        ip, p = valor.split(":", 1)
        ip = ip.strip()
        try:
            puerto = int(p.strip())
        except:
            print("[CLIENTE] Puerto inválido, usando 55000…")
            puerto = DEFAULT_PORT
    else:
        ip = valor
        puerto = DEFAULT_PORT

    def valida_ipv4(cadena):
        partes = cadena.split(".")
        if len(partes) != 4:
            return False
        try:
            return all(0 <= int(x) <= 255 for x in partes)
        except:
            return False

    if not valida_ipv4(ip):
        print(f"[CLIENTE] IP inválida: {ip}. Ejemplo válido: 192.168.101.15")
        sys.exit(1)

    server_ip, server_port = ip, puerto

def cerrar_conexion(motivo=""):
    global sock
    with sock_lock:
        s = sock
        sock = None
    if s:
        try: s.shutdown(socket.SHUT_RDWR)
        except: pass
        try: s.close()
        except: pass
    if motivo:
        print(f"\n[CLIENTE] Conexión cerrada: {motivo}")

def conectar_handshake():
    """Intento de conexión + handshake; retorna socket o lanza excepción."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(6)
    s.connect((server_ip, server_port))
    # __HELLO__/ACK usando framing
    send_packet(s, frame_texto("__HELLO__"))
    s.settimeout(5)
    typ, _ = recv_next(s)
    if typ != 'ACK':
        s.close()
        raise ConnectionError("Handshake sin ACK")
    s.settimeout(None)
    return s

# =========================
#  RX y Watchdog
# =========================
def hilo_receptor():
    """Recibe todo; si el servidor se detiene o envía __SERVER_DOWN__, el cliente se cierra y termina."""
    global running, last_ack_ts
    with sock_lock:
        s = sock
    try:
        while True:
            with alive_lock:
                if not running:
                    break
            typ, payload = recv_next(s)
            if typ == 'ACK':
                # marca último ACK (para watchdog)
                last_ack_ts = time.time()
                continue
            # paquete de aplicación
            try:
                paquete = desencapsular(payload)
                data = paquete["payload"]["data"]
                t = data.get("tipo")
                if t == "texto":
                    contenido = data.get("contenido", "")
                    if contenido == "__SERVER_DOWN__":
                        print("\n[CHAT] (Servidor): apagando…")
                        # → Cierre inmediato del cliente al detenerse el servidor
                        cerrar_conexion("servidor detenido remotamente")
                        with alive_lock:
                            running = False
                        os._exit(0)
                    if contenido != "__PING__":
                        print(f"\n[CHAT] {contenido}")
                elif t == "archivo":
                    nombre = data.get("nombre", "archivo.bin")
                    contenido = data.get("contenido", "")
                    b = contenido.encode("latin1")
                    out = f"recibido_{int(time.time())}_{nombre}"
                    with open(out, "wb") as f:
                        f.write(b)
                    print(f"\n[CHAT] Archivo recibido: {nombre} → guardado como {out}")
                else:
                    print(f"\n[CHAT] Paquete tipo={t}")
            except Exception as e:
                print(f"\n[CLIENTE] Error al desencapsular: {e}")
            time.sleep(0.02)
    except ConnectionError:
        # EOF por shutdown(SHUT_WR) del servidor o cierre
        pass
    except Exception as e:
        print(f"[CLIENTE] RX error: {e}")
    finally:
        # Cierre y FIN DEL PROCESO para que no “parezca conectado”
        cerrar_conexion("servidor detenido")
        with alive_lock:
            running = False
        os._exit(0)

def watchdog():
    """Envía PING y espera ACK. Si no hay ACK a tiempo, corta y sale."""
    global running, last_ack_ts
    while True:
        with alive_lock:
            if not running:
                return
        t0 = time.time()
        try:
            with sock_lock:
                s = sock
            if s is None:
                return
            # manda ping con el mismo framing
            send_packet(s, frame_texto("__PING__"))
        except Exception:
            cerrar_conexion("HB envío falló")
            with alive_lock:
                running = False
            os._exit(0)

        # espera ACK (hilo RX marcará last_ack_ts)
        ok = False
        while time.time() - t0 < HB_TIMEOUT:
            time.sleep(0.1)
            if last_ack_ts >= t0:
                ok = True
                break

        if not ok:
            cerrar_conexion("HB timeout (sin ACK)")
            with alive_lock:
                running = False
            os._exit(0)

        time.sleep(HB_INTERVAL)

# =========================
#  ENVIAR
# =========================
def enviar_texto():
    with sock_lock:
        s = sock
    if s is None:
        print("[CLIENTE] No conectado.")
        return
    linea = get_user_line("Escribe tu mensaje: ")
    if linea is None:
        return
    try:
        send_packet(s, frame_texto(linea))
        print("[CLIENTE] (yo) → enviado")
    except Exception as e:
        print(f"[CLIENTE] Error al enviar: {e}")

def enviar_archivo():
    with sock_lock:
        s = sock
    if s is None:
        print("[CLIENTE] No conectado.")
        return
    ruta = get_user_line("Ruta del archivo a enviar: ")
    if ruta is None:
        return
    ruta = ruta.strip()
    if not os.path.isfile(ruta):
        print("[CLIENTE] Archivo no encontrado.")
        return
    nombre = os.path.basename(ruta)
    with open(ruta, "rb") as f:
        contenido = f.read()
    latin1_str = contenido.decode("latin1")
    try:
        send_packet(s, frame_archivo(nombre, latin1_str))
        print(f"[CLIENTE] (yo) archivo '{nombre}' enviado")
    except Exception as e:
        print(f"[CLIENTE] Error al enviar archivo: {e}")

# =========================
#  MAIN
# =========================
def main():
    global running, sock
    pedir_ip_y_puerto()

    
    threading.Thread(target=_stdin_reader, daemon=True).start()

    try:
        s = conectar_handshake()
        with sock_lock:
            sock = s
        print("[CLIENTE] Conectado (handshake OK)")
    except Exception as e:
        print(f"[CLIENTE] No se pudo conectar a {server_ip}:{server_port}: {e}")
        return

    with alive_lock:
        running = True

    threading.Thread(target=hilo_receptor, daemon=True).start()
    threading.Thread(target=watchdog, daemon=True).start()

    try:
        while True:
            with alive_lock:
                if not running:
                    break
            print("\n1. Enviar texto")
            print("2. Enviar archivo")
            print("3. Salir")
            opcion = get_user_line("Opción: ")
            if opcion is None:
                break
            opcion = opcion.strip()
            if opcion == "1":
                enviar_texto()
            elif opcion == "2":
                enviar_archivo()
            elif opcion == "3":
                break
            else:
                print("Opción inválida")
    finally:
        with alive_lock:
            running = False
        cerrar_conexion("salida del usuario")

if __name__ == "__main__":
    main()
