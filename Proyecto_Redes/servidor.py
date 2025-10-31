import socket
import threading
import json
from protocolo import desencapsular

HOST = "0.0.0.0"   
PORT = 55000         


clientes = []        
lock = threading.Lock() 

def manejar_cliente(conn, addr):
    print(f"[+] Conectado con {addr}")

   
    with lock:
        clientes.append(conn)

    try:
    
        conn.settimeout(300)

        while True:
            try:
                datos = conn.recv(4096)
                if not datos:
                    print(f"[i] {addr} cerró la conexión.")
                    break

              
                paquete = desencapsular(datos)

                print("\n=== Paquete recibido ===")
                print(json.dumps(paquete, indent=4, ensure_ascii=False))

                # Extraer contenido
                payload = paquete["payload"]["data"]
                if payload["tipo"] == "texto":
                    print(f"[SERVIDOR] Mensaje recibido: {payload['contenido']}")
                elif payload["tipo"] == "archivo":
                    nombre = payload["nombre"]
                    contenido = bytes(payload["contenido"], "latin1")
                    with open(f"recibido_{nombre}", "wb") as f:
                        f.write(contenido)
                    print(f"[SERVIDOR] Archivo guardado como recibido_{nombre}")

            
                try:
                    conn.sendall(b"ACK")
                except Exception as e:
                    print(f"[WARN] No se pudo enviar ACK a {addr}: {e}")

             
                with lock:
                    muertos = []
                    for cliente in clientes:
                        if cliente is conn:
                            continue
                        try:
                            cliente.sendall(datos)
                        except Exception as e:
                            print(f"[WARN] Cliente desconectado al reenviar: {e}")
                            muertos.append(cliente)
                    for m in muertos:
                        if m in clientes:
                            clientes.remove(m)

            except socket.timeout:
                print(f"[i] Timeout de inactividad con {addr}. Cerrando.")
                break

    except Exception as e:
        print("[ERROR] Hilo cliente:", e)
    finally:
        with lock:
            if conn in clientes:
                clientes.remove(conn)
        try:
            conn.close()
        except:
            pass
        print(f"[i] Conexión con {addr} cerrada.")

def iniciar_servidor():
    servidor = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    servidor.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    servidor.bind((HOST, PORT))
    servidor.listen(50)
    print(f"[SERVIDOR] Escuchando en {HOST}:{PORT}")

    try:
        while True:
            conn, addr = servidor.accept()
            hilo = threading.Thread(target=manejar_cliente, args=(conn, addr), daemon=True)
            hilo.start()
    except KeyboardInterrupt:
        print("\n[!] Detenido por teclado.")
    except Exception as e:
        print("[ERROR] Bucle aceptar conexiones:", e)
    finally:
        with lock:
            for c in clientes:
                try:
                    c.close()
                except:
                    pass
            clientes.clear()
        try:
            servidor.close()
        except:
            pass
        print("[i] Servidor cerrado.")

if __name__ == "__main__":
    iniciar_servidor()
