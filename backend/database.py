import os
import secrets
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

RUTA_BASE = Path(os.environ.get("RONDA_DB", Path(__file__).resolve().parent / "ronda.db"))

ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    nombre        TEXT NOT NULL,
    password_hash TEXT,
    password_pendiente TEXT,
    zona          TEXT,
    telefono      TEXT,
    creado_en     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS codigos_otp (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    email     TEXT NOT NULL,
    codigo    TEXT NOT NULL,
    expira_en TEXT NOT NULL,
    usado     INTEGER NOT NULL DEFAULT 0,
    creado_en TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS indice_otp_email ON codigos_otp (email);

CREATE TABLE IF NOT EXISTS publicaciones (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo             TEXT NOT NULL,
    descripcion        TEXT NOT NULL,
    precio             REAL NOT NULL,
    categoria          TEXT NOT NULL,
    estado_articulo    TEXT NOT NULL,
    zona               TEXT NOT NULL,
    estado_publicacion TEXT NOT NULL DEFAULT 'ACTIVA',
    vendedor_id        TEXT NOT NULL,
    texto_busqueda     TEXT NOT NULL,
    fecha_publicacion  INTEGER NOT NULL,
    direccion_entrega  TEXT
);

CREATE TABLE IF NOT EXISTS ofertas (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    publicacion_id INTEGER NOT NULL,
    comprador_id   INTEGER NOT NULL,
    vendedor_id    TEXT NOT NULL,
    precio         REAL NOT NULL,
    mensaje        TEXT,
    estado         TEXT NOT NULL DEFAULT 'PENDIENTE',
    turno          TEXT NOT NULL DEFAULT 'VENDEDOR',
    fecha_creacion INTEGER NOT NULL,
    vence_en       INTEGER NOT NULL,
    fecha_entrega  INTEGER,
    codigo_entrega TEXT
);

CREATE TABLE IF NOT EXISTS calificaciones (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    oferta_id     INTEGER NOT NULL,
    autor_id      INTEGER NOT NULL,
    calificado_id INTEGER NOT NULL,
    estrellas     INTEGER NOT NULL CHECK (estrellas BETWEEN 1 AND 5),
    comentario    TEXT,
    fecha         INTEGER NOT NULL,
    UNIQUE (oferta_id, autor_id)
);

CREATE TABLE IF NOT EXISTS favoritos (
    usuario_id     INTEGER NOT NULL,
    publicacion_id INTEGER NOT NULL,
    precio_visto   REAL NOT NULL,
    PRIMARY KEY (usuario_id, publicacion_id)
);

CREATE TABLE IF NOT EXISTS busquedas (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id     INTEGER NOT NULL,
    nombre         TEXT NOT NULL,
    filtro         TEXT NOT NULL,
    visto_hasta    INTEGER NOT NULL,
    fecha_guardado INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS fotos (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    publicacion_id INTEGER NOT NULL,
    archivo        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS preguntas (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    publicacion_id INTEGER NOT NULL,
    autor_id       INTEGER NOT NULL,
    texto          TEXT NOT NULL,
    creado_en      INTEGER NOT NULL,
    respuesta      TEXT,
    respuesta_en   INTEGER
);

CREATE INDEX IF NOT EXISTS indice_preguntas_publicacion ON preguntas (publicacion_id);

CREATE TABLE IF NOT EXISTS novedades (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id     TEXT NOT NULL,
    tipo           TEXT NOT NULL,
    titulo         TEXT NOT NULL,
    cuerpo         TEXT NOT NULL,
    publicacion_id INTEGER,
    oferta_id      INTEGER,
    rol            TEXT,
    creado_en      INTEGER NOT NULL,
    entregada      INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS indice_novedades_usuario ON novedades (usuario_id, entregada);
"""

ORDENES = {
    "RECIENTES": "fecha_publicacion DESC",
    "PRECIO_MENOR": "precio ASC",
    "PRECIO_MAYOR": "precio DESC",
}


def ahora():
    return datetime.now(timezone.utc)


def ahora_en_milisegundos():
    return int(ahora().timestamp() * 1000)


def a_texto(momento):
    return momento.isoformat()


def desde_texto(texto):
    return datetime.fromisoformat(texto)


def normalizar(texto):
    sin_tildes = unicodedata.normalize("NFD", texto or "")
    return "".join(c for c in sin_tildes if unicodedata.category(c) != "Mn").lower()


def conectar():
    conexion = sqlite3.connect(RUTA_BASE)
    conexion.row_factory = sqlite3.Row
    return conexion


def inicializar():
    RUTA_BASE.parent.mkdir(parents=True, exist_ok=True)
    with conectar() as conexion:
        conexion.executescript(ESQUEMA)
        # las bases creadas antes de sumar el telefono no tienen esa columna
        columnas = [fila["name"] for fila in conexion.execute("PRAGMA table_info(usuarios)")]
        if "telefono" not in columnas:
            conexion.execute("ALTER TABLE usuarios ADD COLUMN telefono TEXT")
        if "password_pendiente" not in columnas:
            conexion.execute("ALTER TABLE usuarios ADD COLUMN password_pendiente TEXT")
        columnas = [fila["name"] for fila in conexion.execute("PRAGMA table_info(publicaciones)")]
        if "direccion_entrega" not in columnas:
            conexion.execute("ALTER TABLE publicaciones ADD COLUMN direccion_entrega TEXT")
        columnas = [fila["name"] for fila in conexion.execute("PRAGMA table_info(ofertas)")]
        if "fecha_entrega" not in columnas:
            conexion.execute("ALTER TABLE ofertas ADD COLUMN fecha_entrega INTEGER")
        if "codigo_entrega" not in columnas:
            conexion.execute("ALTER TABLE ofertas ADD COLUMN codigo_entrega TEXT")
        # una venta aceptada sin entregar ya no figura como vendida: eso pasa al escanear el QR
        conexion.execute(
            "UPDATE publicaciones SET estado_publicacion = 'PENDIENTE_ENTREGA'"
            " WHERE estado_publicacion = 'VENDIDA' AND id IN ("
            "SELECT publicacion_id FROM ofertas"
            " WHERE estado = 'ACEPTADA' AND fecha_entrega IS NULL)"
        )
        columnas = [fila["name"] for fila in conexion.execute("PRAGMA table_info(preguntas)")]
        if "respuesta" not in columnas:
            conexion.execute("ALTER TABLE preguntas ADD COLUMN respuesta TEXT")
        if "respuesta_en" not in columnas:
            conexion.execute("ALTER TABLE preguntas ADD COLUMN respuesta_en INTEGER")
    completar_codigos_de_entrega()


def buscar_usuario_por_email(email):
    with conectar() as conexion:
        return conexion.execute(
            "SELECT * FROM usuarios WHERE email = ?", (email,)
        ).fetchone()


def buscar_usuario_por_id(usuario_id):
    with conectar() as conexion:
        return conexion.execute(
            "SELECT * FROM usuarios WHERE id = ?", (usuario_id,)
        ).fetchone()


def crear_usuario(email, nombre, password_hash=None, zona=None):
    with conectar() as conexion:
        cursor = conexion.execute(
            "INSERT INTO usuarios (email, nombre, password_hash, zona, creado_en)"
            " VALUES (?, ?, ?, ?, ?)",
            (email, nombre, password_hash, zona, a_texto(ahora())),
        )
        nuevo_id = cursor.lastrowid
    return buscar_usuario_por_id(nuevo_id)


def guardar_registro_pendiente(usuario_id, nombre, password_hash):
    with conectar() as conexion:
        conexion.execute(
            "UPDATE usuarios SET nombre = ?, password_pendiente = ? WHERE id = ?",
            (nombre, password_hash, usuario_id),
        )


def activar_password_pendiente(usuario_id):
    with conectar() as conexion:
        conexion.execute(
            "UPDATE usuarios SET password_hash = password_pendiente, password_pendiente = NULL"
            " WHERE id = ? AND password_pendiente IS NOT NULL",
            (usuario_id,),
        )


def invalidar_codigos(email):
    with conectar() as conexion:
        conexion.execute(
            "UPDATE codigos_otp SET usado = 1 WHERE email = ? AND usado = 0",
            (email,),
        )


def guardar_codigo(email, codigo, expira_en):
    with conectar() as conexion:
        conexion.execute(
            "INSERT INTO codigos_otp (email, codigo, expira_en, usado, creado_en)"
            " VALUES (?, ?, ?, 0, ?)",
            (email, codigo, a_texto(expira_en), a_texto(ahora())),
        )


def ultimo_codigo(email):
    with conectar() as conexion:
        return conexion.execute(
            "SELECT * FROM codigos_otp WHERE email = ? ORDER BY id DESC LIMIT 1",
            (email,),
        ).fetchone()


def marcar_codigo_usado(codigo_id):
    with conectar() as conexion:
        conexion.execute(
            "UPDATE codigos_otp SET usado = 1 WHERE id = ?", (codigo_id,)
        )


def contar_publicaciones():
    with conectar() as conexion:
        return conexion.execute("SELECT COUNT(*) FROM publicaciones").fetchone()[0]


def crear_publicacion(titulo, descripcion, precio, categoria, estado_articulo, zona,
                      vendedor_id, fecha_publicacion=None, direccion_entrega=None):
    if fecha_publicacion is None:
        fecha_publicacion = ahora_en_milisegundos()
    with conectar() as conexion:
        cursor = conexion.execute(
            "INSERT INTO publicaciones (titulo, descripcion, precio, categoria,"
            " estado_articulo, zona, vendedor_id, texto_busqueda, fecha_publicacion,"
            " direccion_entrega)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (titulo, descripcion, precio, categoria, estado_articulo, zona,
             str(vendedor_id), normalizar(titulo + " " + descripcion), fecha_publicacion,
             direccion_entrega),
        )
        return cursor.lastrowid


def completar_direccion(vendedor_id, direccion):
    with conectar() as conexion:
        conexion.execute(
            "UPDATE publicaciones SET direccion_entrega = ?"
            " WHERE vendedor_id = ? AND direccion_entrega IS NULL",
            (direccion, str(vendedor_id)),
        )


def buscar_publicacion(publicacion_id):
    with conectar() as conexion:
        return conexion.execute(
            "SELECT * FROM publicaciones WHERE id = ?", (publicacion_id,)
        ).fetchone()


def publicaciones_de(vendedor_id):
    with conectar() as conexion:
        return conexion.execute(
            "SELECT * FROM publicaciones WHERE vendedor_id = ? ORDER BY fecha_publicacion DESC",
            (str(vendedor_id),),
        ).fetchall()


def cambiar_estado_publicacion(publicacion_id, estado):
    with conectar() as conexion:
        cursor = conexion.execute(
            "UPDATE publicaciones SET estado_publicacion = ? WHERE id = ?",
            (estado, publicacion_id),
        )
        return cursor.rowcount > 0


def armar_condiciones(texto, categoria, estados, zonas, precio_min, precio_max,
                      vendedor_id=None, desde=None):
    condiciones = ["estado_publicacion = 'ACTIVA'"]
    valores = []
    if texto:
        condiciones.append("texto_busqueda LIKE ?")
        valores.append("%" + normalizar(texto) + "%")
    if categoria:
        condiciones.append("categoria = ?")
        valores.append(categoria)
    if estados:
        condiciones.append("estado_articulo IN (" + ",".join("?" * len(estados)) + ")")
        valores.extend(estados)
    if zonas:
        condiciones.append("zona IN (" + ",".join("?" * len(zonas)) + ")")
        valores.extend(zonas)
    if precio_min is not None:
        condiciones.append("precio >= ?")
        valores.append(precio_min)
    if precio_max is not None:
        condiciones.append("precio <= ?")
        valores.append(precio_max)
    if vendedor_id:
        condiciones.append("vendedor_id = ?")
        valores.append(str(vendedor_id))
    if desde is not None:
        condiciones.append("fecha_publicacion > ?")
        valores.append(desde)
    return " AND ".join(condiciones), valores


def buscar_publicaciones(texto, categoria, estados, zonas, precio_min, precio_max,
                         orden, pagina, tamanio, vendedor_id=None):
    donde, valores = armar_condiciones(
        texto, categoria, estados, zonas, precio_min, precio_max, vendedor_id
    )
    with conectar() as conexion:
        total = conexion.execute(
            "SELECT COUNT(*) FROM publicaciones WHERE " + donde, valores
        ).fetchone()[0]
        filas = conexion.execute(
            "SELECT * FROM publicaciones WHERE " + donde
            + " ORDER BY " + ORDENES[orden] + " LIMIT ? OFFSET ?",
            valores + [tamanio, pagina * tamanio],
        ).fetchall()
    return filas, total


def contar_publicaciones_nuevas(filtro, desde):
    donde, valores = armar_condiciones(
        filtro.get("texto"), filtro.get("categoria"), filtro.get("estados") or [],
        filtro.get("zonas") or [], filtro.get("precioMinimo"), filtro.get("precioMaximo"),
        None, desde,
    )
    with conectar() as conexion:
        return conexion.execute(
            "SELECT COUNT(*) FROM publicaciones WHERE " + donde, valores
        ).fetchone()[0]


def actualizar_publicacion(publicacion_id, titulo, descripcion, precio):
    with conectar() as conexion:
        conexion.execute(
            "UPDATE publicaciones SET titulo = ?, descripcion = ?, precio = ?, texto_busqueda = ?"
            " WHERE id = ?",
            (titulo, descripcion, precio, normalizar(titulo + " " + descripcion), publicacion_id),
        )


def agregar_foto(publicacion_id, archivo):
    with conectar() as conexion:
        conexion.execute(
            "INSERT INTO fotos (publicacion_id, archivo) VALUES (?, ?)",
            (publicacion_id, archivo),
        )


def fotos_de(publicacion_id):
    with conectar() as conexion:
        filas = conexion.execute(
            "SELECT archivo FROM fotos WHERE publicacion_id = ? ORDER BY id",
            (publicacion_id,),
        ).fetchall()
    return [fila["archivo"] for fila in filas]


def crear_pregunta(publicacion_id, autor_id, texto):
    creado_en = ahora_en_milisegundos()
    with conectar() as conexion:
        cursor = conexion.execute(
            "INSERT INTO preguntas (publicacion_id, autor_id, texto, creado_en)"
            " VALUES (?, ?, ?, ?)",
            (publicacion_id, autor_id, texto, creado_en),
        )
        return cursor.lastrowid


def preguntas_de(publicacion_id):
    with conectar() as conexion:
        return conexion.execute(
            "SELECT * FROM preguntas WHERE publicacion_id = ? ORDER BY id",
            (publicacion_id,),
        ).fetchall()


def buscar_pregunta(pregunta_id):
    with conectar() as conexion:
        return conexion.execute(
            "SELECT * FROM preguntas WHERE id = ?", (pregunta_id,)
        ).fetchone()


def responder_pregunta(pregunta_id, texto):
    respuesta_en = ahora_en_milisegundos()
    with conectar() as conexion:
        conexion.execute(
            "UPDATE preguntas SET respuesta = ?, respuesta_en = ? WHERE id = ?",
            (texto, respuesta_en, pregunta_id),
        )


def nombre_de_vendedor(vendedor_id):
    if str(vendedor_id).isdigit():
        usuario = buscar_usuario_por_id(int(vendedor_id))
        if usuario is not None:
            return usuario["nombre"]
    return "Usuario"


def actualizar_usuario(usuario_id, nombre, email, telefono, zona):
    with conectar() as conexion:
        conexion.execute(
            "UPDATE usuarios SET nombre = ?, email = ?, telefono = ?, zona = ? WHERE id = ?",
            (nombre, email, telefono, zona, usuario_id),
        )
    return buscar_usuario_por_id(usuario_id)


def agregar_favorito(usuario_id, publicacion_id, precio):
    with conectar() as conexion:
        conexion.execute(
            "INSERT OR IGNORE INTO favoritos (usuario_id, publicacion_id, precio_visto)"
            " VALUES (?, ?, ?)",
            (usuario_id, publicacion_id, precio),
        )


def quitar_favorito(usuario_id, publicacion_id):
    with conectar() as conexion:
        conexion.execute(
            "DELETE FROM favoritos WHERE usuario_id = ? AND publicacion_id = ?",
            (usuario_id, publicacion_id),
        )


def favoritos_de(usuario_id):
    with conectar() as conexion:
        return conexion.execute(
            "SELECT p.*, f.precio_visto FROM favoritos f"
            " JOIN publicaciones p ON p.id = f.publicacion_id"
            " WHERE f.usuario_id = ? ORDER BY p.fecha_publicacion DESC",
            (usuario_id,),
        ).fetchall()


def marcar_favoritos_vistos(usuario_id):
    with conectar() as conexion:
        conexion.execute(
            "UPDATE favoritos SET precio_visto = (SELECT precio FROM publicaciones"
            " WHERE publicaciones.id = favoritos.publicacion_id) WHERE usuario_id = ?",
            (usuario_id,),
        )


def crear_busqueda(usuario_id, nombre, filtro_json):
    momento = ahora_en_milisegundos()
    with conectar() as conexion:
        cursor = conexion.execute(
            "INSERT INTO busquedas (usuario_id, nombre, filtro, visto_hasta, fecha_guardado)"
            " VALUES (?, ?, ?, ?, ?)",
            (usuario_id, nombre, filtro_json, momento, momento),
        )
        return cursor.lastrowid


def busquedas_de(usuario_id):
    with conectar() as conexion:
        return conexion.execute(
            "SELECT * FROM busquedas WHERE usuario_id = ? ORDER BY id DESC", (usuario_id,)
        ).fetchall()


def borrar_busqueda(usuario_id, busqueda_id):
    with conectar() as conexion:
        cursor = conexion.execute(
            "DELETE FROM busquedas WHERE id = ? AND usuario_id = ?", (busqueda_id, usuario_id)
        )
        return cursor.rowcount > 0


def marcar_busquedas_vistas(usuario_id):
    with conectar() as conexion:
        conexion.execute(
            "UPDATE busquedas SET visto_hasta = ? WHERE usuario_id = ?",
            (ahora_en_milisegundos(), usuario_id),
        )


OFERTA_CON_PUBLICACION = (
    "SELECT o.*, p.titulo, p.direccion_entrega FROM ofertas o"
    " JOIN publicaciones p ON p.id = o.publicacion_id"
)


def contar_ofertas():
    with conectar() as conexion:
        return conexion.execute("SELECT COUNT(*) FROM ofertas").fetchone()[0]


def crear_oferta(publicacion_id, comprador_id, vendedor_id, precio, mensaje, vence_en,
                 estado="PENDIENTE", turno="VENDEDOR", fecha_creacion=None):
    if fecha_creacion is None:
        fecha_creacion = ahora_en_milisegundos()
    with conectar() as conexion:
        cursor = conexion.execute(
            "INSERT INTO ofertas (publicacion_id, comprador_id, vendedor_id, precio, mensaje,"
            " estado, turno, fecha_creacion, vence_en)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (publicacion_id, comprador_id, str(vendedor_id), precio, mensaje,
             estado, turno, fecha_creacion, vence_en),
        )
        return cursor.lastrowid


def buscar_oferta(oferta_id):
    with conectar() as conexion:
        return conexion.execute(
            OFERTA_CON_PUBLICACION + " WHERE o.id = ?", (oferta_id,)
        ).fetchone()


def buscar_oferta_por_codigo(codigo):
    with conectar() as conexion:
        return conexion.execute(
            OFERTA_CON_PUBLICACION + " WHERE o.codigo_entrega = ?", (codigo,)
        ).fetchone()


def ofertas_enviadas(comprador_id):
    with conectar() as conexion:
        return conexion.execute(
            OFERTA_CON_PUBLICACION + " WHERE o.comprador_id = ? ORDER BY o.id DESC",
            (comprador_id,),
        ).fetchall()


def ofertas_recibidas(vendedor_id):
    with conectar() as conexion:
        return conexion.execute(
            OFERTA_CON_PUBLICACION + " WHERE o.vendedor_id = ? ORDER BY o.id DESC",
            (str(vendedor_id),),
        ).fetchall()


def tiene_oferta_pendiente(publicacion_id, comprador_id):
    with conectar() as conexion:
        fila = conexion.execute(
            "SELECT id FROM ofertas WHERE publicacion_id = ? AND comprador_id = ?"
            " AND estado = 'PENDIENTE'",
            (publicacion_id, comprador_id),
        ).fetchone()
    return fila is not None


def vencer_ofertas():
    with conectar() as conexion:
        conexion.execute(
            "UPDATE ofertas SET estado = 'VENCIDA' WHERE estado = 'PENDIENTE' AND vence_en < ?",
            (ahora_en_milisegundos(),),
        )


def rechazar_oferta(oferta_id):
    with conectar() as conexion:
        conexion.execute("UPDATE ofertas SET estado = 'RECHAZADA' WHERE id = ?", (oferta_id,))


# es lo que va adentro del QR: largo y al azar para que no se pueda adivinar
def nuevo_codigo_de_entrega():
    return secrets.token_urlsafe(16)


# ventas aceptadas que no tienen codigo: las anteriores a este cambio y las de prueba
def completar_codigos_de_entrega():
    with conectar() as conexion:
        filas = conexion.execute(
            "SELECT id FROM ofertas WHERE estado = 'ACEPTADA' AND codigo_entrega IS NULL"
        ).fetchall()
        for fila in filas:
            conexion.execute(
                "UPDATE ofertas SET codigo_entrega = ? WHERE id = ?",
                (nuevo_codigo_de_entrega(), fila["id"]),
            )


# los tres cambios van en la misma transaccion: o se hacen todos o ninguno.
# La publicacion no queda vendida todavia: espera a que el comprador escanee el QR
def aceptar_oferta(oferta_id, publicacion_id):
    with conectar() as conexion:
        conexion.execute(
            "UPDATE ofertas SET estado = 'ACEPTADA', codigo_entrega = ? WHERE id = ?",
            (nuevo_codigo_de_entrega(), oferta_id),
        )
        conexion.execute(
            "UPDATE ofertas SET estado = 'RECHAZADA'"
            " WHERE publicacion_id = ? AND estado = 'PENDIENTE'",
            (publicacion_id,),
        )
        conexion.execute(
            "UPDATE publicaciones SET estado_publicacion = 'PENDIENTE_ENTREGA' WHERE id = ?",
            (publicacion_id,),
        )


def contraofertar(oferta_id, precio, turno, vence_en):
    with conectar() as conexion:
        conexion.execute(
            "UPDATE ofertas SET precio = ?, turno = ?, vence_en = ? WHERE id = ?",
            (precio, turno, vence_en, oferta_id),
        )


# una oferta aceptada es la venta; queda concretada cuando el comprador confirma la entrega.
# El historial muestra solo las concretadas
def operaciones_de(usuario_id, tipo=None, desde=None, hasta=None):
    condiciones = ["o.estado = 'ACEPTADA'", "o.fecha_entrega IS NOT NULL"]
    valores = []
    if tipo == "COMPRA":
        condiciones.append("o.comprador_id = ?")
        valores.append(usuario_id)
    elif tipo == "VENTA":
        condiciones.append("o.vendedor_id = ?")
        valores.append(str(usuario_id))
    else:
        condiciones.append("(o.comprador_id = ? OR o.vendedor_id = ?)")
        valores.extend([usuario_id, str(usuario_id)])
    # el rango se compara contra la entrega, que es cuando la operacion se concreto
    if desde is not None:
        condiciones.append("o.fecha_entrega >= ?")
        valores.append(desde)
    if hasta is not None:
        condiciones.append("o.fecha_entrega <= ?")
        valores.append(hasta)
    with conectar() as conexion:
        return conexion.execute(
            OFERTA_CON_PUBLICACION + " WHERE " + " AND ".join(condiciones)
            + " ORDER BY o.fecha_entrega DESC, o.id DESC",
            valores,
        ).fetchall()


# ventas aceptadas que el comprador todavia no confirmo que recibio: no son parte del historial
def pendientes_de_entrega(usuario_id):
    with conectar() as conexion:
        return conexion.execute(
            OFERTA_CON_PUBLICACION + " WHERE o.estado = 'ACEPTADA' AND o.fecha_entrega IS NULL"
            " AND (o.comprador_id = ? OR o.vendedor_id = ?) ORDER BY o.id DESC",
            (usuario_id, str(usuario_id)),
        ).fetchall()


# el AND fecha_entrega IS NULL evita que dos confirmaciones simultaneas pisen la fecha.
# Recien aca la publicacion queda vendida, en la misma transaccion que la entrega
def confirmar_entrega(oferta_id, fecha_entrega):
    with conectar() as conexion:
        cursor = conexion.execute(
            "UPDATE ofertas SET fecha_entrega = ?"
            " WHERE id = ? AND estado = 'ACEPTADA' AND fecha_entrega IS NULL",
            (fecha_entrega, oferta_id),
        )
        confirmada = cursor.rowcount > 0
        if confirmada:
            conexion.execute(
                "UPDATE publicaciones SET estado_publicacion = 'VENDIDA'"
                " WHERE id = (SELECT publicacion_id FROM ofertas WHERE id = ?)",
                (oferta_id,),
            )
        return confirmada


CALIFICACION_CON_ARTICULO = (
    "SELECT c.*, p.titulo FROM calificaciones c"
    " JOIN ofertas o ON o.id = c.oferta_id"
    " JOIN publicaciones p ON p.id = o.publicacion_id"
)


def crear_calificacion(oferta_id, autor_id, calificado_id, estrellas, comentario, fecha):
    with conectar() as conexion:
        cursor = conexion.execute(
            "INSERT INTO calificaciones (oferta_id, autor_id, calificado_id, estrellas,"
            " comentario, fecha) VALUES (?, ?, ?, ?, ?, ?)",
            (oferta_id, autor_id, calificado_id, estrellas, comentario, fecha),
        )
        return cursor.lastrowid


def calificacion_de(oferta_id, autor_id):
    with conectar() as conexion:
        return conexion.execute(
            CALIFICACION_CON_ARTICULO + " WHERE c.oferta_id = ? AND c.autor_id = ?",
            (oferta_id, autor_id),
        ).fetchone()


def calificaciones_recibidas(usuario_id):
    with conectar() as conexion:
        return conexion.execute(
            CALIFICACION_CON_ARTICULO + " WHERE c.calificado_id = ? ORDER BY c.fecha DESC, c.id DESC",
            (usuario_id,),
        ).fetchall()


def contar_calificaciones():
    with conectar() as conexion:
        return conexion.execute("SELECT COUNT(*) FROM calificaciones").fetchone()[0]


def contar_entregas():
    with conectar() as conexion:
        return conexion.execute(
            "SELECT COUNT(*) FROM ofertas WHERE fecha_entrega IS NOT NULL"
        ).fetchone()[0]


# se calcula en cada lectura: no hay contadores guardados que se puedan desincronizar
def reputacion_de(usuario_id):
    with conectar() as conexion:
        return conexion.execute(
            "SELECT"
            " (SELECT AVG(estrellas) FROM calificaciones WHERE calificado_id = ?) AS promedio,"
            " (SELECT COUNT(*) FROM calificaciones WHERE calificado_id = ?) AS cantidad,"
            " (SELECT COUNT(*) FROM ofertas WHERE estado = 'ACEPTADA'"
            "  AND fecha_entrega IS NOT NULL AND comprador_id = ?) AS como_comprador,"
            " (SELECT COUNT(*) FROM ofertas WHERE estado = 'ACEPTADA'"
            "  AND fecha_entrega IS NOT NULL AND vendedor_id = ?) AS como_vendedor",
            (usuario_id, usuario_id, usuario_id, str(usuario_id)),
        ).fetchone()


# Punto 11: avisos para quien no esta mirando la app. El destinatario es un texto,
# igual que vendedor_id, porque asi se guarda el dueño de una publicacion.
def crear_novedad(usuario_id, tipo, titulo, cuerpo, publicacion_id=None, oferta_id=None, rol=None):
    with conectar() as conexion:
        cursor = conexion.execute(
            "INSERT INTO novedades (usuario_id, tipo, titulo, cuerpo, publicacion_id,"
            " oferta_id, rol, creado_en) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (str(usuario_id), tipo, titulo, cuerpo, publicacion_id, oferta_id, rol,
             ahora_en_milisegundos()),
        )
        return cursor.lastrowid


# "desde" es el ultimo id que la app ya mostro; sin el, devuelve todo lo que todavia no recibio
def novedades_sin_entregar(usuario_id, desde=None):
    consulta = "SELECT * FROM novedades WHERE usuario_id = ? AND entregada = 0"
    parametros = [str(usuario_id)]
    if desde is not None:
        consulta += " AND id > ?"
        parametros.append(desde)
    with conectar() as conexion:
        return conexion.execute(consulta + " ORDER BY id", parametros).fetchall()


def marcar_novedades_entregadas(ids):
    if not ids:
        return
    with conectar() as conexion:
        conexion.executemany(
            "UPDATE novedades SET entregada = 1 WHERE id = ?", [(i,) for i in ids]
        )


def contar_novedades():
    with conectar() as conexion:
        return conexion.execute("SELECT COUNT(*) FROM novedades").fetchone()[0]


# las ofertas que se rechazan solas cuando el vendedor acepta otra: hay que leerlas antes de aceptar
def ofertas_pendientes_de_publicacion(publicacion_id, excepto_id):
    with conectar() as conexion:
        return conexion.execute(
            OFERTA_CON_PUBLICACION + " WHERE o.publicacion_id = ? AND o.estado = 'PENDIENTE'"
            " AND o.id != ?",
            (publicacion_id, excepto_id),
        ).fetchall()
