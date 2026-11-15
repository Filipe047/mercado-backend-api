from datetime import date
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.entities import BarcodeRecord, Customer, MonthlyDemand, Product, ProductCategory, Purchase, PurchaseItem, StockMovement, StockRecord, Supplier

CATEGORIES = [
    "Mercearia", "Bebidas", "Laticínios e Derivados", "Padaria e Pastelaria",
    "Carnes e Aves", "Peixes e Mariscos", "Frutas", "Legumes e Verduras",
    "Congelados", "Enlatados e Conservas", "Massas e Cereais", "Arroz e Feijão",
    "Óleos e Gorduras", "Temperos e Condimentos", "Doces e Chocolates",
    "Bolachas e Biscoitos", "Snacks e Aperitivos", "Produtos de Higiene Pessoal",
    "Produtos de Higiene Oral", "Produtos de Limpeza", "Produtos para Lavandaria",
    "Produtos para Casa", "Produtos para Bebés", "Produtos de Papelaria",
    "Produtos para Animais", "Tabaco e Acessórios", "Produtos de Saúde e Bem-estar",
    "Utilidades Domésticas",
]

CUSTOMERS = [
    ("CLI-0248", "CART-0248", "Ana Martins", "ana.martins@example.com", "+00 000 000 248", "2023-04-12", 48260, 18, "Mercearia", "Ativo"),
    ("CLI-0192", "CART-0192", "Miguel Costa", "miguel.costa@example.com", "+00 000 000 192", "2022-11-06", 63780, 24, "Laticínios", "Ativo"),
    ("CLI-0317", "CART-0317", "Sofia Almeida", "sofia.almeida@example.com", "+00 000 000 317", "2024-01-22", 28930, 11, "Frescos", "Novo"),
    ("CLI-0086", "CART-0086", "João Ferreira", "joao.ferreira@example.com", "+00 000 000 086", "2021-08-14", 89450, 37, "Bebidas", "Ativo"),
    ("CLI-0421", "CART-0421", "Beatriz Nunes", "beatriz.nunes@example.com", "+00 000 000 421", "2025-03-09", 15780, 6, "Padaria", "Novo"),
    ("CLI-0154", "CART-0154", "Tomás Rocha", "tomas.rocha@example.com", "+00 000 000 154", "2023-09-27", 36420, 15, "Mercearia", "Ativo"),
    ("CLI-0363", "CART-0363", "Inês Carvalho", "ines.carvalho@example.com", "+00 000 000 363", "2024-06-10", 22110, 9, "Frescos", "Ativo"),
    ("CLI-0279", "CART-0279", "Rui Sousa", "rui.sousa@example.com", "+00 000 000 279", "2023-12-03", 41890, 16, "Bebidas", "Ativo"),
]
PRODUCTS = [
    ("PRD-101", "Arroz agulha", "Mercearia", 680, "1 kg", "▧", "sand", 84, 30, "un", "5601000000101"),
    ("PRD-102", "Leite meio-gordo", "Laticínios", 520, "1 L", "◒", "blue", 18, 24, "un", "5601000000102"),
    ("PRD-103", "Pão de forma", "Padaria", 740, "un", "◉", "peach", 46, 20, "un", "5601000000103"),
    ("PRD-104", "Tomate maduro", "Frescos", 390, "kg", "●", "rose", 11, 16, "kg", "5601000000104"),
    ("PRD-105", "Azeite virgem", "Mercearia", 1850, "750 ml", "◍", "olive", 32, 12, "un", "5601000000105"),
    ("PRD-106", "Iogurte natural", "Laticínios", 280, "125 g", "◒", "lavender", 8, 18, "un", "5601000000106"),
    ("PRD-107", "Banana", "Frescos", 320, "kg", "⌒", "yellow", 22, 20, "kg", "5601000000107"),
    ("PRD-108", "Café moído", "Bebidas", 1240, "250 g", "◉", "coffee", 14, 10, "un", "5601000000108"),
    ("PRD-109", "Massa esparguete", "Mercearia", 450, "500 g", "〰", "mint", 63, 24, "un", "5601000000109"),
    ("PRD-110", "Sumo de laranja", "Bebidas", 890, "1 L", "◉", "orange", 27, 15, "un", "5601000000110"),
]
SUPPLIERS = [
    ("FOR-021", "Armazéns do Vale", "Mercearia", "+00 000 000 021", "pedidos@armazens.example.com", 2, True),
    ("FOR-018", "Laticínios Serra", "Laticínios", "+00 000 000 018", "comercial@serra.example.com", 1, True),
    ("FOR-024", "Padaria Horizonte", "Padaria", "+00 000 000 024", "entregas@horizonte.example.com", 1, True),
    ("FOR-009", "Distribuidora Central", "Bebidas e mercearia", "+00 000 000 009", "vendas@central.example.com", 3, True),
    ("FOR-032", "Café do Campo", "Bebidas", "+00 000 000 032", "apoio@cafedocampo.example.com", 4, True),
]
PURCHASES = [
    ("CX-84019", "CLI-0192", "2026-11-12", "10:42", [("PRD-101", 2), ("PRD-102", 1), ("PRD-108", 1)], 3120),
    ("CX-84018", "CLI-0248", "2026-11-12", "10:37", [("PRD-103", 1), ("PRD-104", 2)], 1520),
    ("CX-84017", "CLI-0086", "2026-11-12", "10:31", [("PRD-105", 1), ("PRD-110", 2)], 3630),
    ("CX-84016", "CLI-0317", "2026-11-12", "10:18", [("PRD-106", 4), ("PRD-107", 1)], 1440),
    ("CX-84015", "CLI-0154", "2026-11-12", "10:06", [("PRD-109", 3), ("PRD-102", 2)], 2390),
    ("CX-84014", "CLI-0421", "2026-11-12", "09:52", [("PRD-101", 1), ("PRD-103", 2)], 2160),
    ("CX-84013", "CLI-0363", "2026-11-12", "09:48", [("PRD-104", 1), ("PRD-106", 2)], 950),
    ("CX-84012", "CLI-0279", "2026-11-12", "09:34", [("PRD-108", 1), ("PRD-110", 1)], 2130),
    ("CX-84011", "CLI-0248", "2026-11-11", "18:26", [("PRD-101", 1), ("PRD-105", 1)], 2530),
    ("CX-84010", "CLI-0192", "2026-11-11", "18:10", [("PRD-102", 3), ("PRD-103", 1)], 2300),
    ("CX-84009", "CLI-0086", "2026-11-11", "17:55", [("PRD-109", 2), ("PRD-110", 1)], 1790),
    ("CX-84008", "CLI-0317", "2026-11-11", "17:42", [("PRD-104", 3), ("PRD-107", 2)], 1810),
]
MOVEMENTS = [
    ("ENT-0918", "PRD-101", 60, "2026-11-11", "Armazéns do Vale", None, "Entrada"),
    ("ENT-0917", "PRD-105", 24, "2026-11-10", "Distribuidora Central", None, "Entrada"),
    ("ENT-0916", "PRD-103", 35, "2026-11-10", "Padaria Horizonte", None, "Entrada"),
    ("ENT-0915", "PRD-108", 18, "2026-11-09", "Café do Campo", None, "Entrada"),
    ("ENT-0914", "PRD-102", 40, "2026-11-08", "Laticínios Serra", None, "Entrada"),
    ("PER-0314", "PRD-104", 3, "2026-11-11", None, "Dano no transporte", "Perda"),
    ("PER-0313", "PRD-106", 2, "2026-11-10", None, "Validade", "Perda"),
    ("PER-0312", "PRD-107", 1, "2026-11-09", None, "Dano na exposição", "Perda"),
    ("DEV-0142", "PRD-102", 1, "2026-11-11", None, "Embalagem danificada", "Devolução"),
    ("DEV-0141", "PRD-105", 2, "2026-11-10", None, "Devolução ao fornecedor", "Devolução"),
    ("DEV-0140", "PRD-101", 1, "2026-11-08", None, "Devolução de cliente", "Devolução"),
]
MONTH_KEYS = ["2025-11", "2025-12", "2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10"]
SEASONALITY = [1.12, 1.20, 0.94, 0.92, 0.98, 1.00, 1.04, 1.02, 1.08, 1.04, 1.10, 1.24]
DEMAND_PROFILES = {"PRD-101": (132, .34), "PRD-102": (104, .38), "PRD-103": (96, .27), "PRD-104": (86, .22), "PRD-105": (38, .42), "PRD-106": (74, .31), "PRD-107": (91, .20), "PRD-108": (58, .39), "PRD-109": (112, .35), "PRD-110": (67, .24)}

