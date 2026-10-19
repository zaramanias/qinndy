"""Standalone API entry point, independent of the Streamlit application."""
import os
from urllib.parse import urlsplit

from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import Depends, FastAPI, Header, HTTPException, UploadFile, Request
from api_models import ReceiptAnalysisResponse, to_receipt_analysis_response, LoginRequest, LoginResponse, CurrentUserResponse
from api_models import ExpenseResponse, to_expense_responses, PreparedReceiptResponse
from api_models import ConfirmReceiptRequest, ConfirmReceiptResponse
from api_models import UpdateExpenseRequest
from api_models import DeleteExpenseResponse
from api_models import CreateExpenseRequest, SetAccountCurrencyRequest
from api_models import CategoryMetadata
from api_models import (PasswordResetStartRequest, PasswordResetStartResponse,
                        PasswordResetVerifyRequest, PasswordResetVerifyResponse)
from api_auth import get_current_user_id, require_account_currency
from api_models import (RegistrationStartRequest, RegistrationStartResponse,
                        RegistrationVerifyRequest, RegistrationVerifyResponse)
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

@asynccontextmanager
async def lifespan(app: FastAPI):
    import db

    db.init_db()
    from email_outbox import MailWorker
    worker = MailWorker()
    worker.start()
    from api_account_service import AccountCleanupWorker
    cleanup_worker = AccountCleanupWorker(_RECEIPT_STORAGE_ROOT)
    cleanup_worker.start()
    try:
        yield
    finally:
        worker.stop()
        cleanup_worker.stop()


def _dev_cors_origins():
    """Optional comma-separated exact dev origins, read at application startup."""
    origins = []
    for value in os.environ.get("QINNDY_DEV_CORS_ORIGINS", "").split(","):
        origin = value.strip()
        if not origin:
            continue
        try:
            parsed = urlsplit(origin)
            port = parsed.port  # Validate malformed/out-of-range ports too.
            valid = (
                parsed.scheme in ("http", "https") and parsed.hostname
                and not parsed.username and not parsed.password
                and not parsed.path and not parsed.query and not parsed.fragment
                and "*" not in origin and not any(c.isspace() for c in origin)
                and (port is None or port > 0)
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("QINNDY_DEV_CORS_ORIGINS requires exact http(s) origins without paths or wildcards")
        origins.append(origin)
    return origins


app = FastAPI(lifespan=lifespan)
from api_ingress import IngressLimits
app.add_middleware(IngressLimits)
from api_mobile_ocr import router as mobile_ocr_router
app.include_router(mobile_ocr_router)

from api_email_routes import router as email_router
app.include_router(email_router)
from api_app_links import router as app_links_router
app.include_router(app_links_router)
from api_product_assistant import router as product_assistant_router
app.include_router(product_assistant_router)
from api_expense_assistant import router as expense_assistant_router
app.include_router(expense_assistant_router)
# Keep localhost support; additional LAN/dev origins must be explicitly configured.
app.add_middleware(
    CORSMiddleware,
    allow_origins=_dev_cors_origins(),
    allow_origin_regex=r"^http://(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


_MAX_UPLOAD_BYTES = 20 * 1024 * 1024
_CHUNK_BYTES = 64 * 1024


@app.post("/receipts/analyze", response_model=ReceiptAnalysisResponse,
          dependencies=[Depends(get_current_user_id)])
def analyze_uploaded_receipt(file: UploadFile):
    try:
        from ocr import server_ocr_available
        if not server_ocr_available():
            raise HTTPException(503, "Server OCR unavailable; use /receipts/prepare-ocr")
        if (file.content_type or "").lower() not in ("image/jpeg", "image/png", "image/webp"):
            raise HTTPException(status_code=415, detail="Image upload required")
        # Import lazily so /health has no OCR or service initialization dependency.
        import receipt_service

        with TemporaryDirectory(prefix="docagent-analyze-") as folder:
            path = Path(folder) / "receipt.image"
            size = 0
            with path.open("wb") as target:
                while True:
                    chunk = file.file.read(min(_CHUNK_BYTES, _MAX_UPLOAD_BYTES - size + 1))
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > _MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail="Image exceeds 20 MB")
                    target.write(chunk)
            if not size:
                raise HTTPException(status_code=400, detail="Empty upload")
            try:
                analysis = receipt_service.analyze_receipt(str(path))
            except receipt_service.NoReceiptTextError:
                raise HTTPException(status_code=422, detail="No receipt text recognized") from None
            except receipt_service.ReceiptParseError:
                raise HTTPException(status_code=422, detail="Receipt could not be parsed") from None
            return to_receipt_analysis_response(analysis)
    finally:
        file.file.close()


@app.post("/auth/login", response_model=LoginResponse)
def login(credentials: LoginRequest):
    import db
    from api_auth import issue_api_token_for_login

    from api_auth import admit_auth_account
    admit_auth_account("login", credentials.email)
    email = credentials.email.strip().lower()
    try:
        if not db.allow_auth_attempt("api_login", email, 10, 900):
            raise HTTPException(429, "Too many login attempts", headers={'Retry-After': '900'})
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, 'Authentication temporarily unavailable', headers={'Retry-After': '5'}) from None
    user = db.authenticate_api_email_credentials(email, credentials.password)
    token = issue_api_token_for_login(user["id"], user["password_hash"]) if user else None
    if token is None:
        raise HTTPException(status_code=401, detail="Invalid email or password",
                            headers={"WWW-Authenticate": "Bearer"})
    return LoginResponse(**token)


