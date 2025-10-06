import csv
import io
import zipfile
from flask import Flask, request, send_file, render_template_string, redirect, url_for

# =========================================================================
# 1. LÓGICA DEL NEGOCIO (Adaptada para usar cadenas de texto en memoria)
# =========================================================================

# --- CONFIGURACIÓN DE ARCHIVOS ---
DELIMITADOR = ';' 
ENCODING = 'latin-1' 
REGISTRO_TIPO_A_BUSCAR = "03" 

# POSICIONES y Constantes
COL_CODIGO_EMPLEADOR_ALIAS = 0 
COL_ALIAS = 2 

POS_START = 13 
POS_END = 23 
CODIGO_LENGTH = 10 

# Nombres para el ZIP de salida (deben ser únicos)
ARCHIVOS_SALIDA = {
    "COMPLETO": "LSD_COMPLETO_FINAL.txt",
    "COINCIDENTES": "LSD_03_COINCIDENTES_MODIFICADO.txt",
    "NO_COINCIDENTES": "LSD_03_NO_COINCIDENTES_ORIGINAL.txt",
    "CODIGOS_NO_USADOS": "Codigos_De_Mapeo_NO_ENCONTRADOS_LSD.txt",
}

def limpiar_clave(texto):
    """Limpia la cadena de texto de espacios, saltos de línea y caracteres invisibles."""
    if texto is None:
        return ""
    return texto.strip().replace('\x00', '').upper()


def procesar_archivos_de_texto(alias_content, conceptos_content):
    """
    Ejecuta toda la lógica de los 3 pasos usando el contenido de los archivos 
    como cadenas de texto (strings) y retorna los 4 archivos de salida.
    """
    
    # Variables de almacenamiento (locales a esta función)
    mapeo_alias = {}
    mapeo_filas_originales = {} 
    codigos_utilizados = set()
    
    # Búferes de salida (cadenas de texto para los 4 archivos de reporte)
    registros_completo_out = ""
    registros_coincidentes_out = ""
    registros_no_coincidentes_out = ""
    codigos_no_usados_out = ""

    # ----------------------------------------------------
    # 1. PASO: Crear el Mapeo de Alias (Leyendo alias_content)
    # ----------------------------------------------------
    try:
        alias_stream = io.StringIO(alias_content) 
        reader = csv.reader(alias_stream, delimiter=DELIMITADOR)
        
        for fila in reader:
            linea_original_alias = DELIMITADOR.join(fila) + '\n'
            
            if len(fila) > COL_ALIAS:
                codigo_empleador_limpio = limpiar_clave(fila[COL_CODIGO_EMPLEADOR_ALIAS])
                alias = fila[COL_ALIAS].strip()
                
                if codigo_empleador_limpio:
                    mapeo_alias[codigo_empleador_limpio] = alias
                    mapeo_filas_originales[codigo_empleador_limpio] = linea_original_alias
    except Exception as e:
        raise Exception(f"Error en Paso 1 (Mapeo de Alias): {e}")

    # ----------------------------------------------------
    # 2. PASO: Procesar y Generar Archivos de Salida (Leyendo conceptos_content)
    # ----------------------------------------------------
    try:
        # splitlines(True) mantiene los saltos de línea originales
        for linea_original in conceptos_content.splitlines(True):
            
            if linea_original.startswith(REGISTRO_TIPO_A_BUSCAR):
                # --- A. LÍNEA TIPO '03' (Requiere SUSTITUCIÓN) ---
                
                if len(linea_original) >= POS_END:
                    codigo_empleador_raw = linea_original[POS_START:POS_END]
                    codigo_empleador_limpio = limpiar_clave(codigo_empleador_raw)

                    if codigo_empleador_limpio in mapeo_alias:
                        # 1. Coincidente: Generar línea modificada
                        codigos_utilizados.add(codigo_empleador_limpio)
                        nuevo_alias = mapeo_alias[codigo_empleador_limpio]
                        alias_formateado = nuevo_alias.ljust(CODIGO_LENGTH)
                        
                        linea_modificada = (
                            linea_original[:POS_START] +
                            alias_formateado +
                            linea_original[POS_END:]
                        )
                        
                        # Escribir en los 3 búferes relevantes
                        registros_coincidentes_out += linea_modificada 
                        registros_completo_out += linea_modificada 
                    
                    else:
                        # 2. No Coincidente: Copiar línea original
                        registros_no_coincidentes_out += linea_original 
                        registros_completo_out += linea_original 
                
                else:
                    # Línea '03' pero muy corta, se copia al archivo completo por seguridad
                    registros_completo_out += linea_original
            
            else:
                # --- B. LÍNEA DE OTRO TIPO (ej: '01', '02', etc.) ---
                # Se copia la línea original EXACTAMENTE igual al archivo final
                registros_completo_out += linea_original 
                    
    except Exception as e:
        raise Exception(f"Error en Paso 2 (Procesamiento LSD): {e}")

    # ----------------------------------------------------
    # 3. PASO: Generar el Reporte de Códigos de Mapeo NO utilizados
    # ----------------------------------------------------
    try:
        codigos_no_encontrados = set(mapeo_alias.keys()) - codigos_utilizados
        
        for codigo_no_usado in sorted(list(codigos_no_encontrados)):
            codigos_no_usados_out += mapeo_filas_originales[codigo_no_usado]
            
    except Exception as e:
        raise Exception(f"Error en Paso 3 (Reporte NO usados): {e}")

    # Retornamos los 4 resultados finales en el diccionario
    return {
        ARCHIVOS_SALIDA["COMPLETO"]: registros_completo_out,
        ARCHIVOS_SALIDA["COINCIDENTES"]: registros_coincidentes_out,
        ARCHIVOS_SALIDA["NO_COINCIDENTES"]: registros_no_coincidentes_out,
        ARCHIVOS_SALIDA["CODIGOS_NO_USADOS"]: codigos_no_usados_out,
    }


