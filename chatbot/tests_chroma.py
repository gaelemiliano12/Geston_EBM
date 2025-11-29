import chromadb

# Crear cliente (nuevo formato, sin settings)
client = chromadb.PersistentClient(path="./chroma_storage")

# Obtener colección
collection = client.get_or_create_collection(name="documentos")

print("Total documentos:", collection.count())
