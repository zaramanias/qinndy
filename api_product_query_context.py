"""Internal dependency adapter only; no route registration or public request DTO."""
from typing import Annotated
from fastapi import Depends
from api_auth import get_current_user_id
from assistant_foundation.product_query_service import ProductQueryService


def get_product_query_service(user_id: Annotated[int,Depends(get_current_user_id)]):
    # user_id is provided by existing authenticated backend dependency, not JSON/tool args.
    import db
    return ProductQueryService._from_authenticated_user(user_id,db.DB_PATH)