def seed_product_categories(db: Session) -> None:
    for position, name in enumerate(CATEGORIES):
        row = db.get(ProductCategory, name)
        if row is None:
            db.add(ProductCategory(name=name, position=position))
        elif row.position != position:
            row.position = position
    db.commit()

def seed_database(db: Session) -> bool:
    if db.scalar(select(Product.id).limit(1)) is not None:
        return False
    db.add_all([Customer(id=i, card_id=card, name=name, email=email, phone=phone, since=date.fromisoformat(since), spend=Decimal(spend), visits=visits, favorite=favorite, status=status) for i, card, name, email, phone, since, spend, visits, favorite, status in CUSTOMERS])
    db.add_all([Supplier(id=i, name=name, category=category, contact=contact, email=email, lead_time=lead, active=active) for i, name, category, contact, email, lead, active in SUPPLIERS])
    supplier_by_name = {name: i for i, name, *_ in SUPPLIERS}
    prices = {}
    for pid, name, category, price, unit, icon, tone, on_hand, minimum, stock_unit, barcode in PRODUCTS:
        prices[pid] = Decimal(price)
        product = Product(id=pid, name=name, category=category, price=Decimal(price), unit=unit, icon=icon, tone=tone)
        product.stock = StockRecord(on_hand=on_hand, minimum=minimum, unit=stock_unit)
        product.barcode = BarcodeRecord(code=barcode)
        monthly = []
        base, registered_share = DEMAND_PROFILES[pid]
        for index, month in enumerate(MONTH_KEYS):
            month_number = int(month[5:7]) - 1
            noise = .94 + ((index * 7 + ord(pid[4])) % 13) / 100
            total = max(1, round(base * SEASONALITY[month_number] * noise))
            registered = round(total * registered_share)
            monthly.append(MonthlyDemand(month=month, registered_units=registered, visitor_units=total - registered, source="demo-synthetic"))
        product.monthly_demand = monthly
        db.add(product)
    db.flush()
    db.add_all([Purchase(id=pid, customer_id=customer_id, date=date.fromisoformat(day), time=time, total=Decimal(total), channel="Loja", status="Concluída", items=[PurchaseItem(product_id=product_id, quantity=quantity, price=prices[product_id]) for product_id, quantity in items]) for pid, customer_id, day, time, items, total in PURCHASES])
    db.add_all([StockMovement(id=mid, product_id=pid, quantity=qty, date=date.fromisoformat(day), supplier_id=supplier_by_name.get(supplier_name) if supplier_name else None, supplier_name=supplier_name, reason=reason, type=kind) for mid, pid, qty, day, supplier_name, reason, kind in MOVEMENTS])
    db.commit()
    return True
