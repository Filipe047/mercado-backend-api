from datetime import date, datetime, timezone
from uuid import uuid4
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload
from fastapi import HTTPException
from app.models.entities import BarcodeRecord, Product, ProductCategory, StockMovement, StockRecord, Supplier
from app.schemas.contracts import ProductCreate, ProductUpdate, StockMovementCreate, StockUpdate

def list_product_categories(db: Session) -> list[str]:
    rows = db.scalars(select(ProductCategory).order_by(ProductCategory.position)).all()
    return [row.name for row in rows]

def _validate_product_category(db: Session, category: str | None) -> None:
    if category is None or db.get(ProductCategory, category) is None:
        raise HTTPException(422, "Categoria de produto desconhecida")

def list_products(db: Session, q: str | None = None, category: str | None = None, active: bool = True) -> list[Product]:
    stmt = select(Product).where(Product.active.is_(active)).order_by(Product.id).options(joinedload(Product.stock), joinedload(Product.barcode))
    if q:
        term = f"%{q.strip()}%"
        stmt = stmt.where(or_(Product.id.ilike(term), Product.name.ilike(term), Product.category.ilike(term)))
    if category:
        stmt = stmt.where(Product.category.ilike(category.strip()))
    return list(db.scalars(stmt).unique().all())

def get_product(db: Session, product_id: str) -> Product:
    product = db.scalar(select(Product).where(Product.id == product_id).options(joinedload(Product.stock), joinedload(Product.barcode)))
    if not product:
        raise HTTPException(404, "Produto não encontrado")
    return product

def create_product(db: Session, data: ProductCreate) -> Product:
    _validate_product_category(db, data.category)
    rows = db.scalars(select(Product.id)).all()
    largest = max((int(pid.rsplit("-", 1)[-1]) for pid in rows if pid.rsplit("-", 1)[-1].isdigit()), default=100)
    product_id = f"PRD-{largest + 1}"
    barcode = data.barcode or f"789000{str(largest + 1).zfill(7)}"
    if db.get(BarcodeRecord, barcode):
        raise HTTPException(409, "Este código de barras já está associado a outro produto")
    product = Product(id=product_id, name=data.name.strip(), category=data.category.strip(), price=data.price, unit=data.unit.strip(), icon="□", tone="mint", active=True, image_url=str(data.image_url) if data.image_url is not None else None, nutrition_serving_size=data.nutrition_serving_size,
        nutrition_energy_kcal=data.nutrition_energy_kcal, nutrition_protein_g=data.nutrition_protein_g,
        nutrition_carbs_g=data.nutrition_carbs_g, nutrition_fat_g=data.nutrition_fat_g,
        nutrition_fiber_g=data.nutrition_fiber_g, nutrition_source=data.nutrition_source,
        nutrition_verified=data.nutrition_verified,
        nutrition_verified_at=datetime.now(timezone.utc) if data.nutrition_verified else None)
    product.stock = StockRecord(on_hand=data.on_hand, minimum=data.minimum, unit=data.unit.strip())
    product.barcode = BarcodeRecord(code=barcode)
    db.add(product)
    db.commit()
    return get_product(db, product_id)

def update_product(db: Session, product_id: str, data: ProductUpdate) -> Product:
    product = get_product(db, product_id)
    values = data.model_dump(exclude_unset=True)
    if "category" in values:
        _validate_product_category(db, values["category"])
    if values.get("image_url") is not None:
        values["image_url"] = str(values["image_url"])
    nutrition_keys = {
        "nutrition_serving_size", "nutrition_energy_kcal", "nutrition_protein_g",
        "nutrition_carbs_g", "nutrition_fat_g", "nutrition_fiber_g", "nutrition_source",
    }
    if any(key in values for key in nutrition_keys) and values.get("nutrition_verified") is not True:
        values["nutrition_verified"] = False
        values["nutrition_verified_at"] = None
    elif values.get("nutrition_verified") is True:
        values["nutrition_verified_at"] = datetime.now(timezone.utc)
    elif values.get("nutrition_verified") is False:
        values["nutrition_verified_at"] = None
    for key, value in values.items():
        setattr(product, key, value)
    db.commit()
    return get_product(db, product_id)