@app.get("/auth/me", response_model=CurrentUserResponse)
def current_user(user_id: int = Depends(get_current_user_id)):
    import db

    user = db.get_user_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired authentication",
                            headers={"WWW-Authenticate": "Bearer"})
    return CurrentUserResponse(**user)


@app.put("/account/currency", response_model=CurrentUserResponse)
def set_account_currency(request: SetAccountCurrencyRequest,
                         user_id: int = Depends(get_current_user_id)):
    import db

    try:
        user = db.set_account_currency(user_id, request.currency)
    except db.AccountCurrencyConflictError:
        raise HTTPException(409, detail="Currency cannot be changed while expenses exist") from None
    except Exception:
        raise HTTPException(503, detail="Account settings temporarily unavailable",
                            headers={"Retry-After": "5"}) from None
    if user is None:
        raise HTTPException(401, detail="Invalid or expired authentication",
                            headers={"WWW-Authenticate": "Bearer"})
    return CurrentUserResponse(**user)


@app.post("/auth/logout", dependencies=[Depends(get_current_user_id)])
def logout(authorization: str | None = Header(default=None)):
    from api_auth import revoke_api_token

    # The dependency has validated this same header and the session already.
    token = authorization.split(" ", 1)[1].lstrip(" ")
    revoke_api_token(token)
    return {"status": "ok"}


@app.get("/expenses", response_model=list[ExpenseResponse])
def expenses(user_id: int = Depends(get_current_user_id)):
    import db

    return to_expense_responses(db.get_user_expenses(user_id, include_currency=True))


# Shared with the evidence reader; production persistence lives outside code.
from runtime_paths import receipt_storage_root
_RECEIPT_STORAGE_ROOT = receipt_storage_root()


def _cleanup_pending_best_effort(user_id):
    try:
        import api_receipt_lifecycle
        api_receipt_lifecycle.cleanup_expired_api_pending_receipts(
            user_id, _RECEIPT_STORAGE_ROOT / str(user_id))
    except Exception:
        # Maintenance must not prevent the user's primary operation.
        pass


