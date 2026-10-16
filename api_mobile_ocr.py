"""Mobile OCR preparation, preserving the existing image/pending lifecycle."""
import logging
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from api_auth import get_current_user_id
from api_models import PreparedReceiptResponse, to_receipt_analysis_response
from mobile_ocr import MobileOCR
from starlette.concurrency import run_in_threadpool

router=APIRouter()

@router.post('/receipts/prepare-ocr', status_code=201, response_model=PreparedReceiptResponse)
async def prepare_mobile_ocr(request:Request, user_id:int=Depends(get_current_user_id)):
    from api_admission import charge_receipt
    await run_in_threadpool(charge_receipt, user_id)
    # Count actual bytes as well as individual multipart fields/files.
    original=request._receive
    consumed=0
    async def bounded_receive():
        nonlocal consumed
        message=await original()
        consumed+=len(message.get('body',b''))
        if consumed > 21*1024*1024:
            raise HTTPException(413,'OCR upload too large')
        return message
    request._receive=bounded_receive
    import api_app,api_receipt_lifecycle
    from receipt_service import DuplicateReceiptFileError,ReceiptPreparationError
    async with request.form(max_files=1,max_fields=1,max_part_size=512*1024) as form:
        if set(form.keys()) != {'file','ocr'} or len(form.multi_items()) != 2:
            raise HTTPException(422,'Expected image and OCR')
        file=form['file']; raw=form['ocr']
        if not isinstance(raw,str) or len(raw.encode())>512*1024:
            raise HTTPException(413,'OCR payload too large')
        try:ocr=MobileOCR.model_validate_json(raw)
        except ValidationError:raise HTTPException(422,'Invalid OCR payload') from None
        extension=Path(getattr(file,'filename','') or '').suffix.lower()
        if extension not in ('.jpg','.jpeg','.png','.webp') or (getattr(file,'content_type','') or '').lower() not in ('image/jpeg','image/png','image/webp'):
            raise HTTPException(415,'Image required')
        content=await file.read(20*1024*1024+1)
        if not content:raise HTTPException(400,'Empty image')
        if len(content)>20*1024*1024:raise HTTPException(413,'Image too large')
        def prepare():
            from api_admission import admit_receipt
            root=api_app._RECEIPT_STORAGE_ROOT/str(user_id)
            with admit_receipt(user_id,root,content,quota_charged=True):
                api_app._cleanup_pending_best_effort(user_id)
                return api_receipt_lifecycle.prepare_api_receipt(user_id,root,content,extension,ocr_lines=ocr.receipt_lines())
        try:
            pending=await run_in_threadpool(prepare)
        except DuplicateReceiptFileError:raise HTTPException(409,'Receipt already prepared or saved') from None
        except ReceiptPreparationError:raise HTTPException(422,'Receipt could not be parsed') from None
        logging.getLogger('uvicorn.error').info(
            "mobile_ocr_prepare server_ocr=false engine=%s observations=%s", ocr.engine, len(ocr.lines))
        return PreparedReceiptResponse(pending_receipt_id=pending.pending_receipt_id,analysis=to_receipt_analysis_response(pending.analysis),
            duplicate_status=pending.duplicate_status, duplicate_reason=pending.duplicate_reason)
