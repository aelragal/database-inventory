"""Local web interface. Start with: python app.py."""

from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

from exports import excel_report, pdf_report
from inventory import ConnectionForm, Inventory, InventoryError, discover

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
HERE = Path(__file__).resolve().parent


@app.middleware("http")
async def response_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(_request, _exc):
    # FastAPI's default validation response can include submitted fields.
    return JSONResponse({"error": "Check the connection fields or the report data."}, status_code=422)


@app.get("/")
def index():
    return FileResponse(HERE / "index.html")


@app.get("/app.js")
def script():
    return FileResponse(HERE / "app.js", media_type="text/javascript")


@app.get("/style.css")
def styles():
    return FileResponse(HERE / "style.css", media_type="text/css")


@app.post("/api/discover")
def inventory(form: ConnectionForm):
    try:
        return discover(form)
    except InventoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=502)


@app.post("/api/export/{filetype}")
def export(filetype: Literal["xlsx", "pdf"], result: Inventory):
    if filetype == "xlsx":
        content = excel_report(result)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        content = pdf_report(result)
        media_type = "application/pdf"
    return Response(content, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="database_inventory.{filetype}"',
    })


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