@app.post("/receipts/prepare", status_code=201, response_model=PreparedReceiptResponse)
def prepare_uploaded_receipt(file: UploadFile, user_id: int = Depends(get_current_user_id)):
    try:
        from ocr import server_ocr_available
        if not server_ocr_available():
            raise HTTPException(503, "Server OCR unavailable; use /receipts/prepare-ocr")
        if (file.content_type or "").lower() not in ("image/jpeg", "image/png", "image/webp"):
            raise HTTPException(status_code=415, detail="Image upload required")
        extension = Path(file.filename or "").suffix.lower()
        if extension not in (".jpg", ".jpeg", ".png", ".webp"):
            raise HTTPException(status_code=415, detail="Unsupported image format")
        content = bytearray()
        while True:
            chunk = file.file.read(min(_CHUNK_BYTES, _MAX_UPLOAD_BYTES - len(content) + 1))
            if not chunk:
                break
            content.extend(chunk)
            if len(content) > _MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail="Image exceeds 20 MB")
        if not content:
            raise HTTPException(status_code=400, detail="Empty upload")

        import api_receipt_lifecycle
        from receipt_service import (DuplicateReceiptFileError, NoReceiptTextError,
                                     ReceiptPreparationError, ReceiptFileTooLargeError)
        try:
            from api_admission import admit_receipt
            with admit_receipt(user_id, _RECEIPT_STORAGE_ROOT / str(user_id), content):
                _cleanup_pending_best_effort(user_id)
                pending = api_receipt_lifecycle.prepare_api_receipt(
                    user_id, _RECEIPT_STORAGE_ROOT / str(user_id), bytes(content), extension)
        except DuplicateReceiptFileError:
            raise HTTPException(status_code=409, detail="Receipt file already prepared or saved") from None
        except ReceiptFileTooLargeError:
            raise HTTPException(status_code=413, detail="Image exceeds 20 MB") from None
        except NoReceiptTextError:
            raise HTTPException(status_code=422, detail="No receipt text recognized") from None
        except ReceiptPreparationError as exc:
            if exc.stage == "parse":
                raise HTTPException(status_code=422, detail="Receipt could not be parsed") from None
            raise HTTPException(status_code=500, detail="Receipt preparation failed") from None
        return PreparedReceiptResponse(
            pending_receipt_id=pending.pending_receipt_id,
            analysis=to_receipt_analysis_response(pending.analysis),
            duplicate_status=pending.duplicate_status, duplicate_reason=pending.duplicate_reason,
        )
    finally:
        file.file.close()


@app.get("/receipts/pending/{pending_id}", response_model=PreparedReceiptResponse)
def pending_receipt(pending_id: str, user_id: int = Depends(get_current_user_id)):
    import api_receipt_lifecycle

    pending = api_receipt_lifecycle.get_api_pending_receipt(user_id, pending_id)
    if pending is None:
        raise HTTPException(status_code=404, detail="Pending receipt not found")
    return PreparedReceiptResponse(
        pending_receipt_id=pending.pending_receipt_id,
        analysis=to_receipt_analysis_response(pending.analysis),
        duplicate_status=pending.duplicate_status, duplicate_reason=pending.duplicate_reason,
    )


@app.delete('/receipts/pending/{pending_id}')
def cancel_pending_receipt(pending_id: str, user_id: int = Depends(get_current_user_id)):
    import api_receipt_lifecycle

    if not api_receipt_lifecycle.cancel_api_pending_receipt(
        user_id, pending_id, _RECEIPT_STORAGE_ROOT / str(user_id)
    ):
        raise HTTPException(status_code=404, detail='Pending receipt not found')
    return {'status': 'ok'}


@app.post("/receipts/pending/{pending_id}/confirm", response_model=ConfirmReceiptResponse, response_model_exclude_none=True)
def confirm_pending_receipt(pending_id: str, request: ConfirmReceiptRequest,
                            user_id: int = Depends(get_current_user_id)):
    import api_receipt_lifecycle as lifecycle
    from db import ReceiptItemsUnavailableError
    from receipt_models import ReceiptResult

    try:
        result = lifecycle.confirm_api_pending_receipt(
            user_id, pending_id, _RECEIPT_STORAGE_ROOT / str(user_id),
            ReceiptResult(**request.model_dump(exclude={"confirm_duplicate"})),
            confirm_duplicate=request.confirm_duplicate, enforce_account_currency=True,
        )
        return ConfirmReceiptResponse(**result)
    except HTTPException:
        raise
    except lifecycle.PendingReceiptUnavailableError:
        raise HTTPException(404, detail="Pending receipt not found") from None
    except lifecycle.PendingReceiptConflictError:
        raise HTTPException(409, detail="Pending receipt already confirmed with different data") from None
    except lifecycle.PendingReceiptBusyError:
        raise HTTPException(409, detail="Pending receipt confirmation in progress") from None
    except lifecycle.InvalidReceiptConfirmationError:
        raise HTTPException(422, detail="Invalid receipt fields") from None
    except ReceiptItemsUnavailableError:
        raise HTTPException(503, detail="Receipt confirmation temporarily unavailable. Please retry.",
                            headers={"Retry-After": "60"}) from None
    except Exception:
        raise HTTPException(500, detail="Receipt confirmation failed") from None


