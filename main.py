from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()

from parsers import DomainValidationError, get_event_chain, get_society_chain

app = FastAPI(title="DTU Hub AI Parser", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173","https://dtuhub-7c3g.onrender.com"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ParseRequest(BaseModel):
    text: str


@app.get("/")
def root():
    return {"status": "DTU Hub AI Service running"}


def _parse_domain_text(text: str, chain):
    if not text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    try:
        result = chain.invoke({"text": text})
        return result.model_dump()
    except DomainValidationError as e:
        raise HTTPException(status_code=422, detail=f"Invalid data: {e}")
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/parse/event")
async def parse_event(req: ParseRequest):
    return _parse_domain_text(req.text, get_event_chain())


@app.post("/parse/society")
async def parse_society(req: ParseRequest):
    return _parse_domain_text(req.text, get_society_chain())
