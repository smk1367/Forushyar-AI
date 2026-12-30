
# Trio300 independent phone mode. Existing engine profiles remain intact.
from typing import Literal as _TriLiteral
from pathlib import Path as _TriPath
import os as _tri_os, json as _tri_json, fcntl as _tri_lock, tempfile as _tri_tmp
_tri_dir = _TriPath("/lotus-profile")
_tri_file = _tri_dir / "trio300.json"

class TrioChoice(BaseModel):
    mode: _TriLiteral["gpt","groq","hybrid"]
    rev: int = Field(ge=0)


def _tri_state():
    current = TrioChoice.model_validate_json(_tri_file.read_text()) if _tri_file.exists() else TrioChoice(mode="gpt",rev=0)
    key = _TriPath("/lotus-secret/key")
    oa = bool((key.is_file() and key.read_text().strip()) or _tri_os.getenv("OPENAI_API_KEY","").strip())
    groq = bool(_tri_os.getenv("GROQ_API_KEY","").strip())
    return dict(**current.model_dump(),available=dict(gpt=oa,groq=groq,hybrid=oa and groq))


@router.get("/trio300")
def trio_get(employee=Depends(admin)):
    return _tri_state()


@router.post("/trio300",dependencies=[Depends(require_csrf)])
def trio_set(body:TrioChoice,employee=Depends(admin)):
    with (_tri_dir/"trio300.lock").open("a") as lock:
        _tri_lock.flock(lock,_tri_lock.LOCK_EX)
        old=_tri_state()
        if old["rev"]!=body.rev:
            raise HTTPException(409,"صفحه را تازه کنید. حالت قبلاً تغییر کرده است.")
        if not old["available"][body.mode]:
            raise HTTPException(409,"کلید سرویس انتخابی موجود نیست.")
        with _tri_tmp.NamedTemporaryFile(mode="w",dir=_tri_dir,delete=False) as f:
            _tri_json.dump(dict(mode=body.mode,rev=body.rev+1),f)
            f.flush()
            _tri_os.fsync(f.fileno())
        _tri_os.replace(f.name,_tri_file)
        return _tri_state()
