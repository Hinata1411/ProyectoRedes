
"""
Script de inicio para la interfaz web del protocolo de comunicacion
"""

import socket
import subprocess
import sys
import os
import time
from pathlib import Path

def obtener_ip_local():
    """Obtiene la IP local del servidor"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except:
        return "127.0.0.1"

def verificar_dependencias():
    """Verifica que las dependencias estén instaladas"""
    try:
        import flask
        print("✓ Flask instalado correctamente")
        return True
    except ImportError:
        print("✗ Flask no está instalado")
        print("Ejecuta: pip install -r requirements.txt")
        return False

def mostrar_informacion():
    """Muestra información del sistema"""
    ip_local = obtener_ip_local()
    
    print("\n" + "="*70)
    print("🌐 INTERFAZ WEB - PROTOCOLO DE COMUNICACION")
    print("="*70)
    print("📊 SERVICIOS DISPONIBLES:")
    print(f"   • Interfaz Web Local: http://localhost:5001")
    print(f"   • Interfaz Web Red: http://{ip_local}:5001")
    print("="*70)
    print("🎯 FUNCIONALIDADES:")
    print("   • Conectar a servidores remotos")
    print("   • Simular transmisiones con modelo de capas")
    print("   • Tipos de transmisión: Unicast, Broadcast, Multicast")
    print("   • Interfaz moderna y responsive")
    print("="*70)
    print("📋 INSTRUCCIONES DE USO:")
    print("   1. INTERFAZ WEB:")
    print(f"      - Local: http://localhost:5001")
    print(f"      - Red: http://{ip_local}:5001")
    print("   2. CONFIGURACION:")
    print("      - Ingresa la IP del servidor en la interfaz")
    print("      - Haz clic en 'Conectar'")
    print("      - Configura y envía transmisiones")
    print("="*70)
    print("⚠️  Para detener: Ctrl+C")
    print("="*70)

def iniciar_servidor_web():
    """Inicia el servidor web Flask"""
    print("🌐 Iniciando servidor web...")
    try:
        from ProyectoRedes_I.Proyecto_Redes.app import app
        app.run(debug=False, host='0.0.0.0', port=5001, use_reloader=False)
    except Exception as e:
        print(f"Error al iniciar servidor web: {e}")

def main():
    """Función principal"""
    mostrar_informacion()
    
    # Verificar dependencias
    if not verificar_dependencias():
        input("Presiona Enter para salir...")
        sys.exit(1)
    
    # Cambiar al directorio del script
    script_dir = Path(__file__).parent
    os.chdir(script_dir)
    
    try:
        # Iniciar servidor web
        print("\n🚀 Iniciando servicios...")
        iniciar_servidor_web()
        
    except KeyboardInterrupt:
        print("\n🛑 Deteniendo servicios...")
        print("👋 ¡Hasta luego!")
        sys.exit(0)
    except Exception as e:
        print(f"❌ Error: {e}")
        input("Presiona Enter para salir...")
        sys.exit(1)

if __name__ == "__main__":
    main()
