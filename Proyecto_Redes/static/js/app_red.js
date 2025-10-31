// Variables globales
let transmisionesActivas = [];
let intervaloActualizacion;
let servidorConectado = false;

// Inicialización
document.addEventListener('DOMContentLoaded', function() {
    inicializarEventos();
    iniciarActualizacionAutomatica();
    cargarEstadoConexion();
});

// Event Listeners
function inicializarEventos() {
    const btnConectar = document.getElementById('conectar-servidor');
    const btnDesconectar = document.getElementById('desconectar-servidor');
    const btnIniciar = document.getElementById('iniciar-transmision');
    
    btnConectar.addEventListener('click', conectarServidor);
    btnDesconectar.addEventListener('click', desconectarServidor);
    btnIniciar.addEventListener('click', iniciarTransmision);
    
    const tipoTransmision = document.getElementById('tipo-transmision');
    tipoTransmision.addEventListener('change', actualizarInterfazTipo);
}

// Conectar al servidor
async function conectarServidor() {
    const ipServidor = document.getElementById('ip-servidor').value;
    const puertoServidor = document.getElementById('puerto-servidor').value;
    
    if (!ipServidor.trim()) {
        alert('Por favor ingresa la IP del servidor');
        return;
    }
    
    mostrarLoading(true);
    
    try {
        const response = await fetch('/api/conectar', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({
                ip_servidor: ipServidor,
                puerto: parseInt(puertoServidor)
            })
        });
        
        const data = await response.json();
        
        if (data.status === 'conectado') {
            servidorConectado = true;
            actualizarEstadoConexion(true, ipServidor, puertoServidor);
            console.log('Conectado al servidor:', ipServidor);
        } else {
            alert('Error al conectar: ' + data.mensaje);
        }
    } catch (error) {
        console.error('Error:', error);
        alert('Error al conectar al servidor');
    } finally {
        mostrarLoading(false);
    }
}

// Desconectar del servidor
async function desconectarServidor() {
    try {
        const response = await fetch('/api/desconectar', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            }
        });
        
        const data = await response.json();
        
        if (data.status === 'desconectado') {
            servidorConectado = false;
            actualizarEstadoConexion(false);
            console.log('Desconectado del servidor');
        }
    } catch (error) {
        console.error('Error:', error);
    }
}

// Actualizar estado de conexión
function actualizarEstadoConexion(conectado, ip = null, puerto = null) {
    const btnConectar = document.getElementById('conectar-servidor');
    const btnDesconectar = document.getElementById('desconectar-servidor');
    const btnIniciar = document.getElementById('iniciar-transmision');
    const statusConexion = document.getElementById('conexion-status');
    const servidorEstado = document.getElementById('servidor-estado');
    
    if (conectado) {
        btnConectar.disabled = true;
        btnDesconectar.disabled = false;
        btnIniciar.disabled = false;
        
        statusConexion.innerHTML = `
            <span class="status-indicator conectado"></span>
            <span>Conectado a ${ip}:${puerto}</span>
        `;
        
        servidorEstado.textContent = 'Conectado';
    } else {
        btnConectar.disabled = false;
        btnDesconectar.disabled = true;
        btnIniciar.disabled = true;
        
        statusConexion.innerHTML = `
            <span class="status-indicator desconectado"></span>
            <span>Desconectado del servidor</span>
        `;
        
        servidorEstado.textContent = 'Desconectado';
    }
}

