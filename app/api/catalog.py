from typing import Annotated
from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session
from app.api.dependencies import AdminUser
from app.db.session import get_db
from app.schemas.contracts import BarcodeOut, ProductCreate, ProductOut, ProductUpdate, StockMovementCreate, StockMovementOut, StockOut, StockUpdate
from app.services.catalog import create_movement, create_product, deactivate_product, find_barcode, get_product, get_stock, list_barcodes, list_movements, list_product_categories, list_products, list_stock, movement_out, update_product, update_stock

router = APIRouter(tags=["Produtos", "Stock e códigos de barras"])
DB = Annotated[Session, Depends(get_db)]

@router.get("/products/categories", response_model=list[str])
def product_categories(db: DB, admin: AdminUser):
    return list_product_categories(db)

@router.get("/products", response_model=list[ProductOut])
def products(db: DB, admin: AdminUser, q: str | None = None, category: str | None = None, active: bool = True):
    return list_products(db, q=q, category=category, active=active)

@router.get("/products/{productId}", response_model=ProductOut)
def product(productId: str, db: DB, admin: AdminUser):
    return get_product(db, productId)

@router.post("/products", response_model=ProductOut, status_code=201)
def create(payload: ProductCreate, db: DB, admin: AdminUser):
    return create_product(db, payload)

@router.patch("/products/{productId}", response_model=ProductOut)
def patch_product(productId: str, payload: ProductUpdate, db: DB, admin: AdminUser):
    return update_product(db, productId, payload)

@router.delete("/products/{productId}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product(productId: str, db: DB, admin: AdminUser):
    deactivate_product(db, productId)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

@router.get("/barcodes", response_model=list[BarcodeOut])
def barcodes(db: DB, admin: AdminUser):
    return list_barcodes(db)

@router.get("/barcodes/{code}", response_model=BarcodeOut)
def barcode(code: str, db: DB, admin: AdminUser):
    return find_barcode(db, code)

@router.get("/stock", response_model=list[StockOut])
def stock(db: DB, admin: AdminUser, below_minimum: bool | None = Query(None, alias="belowMinimum")):
    return list_stock(db, below_minimum)

@router.get("/stock/movements", response_model=list[StockMovementOut])
def stock_movements(db: DB, admin: AdminUser, product_id: str | None = Query(None, alias="productId")):
    return [movement_out(row) for row in list_movements(db, product_id)]

@router.post("/stock/movements", response_model=StockMovementOut, status_code=201)
def add_stock_movement(payload: StockMovementCreate, db: DB, admin: AdminUser):
    return movement_out(create_movement(db, payload))

@router.get("/stock/{productId}", response_model=StockOut)
def product_stock(productId: str, db: DB, admin: AdminUser):
    return get_stock(db, productId)

@router.patch("/stock/{productId}", response_model=StockOut)
def patch_stock(productId: str, payload: StockUpdate, db: DB, admin: AdminUser):
    return update_stock(db, productId, payload)
