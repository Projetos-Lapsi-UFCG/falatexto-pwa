"""Clientes compartilhados (Ollama e MongoDB) entre o fluxo de visão e o chat do Assis."""
import os

import ollama
from pymongo import MongoClient

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://ollama:11434")
client = ollama.Client(host=OLLAMA_HOST)

MODELO = os.getenv("OLLAMA_MODEL", "qwen2.5vl:7b")

MONGO_URI = os.getenv("MONGO_URI", "mongodb://database:27017")
mongo_client = MongoClient(MONGO_URI)
db = mongo_client["assis_db"]
