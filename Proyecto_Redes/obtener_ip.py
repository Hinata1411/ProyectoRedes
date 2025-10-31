import socket
import subprocess
import platform

def obtener_ip_local():
    """Obtiene la IP local de la computadora"""
    try:
        # Método 1: Conectar a una dirección externa
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except:
        return "127.0.0.1"

def obtener_ips_sistema():
    """Obtiene todas las IPs del sistema"""
    ips = []
    try:
        if platform.system() == "Windows":
            result = subprocess.run(['ipconfig'], capture_output=True, text=True)
            lines = result.stdout.split('\n')
            for line in lines:
                if 'IPv4' in line and '192.168.' in line:
                    ip = line.split(':')[-1].strip()
                    if ip and ip != '127.0.0.1':
                        ips.append(ip)
        else:
            result = subprocess.run(['hostname', '-I'], capture_output=True, text=True)
            ips = result.stdout.strip().split()
    except:
        pass
    return ips

def mostrar_informacion_red():
    """Muestra información completa de la red"""
    print("="*60)
    print("INFORMACION DE RED - PROTOCOLO DE COMUNICACION")
    print("="*60)
    
    # IP local
    ip_local = obtener_ip_local()
    print(f"IP Local (Recomendada): {ip_local}")
    
    # Todas las IPs
    ips_sistema = obtener_ips_sistema()
    if ips_sistema:
        print(f"Todas las IPs del sistema:")
        for i, ip in enumerate(ips_sistema, 1):
            print(f"  {i}. {ip}")
    
    print("="*60)
    print("INSTRUCCIONES PARA DOS COMPUTADORAS:")
    print("="*60)
    print("COMPUTADORA SERVIDOR (HOST):")
    print(f"  1. Ejecuta: python servidor_mejorado.py")
    print(f"  2. El servidor estará en: {ip_local}:5000")
    print("")
    print("COMPUTADORA CLIENTE:")
    print(f"  1. Ejecuta: python cliente_final.py")
    print(f"  2. O modifica cliente_final.py con IP: {ip_local}")
    print("="*60)
    
    return ip_local

if __name__ == "__main__":
    mostrar_informacion_red()
