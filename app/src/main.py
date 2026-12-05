import os

from fastapi import FastAPI

app = FastAPI(
    title="Terabits Deploy Platform",
    description="API do Projeto Integrador de DevOps.",
    version="0.1.0",
)


@app.get("/", tags=["Geral"])
def root():
    return {
        "message": "Bem-vindo a Terabits Deploy Platform",
        "status": "online",
    }


@app.get("/health", tags=["Monitoramento"])
def health_check():
    return {
        "status": "healthy",
        "service": "terabits-api",
    }


@app.get("/api/v1/info", tags=["Informações"])
def application_info():
    return {
        "application": "Terabits Deploy Platform",
        "version": "0.1.0",
        "environment": "development",
    }


@app.get("/version", tags=["Informações"])
def application_version():
    return {
        "application": app.title,
        "version": os.getenv("APP_VERSION", app.version),
    }
