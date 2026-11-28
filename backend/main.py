from fastapi import FastAPI
from pathlib import Path

from fastapi.staticfiles import StaticFiles

import database
import datos_prueba
from routers.auth import router as router_auth
from routers.busquedas import router as router_busquedas
from routers.entregas import router as router_entregas
from routers.favoritos import router as router_favoritos
from routers.novedades import router as router_novedades
from routers.ofertas import router as router_ofertas
from routers.operaciones import router as router_operaciones
from routers.preguntas import router as router_preguntas
from routers.publicaciones import CARPETA_FOTOS, router as router_publicaciones
from routers.usuarios import router as router_usuarios

database.inicializar()
datos_prueba.cargar()
CARPETA_FOTOS.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Ronda API", version="0.6.0")
app.include_router(router_auth)
app.include_router(router_publicaciones)
app.include_router(router_usuarios)
app.include_router(router_favoritos)
app.include_router(router_busquedas)
app.include_router(router_ofertas)
app.include_router(router_operaciones)
app.include_router(router_entregas)
app.include_router(router_preguntas)
app.include_router(router_novedades)
app.mount("/fotos", StaticFiles(directory=CARPETA_FOTOS), name="fotos")
app.mount("/estatico", StaticFiles(directory=Path(__file__).resolve().parent / "estatico"), name="estatico")


@app.get("/salud")
def salud():
    return {"estado": "ok"}
