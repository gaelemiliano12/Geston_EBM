import os
import json
import uuid
import traceback
import docx2txt
import pandas as pd


try:
    import pdfplumber
    _HAS_PDFPLUMBER = True
except Exception:
    _HAS_PDFPLUMBER = False
    import PyPDF2

try:
    import chromadb
    from chromadb import PersistentClient
except Exception:
  
    from chromadb import PersistentClient  

# -------------------------
# Cargar index.json
# -------------------------
CONFIG_PATH = "index.json"
if not os.path.exists(CONFIG_PATH):
    raise FileNotFoundError(f"No se encontró {CONFIG_PATH} en la raíz del proyecto.")

with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    cfg = json.load(f)

BASE_PATH = cfg.get("base_path", "docs")
AREAS = cfg.get("areas", [])

if not isinstance(AREAS, list) or len(AREAS) == 0:
    raise ValueError("index.json no contiene 'areas' válidas. Revisa el archivo.")

# -------------------------
# Crear cliente Chroma (guardar en chroma_storage)
# -------------------------
STORAGE_DIR = "chroma_storage"
client = PersistentClient(path=STORAGE_DIR)


collection = client.get_or_create_collection(
    name="documentos_empresa",
    metadata={"hnsw:space": "cosine"}
)

# -------------------------
# Funciones lectoras
# -------------------------
def leer_txt(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception:
        return ""

def leer_md(path):
    return leer_txt(path)

def leer_csv(path):
    try:
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        return df.to_string()
    except Exception:
        return ""

def leer_excel(path):
    try:
   
        all_sheets = pd.read_excel(path, sheet_name=None, dtype=str)
        parts = []
        for sheet_name, df in all_sheets.items():
            parts.append(f"--- HOJA: {sheet_name} ---")
            parts.append(df.to_string())
        return "\n".join(parts)
    except Exception:
        return ""

def leer_docx(path):
    try:
        return docx2txt.process(path) or ""
    except Exception:
        return ""

def leer_pdf(path):
    texto = ""
    try:
        if _HAS_PDFPLUMBER:
            with pdfplumber.open(path) as pdf:
                for page in pdf.pages:
                    texto += (page.extract_text() or "") + "\n"
        else:
            with open(path, "rb") as f:
                reader = PyPDF2.PdfReader(f)
                for p in reader.pages:
                    try:
                        texto += (p.extract_text() or "") + "\n"
                    except Exception:
                        
                        continue
    except Exception:
        return ""
    return texto

LECTORES = {
    ".txt": leer_txt,
    ".md": leer_md,
    ".csv": leer_csv,
    ".xls": leer_excel,
    ".xlsx": leer_excel,
    ".docx": leer_docx,
    ".pdf": leer_pdf,
}

# -------------------------
# Indexación
# -------------------------
def indexar_documentos():
    print("\n==============================")
    print("   📚 INICIANDO INDEXACIÓN")
    print("==============================\n")

    total_indexados = 0

    for area in AREAS:

        if isinstance(area, dict):
            area_id = area.get("id") or area.get("carpeta") or area.get("nombre")
            area_nombre = area.get("nombre") or area_id
            carpeta = area.get("carpeta") or area_id
        else:
          
            area_id = str(area)
            area_nombre = area_id
            carpeta = area_id

        ruta_area = os.path.join(BASE_PATH, carpeta)

        if not os.path.exists(ruta_area):
            print(f"⚠ Carpeta no encontrada para el área '{area_id}': {ruta_area}")
            continue

        print(f"\n📁 Indexando área: {area_nombre} (id: {area_id}) -> {ruta_area}")

        for nombre_archivo in sorted(os.listdir(ruta_area)):
            ruta_archivo = os.path.join(ruta_area, nombre_archivo)
            if not os.path.isfile(ruta_archivo):
                continue

            ext = os.path.splitext(nombre_archivo)[1].lower()
            lector = LECTORES.get(ext)
            if lector is None:
                print(f"   ⛔ Ignorado (extensión no soportada): {nombre_archivo}")
                continue

            try:
                texto = lector(ruta_archivo)
            except Exception as e:
                print(f"   ⚠ Error extrayendo {nombre_archivo}: {e}")
                texto = ""

            if not (texto and texto.strip()):
                print(f"   ⚠ Sin texto extraído: {nombre_archivo}")
                continue

  
            doc_id = f"{area_id}__{uuid.uuid4().hex}"

           
            metadata = {
                "area": area_id,
                "area_nombre": area_nombre,
                "archivo": nombre_archivo,
                "ruta": ruta_archivo
            }

            try:
                collection.add(
                    ids=[doc_id],
                    documents=[texto],
                    metadatas=[metadata]
                )
                total_indexados += 1
                print(f"   ✔ Indexado: {nombre_archivo} (id: {doc_id})")
            except Exception as e:
                print(f"   ❌ Error al indexar {nombre_archivo}: {e}")
                traceback.print_exc()

    print(f"\n🎉 Indexación finalizada. Total indexados: {total_indexados}")


    try:
        persist_fn = getattr(collection, "persist", None)
        if callable(persist_fn):
            persist_fn()
            print("Persistencia: collection.persist() ejecutado.")
    except Exception as e:
        print("Advertencia: no se pudo llamar a collection.persist():", e)

# -------------------------
# Ejecutar
# -------------------------
if __name__ == "__main__":
    indexar_documentos()