// Función principal para iniciar transmisión
async function iniciarTransmision() {
    if (!servidorConectado) {
        alert('Debes conectarte al servidor primero');
        return;
    }
    
    const tipo = document.getElementById('tipo-transmision').value;
    const contenido = document.getElementById('contenido').value;
    const origen = document.getElementById('origen').value;
    const destino = document.getElementById('destino').value;
    const ipServidor = document.getElementById('ip-servidor').value;
    
    if (!contenido.trim()) {
        alert('Por favor ingresa contenido para transmitir');
        return;
    }
    
    mostrarLoading(true);
    
    try {
        const response = await fetch('/api/transmision', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({
                tipo: tipo,
                contenido: contenido,
                origen: origen,
                destino: destino,
                servidor_ip: ipServidor
            })
        });
        
        if (response.ok) {
            console.log('Transmisión iniciada');
            setTimeout(() => {
                mostrarLoading(false);
                actualizarTransmisiones();
            }, 2000);
        } else {
            throw new Error('Error al iniciar transmisión');
        }
    } catch (error) {
        console.error('Error:', error);
        alert('Error al iniciar la transmisión');
        mostrarLoading(false);
    }
}

// Actualizar interfaz según tipo de transmisión
function actualizarInterfazTipo() {
    const tipo = document.getElementById('tipo-transmision').value;
    const contenido = document.getElementById('contenido');
    
    switch(tipo) {
        case 'texto':
            contenido.placeholder = 'Ingresa el texto a transmitir...';
            break;
        case 'archivo':
            contenido.placeholder = 'Ruta del archivo a transmitir...';
            break;
        case 'imagen':
            contenido.placeholder = 'Ruta de la imagen a transmitir...';
            break;
        case 'video':
            contenido.placeholder = 'Ruta del video a transmitir...';
            break;
    }
}

// Simular proceso de capas
function simularProcesoCapas(transmision) {
    const capas = [
        { id: 'capa-aplicacion', nombre: 'Capa de Aplicación' },
        { id: 'capa-transporte', nombre: 'Capa de Transporte' },
        { id: 'capa-red', nombre: 'Capa de Red' },
        { id: 'capa-enlace', name: 'Capa de Enlace' }
    ];
    
    capas.forEach((capa, index) => {
        setTimeout(() => {
            activarCapa(capa.id, transmision);
        }, index * 1000);
    });
}

// Activar capa visualmente
function activarCapa(capaId, transmision) {
    const capa = document.getElementById(capaId);
    const detalles = document.getElementById(`detalles-${capaId.split('-')[1]}`);
    
    // Remover clases anteriores
    capa.classList.remove('active', 'processing', 'completed');
    
    // Agregar clase de procesamiento
    capa.classList.add('processing');
    
    // Actualizar detalles
    if (transmision && transmision.capas) {
        const capaData = transmision.capas.find(c => c.nombre.includes(capaId.split('-')[1]));
        if (capaData) {
            detalles.innerHTML = `
                <div class="status processing">Procesando...</div>
                <div class="capa-info">
                    <strong>Datos:</strong> ${JSON.stringify(capaData.datos, null, 2)}
                </div>
            `;
        }
    }
    
    // Simular completado después de 1 segundo
    setTimeout(() => {
        capa.classList.remove('processing');
        capa.classList.add('completed');
        detalles.innerHTML = `
            <div class="status completed">Completado</div>
        `;
    }, 1000);
}

// Actualizar transmisiones
async function actualizarTransmisiones() {
    try {
        const response = await fetch('/api/transmisiones');
        const transmisiones = await response.json();
        
        transmisionesActivas = transmisiones;
        actualizarHistorial(transmisiones);
        actualizarContadorTransmisiones(transmisiones.length);
        
        // Actualizar capas si hay transmisiones activas
        if (transmisiones.length > 0) {
            const ultimaTransmision = transmisiones[transmisiones.length - 1];
            if (ultimaTransmision.estado !== 'completada') {
                simularProcesoCapas(ultimaTransmision);
            }
        }
    } catch (error) {
        console.error('Error al actualizar transmisiones:', error);
    }
}

