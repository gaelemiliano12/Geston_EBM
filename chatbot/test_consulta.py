import chromadb

# Usar SIEMPRE PersistentClient
chroma = chromadb.PersistentClient(path="./chroma_storage")

collection = chroma.get_or_create_collection("documentos")

result = collection.query(
    query_texts=["ventas"],
    n_results=3,
    include=["documents", "metadatas"]
)

print(result)