@app.patch("/expenses/{expense_id}", response_model=ExpenseResponse)
def update_expense(expense_id: int, request: UpdateExpenseRequest,
                   user_id: int = Depends(get_current_user_id)):
    import api_expense_service as service

    try:
        expense = service.update_api_expense(
            user_id, expense_id, **request.model_dump(exclude_unset=True))
    except service.ExpenseNotFoundError:
        raise HTTPException(404, detail="Expense not found") from None
    except service.ExpenseValidationError:
        raise HTTPException(422, detail="Invalid expense fields") from None
    except service.ExpenseUpdateConflictError:
        raise HTTPException(409, detail="Expense was modified concurrently") from None
    return ExpenseResponse.model_validate(expense, from_attributes=True)


@app.delete("/expenses/{expense_id}", response_model=DeleteExpenseResponse)
def delete_expense(expense_id: int, user_id: int = Depends(get_current_user_id)):
    import api_expense_service as service

    status = "ok"
    try:
        result = service.delete_api_expense(
            user_id, expense_id, _RECEIPT_STORAGE_ROOT / str(user_id))
    except service.ExpenseNotFoundError:
        raise HTTPException(404, detail="Expense not found") from None
    except service.ExpenseUpdateConflictError:
        raise HTTPException(409, detail="Expense was modified concurrently") from None
    except service.ExpenseValidationError:
        raise HTTPException(422, detail="Invalid expense deletion request") from None
    except service.ExpenseFileCleanupError as exc:
        status = "partial"
        result = exc.result
    except Exception:
        raise HTTPException(500, detail="Expense deletion failed") from None
    return DeleteExpenseResponse(status=status, expense_deleted=result.expense_deleted,
                                 file_deleted=result.file_deleted)


@app.post("/expenses", status_code=201, response_model=ExpenseResponse)
def create_expense(request: CreateExpenseRequest, user_id: int = Depends(get_current_user_id)):
    import api_expense_service as service

    require_account_currency(user_id)
    try:
        expense = service.create_api_expense(user_id, **request.model_dump())
    except service.ExpenseDuplicateError:
        raise HTTPException(409, detail="Possible duplicate expense") from None
    except service.ExpenseValidationError:
        raise HTTPException(422, detail="Invalid manual expense fields") from None
    return ExpenseResponse.model_validate(expense, from_attributes=True)


@app.get("/categories", response_model=list[CategoryMetadata])
def categories():
    from categories import CANONICAL_CATEGORIES
    from i18n import CATEGORY_TRANSLATIONS

    return [CategoryMetadata(id=category, labels=CATEGORY_TRANSLATIONS[category])
            for category in CANONICAL_CATEGORIES]


@app.get("/receipts/pending", response_model=list[PreparedReceiptResponse])
def list_pending_receipts(user_id: int = Depends(get_current_user_id)):
    import api_receipt_lifecycle

    _cleanup_pending_best_effort(user_id)
    return [PreparedReceiptResponse(
        pending_receipt_id=pending.pending_receipt_id,
        analysis=to_receipt_analysis_response(pending.analysis),
        duplicate_status=pending.duplicate_status, duplicate_reason=pending.duplicate_reason,
    ) for pending in api_receipt_lifecycle.list_api_pending_receipts(user_id)]


@app.exception_handler(RequestValidationError)
async def registration_request_validation_error(request, exc):
    # Pydantic errors can echo input values, including verification credentials.
    if request.url.path == '/auth/login':
        return JSONResponse(status_code=422, content={'detail': 'Invalid login fields'})
    if request.url.path.startswith('/auth/email/'):
        return JSONResponse(status_code=422, content={'detail': 'Invalid email confirmation fields'})
    if request.url.path in ('/auth/register/start', '/auth/register/verify'):
        return JSONResponse(status_code=422, content={'detail': 'Invalid registration fields'})
    if request.url.path in ('/auth/password-reset/start', '/auth/password-reset/verify'):
        return JSONResponse(status_code=422, content={'detail': 'Invalid password reset fields'})
    return await request_validation_exception_handler(request, exc)