// Actualizar historial de transmisiones
function actualizarHistorial(transmisiones) {
    const container = document.getElementById('transmisiones-container');
    
    if (transmisiones.length === 0) {
        container.innerHTML = `
            <div class="no-transmisiones">
                <i class="fas fa-inbox"></i>
                <p>No hay transmisiones registradas</p>
            </div>
        `;
        return;
    }
    
    container.innerHTML = transmisiones.map(transmision => `
        <div class="transmision-item ${transmision.estado}">
            <div class="transmision-header">
                <div class="transmision-id">Transmisión #${transmision.id}</div>
                <div class="transmision-estado ${transmision.estado}">${transmision.estado}</div>
            </div>
            <div class="transmision-details">
                <div class="transmision-detail">
                    <strong>Tipo:</strong> ${transmision.tipo}
                </div>
                <div class="transmision-detail">
                    <strong>Origen:</strong> ${transmision.origen}
                </div>
                <div class="transmision-detail">
                    <strong>Destino:</strong> ${transmision.destino}
                </div>
                <div class="transmision-detail">
                    <strong>Servidor:</strong> ${transmision.servidor_ip}
                </div>
                <div class="transmision-detail">
                    <strong>Contenido:</strong> ${transmision.contenido}
                </div>
            </div>
            ${transmision.capas && transmision.capas.length > 0 ? `
                <div class="capas-proceso">
                    <strong>Proceso de Capas:</strong>
                    <div class="capas-lista">
                        ${transmision.capas.map(capa => `
                            <div class="capa-proceso">
                                <strong>${capa.nombre}:</strong> ${JSON.stringify(capa.datos)}
                            </div>
                        `).join('')}
                    </div>
                </div>
            ` : ''}
        </div>
    `).join('');
}

// Actualizar contador de transmisiones
function actualizarContadorTransmisiones(count) {
    document.getElementById('transmisiones-count').textContent = count;
}

// Cargar estado de conexión
async function cargarEstadoConexion() {
    try {
        const response = await fetch('/api/estado');
        const estado = await response.json();
        
        servidorConectado = estado.conectado;
        actualizarEstadoConexion(estado.conectado, estado.ip_servidor, estado.puerto);
    } catch (error) {
        console.error('Error al cargar estado de conexión:', error);
    }
}

// Iniciar actualización automática
function iniciarActualizacionAutomatica() {
    intervaloActualizacion = setInterval(() => {
        actualizarTransmisiones();
        cargarEstadoConexion();
    }, 2000);
}

// Mostrar/ocultar loading
function mostrarLoading(mostrar) {
    const overlay = document.getElementById('loading-overlay');
    if (mostrar) {
        overlay.classList.add('active');
    } else {
        overlay.classList.remove('active');
    }
}

// Limpiar capas
function limpiarCapas() {
    const capas = ['capa-aplicacion', 'capa-transporte', 'capa-red', 'capa-enlace'];
    capas.forEach(capaId => {
        const capa = document.getElementById(capaId);
        const detalles = document.getElementById(`detalles-${capaId.split('-')[1]}`);
        
        capa.classList.remove('active', 'processing', 'completed');
        detalles.innerHTML = '<span class="status">Esperando...</span>';
    });
}

// Función para simular diferentes tipos de transmisión
function simularTipoTransmision(tipo) {
    const ejemplos = {
        'texto': 'Hola, este es un mensaje de prueba',
        'archivo': '/ruta/ejemplo/documento.pdf',
        'imagen': '/ruta/ejemplo/imagen.jpg',
        'video': '/ruta/ejemplo/video.mp4'
    };
    
    document.getElementById('contenido').value = ejemplos[tipo] || '';
}

// Función para mostrar información del protocolo
async function mostrarInfoProtocolo() {
    try {
        const response = await fetch('/api/protocolo/info');
        const info = await response.json();
        
        console.log('Información del protocolo:', info);
    } catch (error) {
        console.error('Error al cargar información del protocolo:', error);
    }
}

// Event listeners adicionales
document.addEventListener('DOMContentLoaded', function() {
    // Cargar información del protocolo al inicio
    mostrarInfoProtocolo();
    
    // Agregar ejemplos según el tipo seleccionado
    const tipoSelect = document.getElementById('tipo-transmision');
    tipoSelect.addEventListener('change', function() {
        simularTipoTransmision(this.value);
    });
});
