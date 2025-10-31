// Variables globales
let transmisionesActivas = [];
let intervaloActualizacion;

// Inicialización
document.addEventListener('DOMContentLoaded', function() {
    inicializarEventos();
    iniciarActualizacionAutomatica();
    cargarEstadoServidor();
});

// Event Listeners
function inicializarEventos() {
    const btnIniciar = document.getElementById('iniciar-transmision');
    btnIniciar.addEventListener('click', iniciarTransmision);
    
    const tipoTransmision = document.getElementById('tipo-transmision');
    tipoTransmision.addEventListener('change', actualizarInterfazTipo);
}

// Función principal para iniciar transmisión
async function iniciarTransmision() {
    const tipo = document.getElementById('tipo-transmision').value;
    const contenido = document.getElementById('contenido').value;
    const origen = document.getElementById('origen').value;
    const destino = document.getElementById('destino').value;
    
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
                destino: destino
            })
        });
        
        if (response.ok) {
            console.log('Transmisión iniciada');
            // La simulación se ejecutará en el servidor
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

// Cargar estado del servidor
async function cargarEstadoServidor() {
    try {
        const response = await fetch('/api/servidor/estado');
        const estado = await response.json();
        
        document.getElementById('servidor-estado').textContent = estado.activo ? 'Conectado' : 'Desconectado';
        document.getElementById('clientes-count').textContent = estado.clientes_conectados;
        document.getElementById('transmisiones-count').textContent = estado.transmisiones_totales;
    } catch (error) {
        console.error('Error al cargar estado del servidor:', error);
    }
}

// Iniciar actualización automática
function iniciarActualizacionAutomatica() {
    intervaloActualizacion = setInterval(() => {
        actualizarTransmisiones();
        cargarEstadoServidor();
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
        // Aquí podrías mostrar un modal con la información
    } catch (error) {
        console.error('Error al cargar información del protocolo:', error);
    }
}

// Función para resetear la interfaz
function resetearInterfaz() {
    limpiarCapas();
    document.getElementById('contenido').value = '';
    document.getElementById('tipo-transmision').value = 'texto';
    document.getElementById('origen').value = '192.168.0.10';
    document.getElementById('destino').value = '192.168.0.20';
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

// Función para exportar datos de transmisiones
function exportarTransmisiones() {
    const datos = {
        transmisiones: transmisionesActivas,
        timestamp: new Date().toISOString(),
        total: transmisionesActivas.length
    };
    
    const blob = new Blob([JSON.stringify(datos, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `transmisiones_${new Date().toISOString().split('T')[0]}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
}

// Función para limpiar historial
function limpiarHistorial() {
    if (confirm('¿Estás seguro de que quieres limpiar el historial de transmisiones?')) {
        // Aquí podrías hacer una llamada al servidor para limpiar el historial
        console.log('Limpiando historial...');
    }
}