@app.post('/auth/register/start', response_model=RegistrationStartResponse)
def registration_start(request: RegistrationStartRequest, http_request: Request):
    import api_registration_service as registration
    from api_auth import admit_auth_account
    admit_auth_account("registration", request.email)
    try:
        result = registration.start_registration(request.email)
        return RegistrationStartResponse(challenge_id=result.challenge_id,
                                         expires_in=result.expires_in, resend_after=result.resend_after)
    except registration.RegistrationValidationError:
        raise HTTPException(422, 'Invalid registration fields') from None
    except registration.RegistrationEmailExistsError:
        import secrets
        return RegistrationStartResponse(challenge_id=secrets.token_urlsafe(32),
                                         expires_in=registration.REGISTRATION_TTL_SECONDS,
                                         resend_after=registration.REGISTRATION_RESEND_SECONDS)
    except registration.RegistrationRateLimitError:
        raise HTTPException(429, 'Too many registration attempts', headers={'Retry-After': '60'}) from None
    except registration.RegistrationDeliveryError:
        raise HTTPException(503, 'Verification email could not be sent') from None
    except Exception:
        raise HTTPException(500, 'Registration could not be completed') from None


@app.post('/auth/register/verify', response_model=RegistrationVerifyResponse)
def registration_verify(request: RegistrationVerifyRequest):
    import api_registration_service as registration

    try:
        result = registration.verify_registration(
            request.challenge_id, request.code, request.name, request.password)
        return RegistrationVerifyResponse(status=result.status)
    except registration.RegistrationValidationError:
        raise HTTPException(422, 'Invalid registration fields') from None
    except registration.RegistrationChallengeError:
        raise HTTPException(400, 'Registration challenge is invalid or expired') from None
    except registration.RegistrationCodeError:
        raise HTTPException(400, 'Invalid verification code') from None
    except registration.RegistrationEmailExistsError:
        raise HTTPException(409, 'Email already registered') from None
    except Exception:
        raise HTTPException(500, 'Registration could not be completed') from None


@app.post('/auth/password-reset/start', response_model=PasswordResetStartResponse)
def password_reset_start(request: PasswordResetStartRequest):
    import api_password_reset_service as service
    from api_auth import admit_auth_account
    admit_auth_account("reset", request.email)

    try:
        result = service.start_password_reset(request.email)
        return PasswordResetStartResponse(challenge_id=result.challenge_id, expires_in=result.expires_in)
    except service.PasswordResetValidationError:
        raise HTTPException(422, 'Invalid password reset fields') from None
    except service.PasswordResetRateLimitError:
        raise HTTPException(429, 'Too many password reset attempts', headers={'Retry-After': '900'}) from None
    except Exception:
        raise HTTPException(500, 'Password reset could not be completed') from None


@app.post('/auth/password-reset/verify', response_model=PasswordResetVerifyResponse)
def password_reset_verify(request: PasswordResetVerifyRequest):
    import api_password_reset_service as service

    try:
        result = service.verify_password_reset(request.challenge_id, request.code, request.new_password)
        return PasswordResetVerifyResponse(status=result.status)
    except service.PasswordResetValidationError:
        raise HTTPException(422, 'Invalid password reset fields') from None
    except service.PasswordResetRateLimitError:
        raise HTTPException(429, 'Too many password reset attempts', headers={'Retry-After': '900'}) from None
    except service.PasswordResetChallengeError:
        raise HTTPException(400, 'Password reset challenge is invalid or expired') from None
    except service.PasswordResetCodeError:
        raise HTTPException(400, 'Password reset challenge is invalid or expired') from None
    except Exception:
        raise HTTPException(500, 'Password reset could not be completed') from None


@app.get('/expenses/{expense_id}/receipt')
def expense_receipt(expense_id: int, user_id: int = Depends(get_current_user_id)):
    import api_expense_service as service
    from fastapi.responses import Response

    try:
        image = service.get_api_expense_receipt(
            user_id, expense_id, _RECEIPT_STORAGE_ROOT / str(user_id))
        return Response(content=image.content, media_type=image.media_type,
                        headers={'Content-Disposition': 'inline', 'Cache-Control': 'no-store',
                                 'X-Content-Type-Options': 'nosniff'})
    except service.ReceiptImageNotFoundError:
        raise HTTPException(404, 'Receipt image not found') from None
    except Exception:
        raise HTTPException(500, 'Receipt image could not be retrieved') from None


@app.delete('/auth/account')
def delete_account(http_request: Request, user_id: int = Depends(get_current_user_id)):
    # No client-supplied IDs or ignored destructive input.
    if (http_request.query_params or http_request.headers.get('content-length', '0') != '0'
            or http_request.headers.get('transfer-encoding')):
        raise HTTPException(422, 'Account deletion takes no parameters')
    from api_account_service import delete_current_account
    return delete_current_account(user_id, _RECEIPT_STORAGE_ROOT)