def deactivate_product(db: Session, product_id: str) -> None:
    product = get_product(db, product_id)
    product.active = False
    db.commit()

def list_stock(db: Session, below_minimum: bool | None = None) -> list[StockRecord]:
    stmt = select(StockRecord).join(Product).where(Product.active.is_(True)).order_by(StockRecord.product_id)
    if below_minimum is True:
        stmt = stmt.where(StockRecord.on_hand <= StockRecord.minimum)
    elif below_minimum is False:
        stmt = stmt.where(StockRecord.on_hand > StockRecord.minimum)
    return list(db.scalars(stmt).all())

def get_stock(db: Session, product_id: str) -> StockRecord:
    record = db.get(StockRecord, product_id)
    if not record:
        raise HTTPException(404, "Registo de stock não encontrado")
    return record

def update_stock(db: Session, product_id: str, data: StockUpdate) -> StockRecord:
    record = get_stock(db, product_id)
    previous = record.on_hand
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(record, key, value)
    db.commit()
    db.refresh(record)
    if previous == 0 and record.on_hand > 0:
        from app.services.notifications import notify_restock_transition
        notify_restock_transition(db, product_id, f"stock-patch-{uuid4().hex}")
    return record

def list_barcodes(db: Session) -> list[BarcodeRecord]:
    return list(db.scalars(select(BarcodeRecord).order_by(BarcodeRecord.product_id)).all())

def find_barcode(db: Session, code: str) -> BarcodeRecord:
    record = db.get(BarcodeRecord, code)
    if not record:
        raise HTTPException(404, "Código de barras não encontrado")
    return record

def movement_out(row: StockMovement) -> dict:
    return {"id": row.id, "productId": row.product_id, "quantity": row.quantity, "date": row.date, "supplier": row.supplier_name, "reason": row.reason, "type": row.type}

def list_movements(db: Session, product_id: str | None = None) -> list[StockMovement]:
    stmt = select(StockMovement).order_by(StockMovement.date.desc(), StockMovement.id.desc())
    if product_id:
        stmt = stmt.where(StockMovement.product_id == product_id)
    return list(db.scalars(stmt).all())

def create_movement(db: Session, data: StockMovementCreate) -> StockMovement:
    product = get_product(db, data.product_id)
    stock = get_stock(db, data.product_id)
    supplier = db.get(Supplier, data.supplier_id) if data.supplier_id else None
    if data.supplier_id and not supplier:
        raise HTTPException(404, "Fornecedor não encontrado")
    supplier_name = data.supplier or (supplier.name if supplier else None)
    previous = stock.on_hand
    if data.type == "Entrada":
        stock.on_hand += data.quantity
    elif data.type == "Perda":
        if stock.on_hand < data.quantity:
            raise HTTPException(409, "Stock insuficiente para registar esta perda")
        stock.on_hand -= data.quantity
    else:
        # A devolução de cliente regressa ao inventário; as restantes saídas vão para fornecedor/baixa.
        is_customer_return = "cliente" in (data.reason or "").casefold()
        if is_customer_return:
            stock.on_hand += data.quantity
        else:
            if stock.on_hand < data.quantity:
                raise HTTPException(409, "Stock insuficiente para esta devolução/saída")
            stock.on_hand -= data.quantity
    movement_id = data.id or f"MOV-{date.today():%y%m%d}-{len(list_movements(db)) + 1:04d}"
    if db.get(StockMovement, movement_id):
        raise HTTPException(409, "Já existe um movimento com este identificador")
    row = StockMovement(id=movement_id, product_id=product.id, quantity=data.quantity, date=data.date or date.today(), supplier_id=supplier.id if supplier else None, supplier_name=supplier_name, reason=data.reason, type=data.type)
    db.add(row)
    db.commit()
    db.refresh(row)
    if previous == 0 and stock.on_hand > 0 and (data.type == "Entrada" or (data.type == "Devolução" and "cliente" in (data.reason or "").casefold())):
        from app.services.notifications import notify_restock_transition
        notify_restock_transition(db, product.id, row.id)
    return row
