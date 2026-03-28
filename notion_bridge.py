"""
BASICOM Zero Fail - Notion Bridge Server v1.2
FastAPI server que sirve como puente entre el grid Zero Fail y la API de Notion.
Deploy en Railway.app
"""

import os
import json
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import requests
from dotenv import load_dotenv

load_dotenv()

# ─── Logging ────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

# ─── Config ─────────────────────────────────────────────────────────────────
def load_config():
    """Carga config: env vars primero, luego notion_config.json como fallback."""
    config = {
        "notion_token": os.environ.get("NOTION_TOKEN"),
        "partidas_db_id": os.environ.get("PARTIDAS_DB_ID"),
        "licitaciones_db_id": os.environ.get("LICIT_DB_ID"),
        "port": int(os.environ.get("PORT", 8765)),
    }

    # Fallback a archivo de config local
    config_file = "notion_config.json"
    if os.path.exists(config_file):
        try:
            with open(config_file, "r") as f:
                file_config = json.load(f)
            if not config["notion_token"]:
                config["notion_token"] = file_config.get("notion_token")
            if not config["partidas_db_id"]:
                config["partidas_db_id"] = file_config.get("partidas_db_id")
            if not config["licitaciones_db_id"]:
                config["licitaciones_db_id"] = file_config.get("licitaciones_db_id")
            if config["port"] == 8765:
                config["port"] = file_config.get("server_port", 8765)
        except Exception as e:
            logger.warning(f"No se pudo leer notion_config.json: {e}")

    return config

CONFIG = load_config()
NOTION_TOKEN = CONFIG["notion_token"]
PARTIDAS_DB_ID = CONFIG["partidas_db_id"]
LICIT_DB_ID = CONFIG["licitaciones_db_id"]

NOTION_HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": "2022-06-28",
    "Content-Type": "application/json",
}

