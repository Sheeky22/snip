from fastapi import APIRouter, Depends
from db import get_session
from sqlmodel import Session
from sqlalchemy import text


router = APIRouter(prefix="/health",tags=["health"])

@router.get("/api")
async def health():
    return {"message":"I am Alive..."}

@router.get("/db")
def db_test(session: Session = Depends(get_session)):
    version= session.exec(text("SELECT version()")).first() # type: ignore
    print(version)
    return {"version":version[0]}