# =========================================================================
# 2. APLICACIÓN FLASK (Rutas y Lógica Web)
# =========================================================================

app = Flask(__name__)

# Plantilla HTML para el formulario
HTML_FORM = """
<!doctype html>
<html>
<head>
    <title>Procesador LSD</title>
    <style>
        body { font-family: sans-serif; margin: 20px; }
        h1 { color: #333; }
        .error { color: red; font-weight: bold; margin-bottom: 20px; }
    </style>
</head>
<body>
    <h1>Herramienta de Mapeo Libro de Sueldos Digital</h1>
    {% if error %}
        <p class="error">Error: {{ error }}</p>
    {% endif %}
    <p>Sube ambos archivos para procesar y modificar los registros de tipo '03'.</p>
    
    <form method=post enctype=multipart/form-data action="/process">
        <p>1. Archivo de Alias (RelacionONVIO.txt): <input type=file name=alias_file required></p>
        <p>2. Archivo LSD (LibroDeSueldosDigital.txt): <input type=file name=conceptos_file required></p>
        <p><input type=submit value=Procesar Archivos></p>
    </form>
    <hr>
    <p>La herramienta generará un archivo ZIP con los 4 reportes en tu carpeta de Descargas.</p>
</body>
</html>
"""

@app.route('/', methods=['GET'])
def index():
    """Muestra el formulario inicial, incluyendo mensajes de error si hay."""
    error_message = request.args.get('error', None)
    return render_template_string(HTML_FORM, error=error_message)

@app.route('/process', methods=['POST'])
def process():
    # 1. Obtener los archivos subidos
    alias_file = request.files.get('alias_file')
    conceptos_file = request.files.get('conceptos_file')

    if not alias_file or not conceptos_file:
        return redirect(url_for('index', error="Debe subir ambos archivos (Alias y LSD)."))

    # 2. Leer y decodificar el contenido de los archivos
    try:
        alias_content = alias_file.read().decode(ENCODING)
        conceptos_content = conceptos_file.read().decode(ENCODING)
    except UnicodeDecodeError:
        return redirect(url_for('index', error="Error de codificación. Asegúrese de que los archivos sean 'latin-1'."))
    except Exception as e:
        return redirect(url_for('index', error=f"Error al leer los archivos: {e}"))

    # 3. Llamar a la lógica de procesamiento
    try:
        archivos_salida = procesar_archivos_de_texto(alias_content, conceptos_content)
    except Exception as e:
        return redirect(url_for('index', error=f"Error durante el procesamiento de datos: {e}"))

    # 4. Crear un archivo ZIP en memoria (buffer)
    mem_zip = io.BytesIO()
    with zipfile.ZipFile(mem_zip, 'w', zipfile.ZIP_DEFLATED) as zf:
        for nombre, contenido in archivos_salida.items():
            zf.writestr(nombre, contenido.encode(ENCODING))
    
    mem_zip.seek(0)

    # 5. Forzar la descarga del ZIP
    return send_file(
        mem_zip,
        mimetype='application/zip',
        as_attachment=True,
        download_name='Reportes_LSD_Procesados.zip'
    )

# =========================================================================
# 3. EJECUCIÓN DEL SERVIDOR
# =========================================================================

if __name__ == '__main__':
    app.run(debug=True)
