from .indexing import COLLECTION_NAME, setup


indexed_chunks = setup()
print(f"Indexed {indexed_chunks} chunks in Qdrant collection '{COLLECTION_NAME}'.")