# ─── FastAPI App ─────────────────────────────────────────────────────────────
app = FastAPI(
    title="BASICOM Zero Fail Bridge",
    description="Puente entre el grid Zero Fail y Notion API",
    version="1.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Modelos Pydantic ────────────────────────────────────────────────────────
class Partida(BaseModel):
    partida: Optional[str] = ""
    descripcion: Optional[str] = ""
    producto: Optional[str] = ""
    proveedor: Optional[str] = ""
    cumplimiento_tecnico: Optional[str] = ""
    cumplimiento_regulatorio: Optional[str] = ""
    cumplimiento_logistico: Optional[str] = ""
    candados: Optional[str] = ""
    clasificacion: Optional[str] = ""
    estado_aclaracion: Optional[str] = ""
    observaciones: Optional[str] = ""
    zero_fail_status: Optional[str] = ""

class SyncPayload(BaseModel):
    no_licitacion: Optional[str] = "SIN-NUMERO"
    institucion: Optional[str] = ""
    fecha: Optional[str] = ""
    licitacion_page_url: Optional[str] = ""
    partidas: List[Partida] = []

# ─── Helpers Notion ──────────────────────────────────────────────────────────
def notion_get(url: str) -> Dict:
    resp = requests.get(url, headers=NOTION_HEADERS, timeout=15)
    resp.raise_for_status()
    return resp.json()

def notion_post(url: str, payload: Dict) -> Dict:
    resp = requests.post(url, headers=NOTION_HEADERS, json=payload, timeout=15)
    resp.raise_for_status()
    return resp.json()

def notion_patch(url: str, payload: Dict) -> Dict:
    resp = requests.patch(url, headers=NOTION_HEADERS, json=payload, timeout=15)
    resp.raise_for_status()
    return resp.json()

def text_prop(value: str) -> Dict:
    """Genera propiedad Rich Text para Notion."""
    return {"rich_text": [{"type": "text", "text": {"content": str(value)[:2000]}}]}

def title_prop(value: str) -> Dict:
    """Genera propiedad Title para Notion."""
    return {"title": [{"type": "text", "text": {"content": str(value)[:2000]}}]}

def select_prop(value: str) -> Dict:
    """Genera propiedad Select para Notion."""
    return {"select": {"name": str(value)[:100]} if value else None}

def url_prop(value: str) -> Dict:
    """Genera propiedad URL para Notion."""
    return {"url": str(value) if value else None}

# ─── Lógica de Upsert ────────────────────────────────────────────────────────
def find_existing_partida(no_licitacion: str, partida_num: str) -> Optional[str]:
    """
    Busca si ya existe una partida en la DB de Notion con el mismo
    No. Licitación + Partida. Retorna el page_id si existe, None si no.
    """
    try:
        query = {
            "filter": {
                "and": [
                    {
                        "property": "No. Licitación",
                        "rich_text": {"equals": no_licitacion}
                    },
                    {
                        "property": "Partida",
                        "title": {"equals": partida_num}
                    }
                ]
            }
        }
        result = notion_post(
            f"https://api.notion.com/v1/databases/{PARTIDAS_DB_ID}/query",
            query
        )
        results = result.get("results", [])
        if results:
            return results[0]["id"]
        return None
    except Exception as e:
        logger.warning(f"Error buscando partida existente: {e}")
        return None

def build_partida_properties(partida: Partida, no_licitacion: str) -> Dict:
    """Construye el dict de propiedades para crear/actualizar una partida en Notion."""
    return {
        "Partida": title_prop(partida.partida or ""),
        "No. Licitación": text_prop(no_licitacion),
        "Descripción": text_prop(partida.descripcion or ""),
        "Producto": text_prop(partida.producto or ""),
        "Proveedor": text_prop(partida.proveedor or ""),
        "Cumplimiento Técnico": text_prop(partida.cumplimiento_tecnico or ""),
        "Cumplimiento Regulatorio": text_prop(partida.cumplimiento_regulatorio or ""),
        "Cumplimiento Logístico": text_prop(partida.cumplimiento_logistico or ""),
        "Candados Detectados": text_prop(partida.candados or ""),
        "Clasificación Final": text_prop(partida.clasificacion or ""),
        "Estado Aclaración": text_prop(partida.estado_aclaracion or ""),
        "Observaciones": text_prop(partida.observaciones or ""),
        "Zero Fail Status": text_prop(partida.zero_fail_status or ""),
        "Última Actualización": {"date": {"start": datetime.utcnow().strftime("%Y-%m-%d")}},
    }

def upsert_partida(partida: Partida, no_licitacion: str, licit_page_id: Optional[str] = None) -> Dict:
    """
    Crea o actualiza una partida en la DB de Partidas Zero Fail.
    Retorna {"action": "created"|"updated", "page_id": str}.
    """
    props = build_partida_properties(partida, no_licitacion)

    # Agregar relación con licitación si tenemos el page_id
    if licit_page_id:
        props["Licitación"] = {"relation": [{"id": licit_page_id}]}

    existing_id = find_existing_partida(no_licitacion, partida.partida or "")

    if existing_id:
        # Actualizar página existente
        notion_patch(
            f"https://api.notion.com/v1/pages/{existing_id}",
            {"properties": props}
        )
        return {"action": "updated", "page_id": existing_id}
    else:
        # Crear nueva página
        payload = {
            "parent": {"database_id": PARTIDAS_DB_ID},
            "properties": props,
        }
        result = notion_post("https://api.notion.com/v1/pages", payload)
        return {"action": "created", "page_id": result["id"]}

def find_licitacion_page(no_licitacion: str) -> Optional[str]:
    """Busca la página de la licitación en la DB de Licitaciones por No. Licitación."""
    try:
        query = {
            "filter": {
                "property": "No. Licitación",
                "rich_text": {"equals": no_licitacion}
            }
        }
        result = notion_post(
            f"https://api.notion.com/v1/databases/{LICIT_DB_ID}/query",
            query
        )
        results = result.get("results", [])
        if results:
            return results[0]["id"]
        return None
    except Exception as e:
        logger.warning(f"Error buscando licitación: {e}")
        return None

def update_licitacion_stats(licit_page_id: str, partidas: List[Partida]):
    """Actualiza las estadísticas agregadas en la página de la licitación."""
    try:
        total = len(partidas)
        validadas = sum(1 for p in partidas if "VALIDADO" in (p.zero_fail_status or "").upper())
        bloqueadas = sum(1 for p in partidas if "BLOQUEADO" in (p.zero_fail_status or "").upper())
        alertas = sum(1 for p in partidas if "ALERTA" in (p.zero_fail_status or "").upper())
        inviables = sum(1 for p in partidas if "INVIABLE" in (p.zero_fail_status or "").upper())

        # Status general
        if bloqueadas > 0 or inviables > 0:
            status_general = "⚠️ CON BLOQUEOS"
        elif alertas > 0:
            status_general = "🟡 CON ALERTAS"
        elif validadas == total and total > 0:
            status_general = "✅ COMPLETO"
        else:
            status_general = "🔄 EN PROCESO"

        props = {
            "Total Partidas": {"number": total},
            "Validadas": {"number": validadas},
            "Bloqueadas": {"number": bloqueadas},
            "Alertas": {"number": alertas},
            "Inviables": {"number": inviables},
            "Status General": text_prop(status_general),
            "Última Sincronización": {"date": {"start": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")}},
        }

        notion_patch(
            f"https://api.notion.com/v1/pages/{licit_page_id}",
            {"properties": props}
        )
        logger.info(f"Stats actualizadas: {total} partidas, {validadas} validadas, {bloqueadas} bloqueadas")
    except Exception as e:
        logger.warning(f"No se pudieron actualizar stats de licitación: {e}")

# ─── Endpoints ───────────────────────────────────────────────────────────────
@app.get("/")
async def root():
    return {
        "service": "BASICOM Zero Fail Bridge",
        "version": "1.2.0",
        "status": "online",
        "endpoints": {
            "health": "/api/health",
            "test_notion": "/api/test-notion",
            "sync_partidas": "POST /api/sync-partidas",
        }
    }

@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "service": "BASICOM Zero Fail Bridge",
        "version": "1.2.0",
        "timestamp": datetime.utcnow().isoformat(),
        "notion_configured": bool(NOTION_TOKEN and PARTIDAS_DB_ID),
    }

@app.get("/api/test-notion")
async def test_notion():
    """Prueba la conexión con Notion."""
    if not NOTION_TOKEN:
        raise HTTPException(status_code=500, detail="NOTION_TOKEN no configurado")

    try:
        result = notion_get("https://api.notion.com/v1/users/me")
        return {
            "status": "ok",
            "notion_user": result.get("name", "Unknown"),
            "workspace": result.get("bot", {}).get("workspace_name", "Unknown"),
        }
    except requests.HTTPError as e:
        raise HTTPException(status_code=502, detail=f"Error Notion API: {e.response.text}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/sync-partidas")
async def sync_partidas(payload: SyncPayload):
    """
    Sincroniza partidas del grid Zero Fail a la DB de Notion.
    Upsert: crea si no existe, actualiza si ya existe (key: No.Licitacion + Partida).
    """
    if not NOTION_TOKEN:
        raise HTTPException(status_code=500, detail="NOTION_TOKEN no configurado")
    if not PARTIDAS_DB_ID:
        raise HTTPException(status_code=500, detail="PARTIDAS_DB_ID no configurado")

    logger.info(f"Sync iniciado: {payload.no_licitacion} — {len(payload.partidas)} partidas")

    # Buscar página de licitación para relacionar partidas
    licit_page_id = find_licitacion_page(payload.no_licitacion)

    results = []
    errors = []

    for i, partida in enumerate(payload.partidas):
        if not partida.partida and not partida.descripcion:
            continue  # Saltar filas vacías

        try:
            result = upsert_partida(partida, payload.no_licitacion, licit_page_id)
            results.append({
                "partida": partida.partida,
                "action": result["action"],
                "page_id": result["page_id"],
            })
            logger.info(f"  [{i+1}] Partida {partida.partida}: {result['action']}")
        except Exception as e:
            error_msg = str(e)
            errors.append({"partida": partida.partida, "error": error_msg})
            logger.error(f"  [{i+1}] Error en partida {partida.partida}: {error_msg}")

    # Actualizar stats en la licitación si se encontró
    if licit_page_id and results:
        update_licitacion_stats(licit_page_id, payload.partidas)

    created = sum(1 for r in results if r["action"] == "created")
    updated = sum(1 for r in results if r["action"] == "updated")

    return {
        "status": "ok" if not errors else "partial",
        "no_licitacion": payload.no_licitacion,
        "summary": {
            "total": len(payload.partidas),
            "processed": len(results),
            "created": created,
            "updated": updated,
            "errors": len(errors),
        },
        "results": results,
        "errors": errors,
    }

# ─── Entry point (local) ─────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    port = CONFIG["port"]
    logger.info(f"Starting BASICOM Zero Fail Bridge on port {port}")
    uvicorn.run(app, host="0.0.0.0", port=port, reload=False)
