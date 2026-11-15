from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
import random

OUT = Path('/home/ubuntu/mercadodb_expanded_seed.sql')
R = random.Random(20261114)

# Dados adicionais: são explicitamente DEMO-SYNTHETIC para testes da IA, não vendas reais.
NEW_CUSTOMERS = []
first_names = ['Carlos', 'Marta', 'Pedro', 'Carla', 'Daniel', 'Helena', 'Paulo', 'Lúcia', 'Rafael', 'Diana', 'Manuel', 'Sara', 'Bruno', 'Cláudia', 'Nuno', 'Patrícia', 'Edson', 'Teresa', 'André', 'Madalena', 'Gerson', 'Ângela', 'Nelson', 'Vera', 'Jorge', 'Célia', 'Mateus', 'Sónia', 'Hélder', 'Rita']
last_names = ['Silva', 'Pereira', 'Gomes', 'Lopes', 'Mendes', 'Pinto', 'Santos', 'Baptista', 'Matos', 'Correia']
favorites = ['Mercearia', 'Bebidas', 'Laticínios', 'Padaria', 'Frescos']
for i in range(30):
    n = 501 + i
    name = f'{first_names[i]} {last_names[i % len(last_names)]}'
    NEW_CUSTOMERS.append((f'CLI-{n:04d}', f'CART-{n:04d}', name, f'cliente{n}@demo.example.com', f'+244 923 {100000+i:06d}', date(2024, 1 + (i % 12), 1 + (i % 27)), favorites[i % len(favorites)]))

NEW_PRODUCTS = [
    ('PRD-113', 'Feijão vermelho', 'Arroz e Feijão', 760, '1 kg', '▧', 'brown', 'un', 38, 18, '7890000000113'),
    ('PRD-114', 'Farinha de milho', 'Massas e Cereais', 540, '1 kg', '〰', 'yellow', 'un', 42, 20, '7890000000114'),
    ('PRD-115', 'Frango congelado', 'Congelados', 2650, 'kg', '◆', 'rose', 'kg', 25, 12, '7890000000115'),
    ('PRD-116', 'Cebola', 'Legumes e Verduras', 280, 'kg', '●', 'cream', 'kg', 34, 18, '7890000000116'),
    ('PRD-117', 'Detergente líquido', 'Produtos de Limpeza', 690, '750 ml', '◐', 'mint', 'un', 29, 12, '7890000000117'),
    ('PRD-118', 'Papel higiénico', 'Produtos para Casa', 1850, 'pack 4', '▤', 'white', 'un', 31, 14, '7890000000118'),
    ('PRD-119', 'Chocolate de leite', 'Doces e Chocolates', 980, '100 g', '■', 'cocoa', 'un', 44, 16, '7890000000119'),
    ('PRD-120', 'Água mineral', 'Bebidas', 350, '1,5 L', '◉', 'blue', 'un', 70, 30, '7890000000120'),
]
ALL_PRODUCTS = {
    'PRD-101': ('Arroz agulha', 'Mercearia', 680, 'un'), 'PRD-102': ('Leite meio-gordo', 'Laticínios e Derivados', 520, 'un'),
    'PRD-103': ('Pão de forma', 'Padaria e Pastelaria', 740, 'un'), 'PRD-104': ('Tomate maduro', 'Frutas', 390, 'kg'),
    'PRD-105': ('Azeite virgem', 'Mercearia', 1850, 'un'), 'PRD-106': ('Iogurte natural', 'Laticínios e Derivados', 280, 'un'),
    'PRD-107': ('Banana', 'Frutas', 320, 'kg'), 'PRD-108': ('Café moído', 'Bebidas', 1240, 'un'),
    'PRD-109': ('Massa esparguete', 'Mercearia', 450, 'un'), 'PRD-110': ('Sumo de laranja', 'Bebidas', 890, 'un'),
    'PRD-111': ('Arroz doce', 'Doces e Chocolates', 1500, 'un'), 'PRD-112': ('Arroz doce premium', 'Doces e Chocolates', 2500, 'un'),
}
for pid, name, cat, price, unit, *_ in NEW_PRODUCTS:
    ALL_PRODUCTS[pid] = (name, cat, price, unit)

SUPPLIERS = [
    ('FOR-033', 'AgroAlimentos Kwanza', 'Arroz e Feijão', '+244 222 000 033', 'pedidos@agrokwanza.demo', 5),
    ('FOR-034', 'Frescos do Kilamba', 'Frutas e legumes', '+244 222 000 034', 'vendas@frescoskilamba.demo', 2),
    ('FOR-035', 'Higiene & Lar Angola', 'Limpeza e casa', '+244 222 000 035', 'comercial@higienelar.demo', 4),
    ('FOR-036', 'Congelados do Atlântico', 'Congelados', '+244 222 000 036', 'entregas@atlantico.demo', 6),
]

def q(v):
    if v is None: return 'NULL'
    if isinstance(v, bool): return 'TRUE' if v else 'FALSE'
    if isinstance(v, (int, float, Decimal)): return str(v)
    if isinstance(v, datetime): return "TIMESTAMPTZ '%s'" % v.isoformat(sep=' ', timespec='seconds')
    if isinstance(v, date): return "DATE '%s'" % v.isoformat()
    s = str(v).replace("'", "''")
    return "'%s'" % s

def values(rows):
    return ',\n'.join('(' + ', '.join(q(x) for x in row) + ')' for row in rows)

sql = []
sql.append('-- Expansão DEMO-SYNTHETIC do mercadodb; gerada em 2026-11-14; idempotente.')
sql.append('-- Não representa vendas reais. Use para testar análises de comportamento, previsão e stock.')
sql.append('BEGIN;')

sql.append('''INSERT INTO public.suppliers (id,name,category,contact,email,lead_time,active) VALUES\n%s\nON CONFLICT (id) DO NOTHING;''' % values([(a,b,c,d,e,f,True) for a,b,c,d,e,f in SUPPLIERS]))
sql.append('''INSERT INTO public.customers (id,card_id,name,email,phone,since,spend,visits,favorite,status,marketing_opt_in,marketing_consent_at) VALUES\n%s\nON CONFLICT (id) DO NOTHING;''' % values([(a,b,c,d,e,f,0,0,g,'Ativo',True,datetime(2025,1,1,tzinfo=timezone.utc)) for a,b,c,d,e,f,g in NEW_CUSTOMERS]))
sql.append('''INSERT INTO public.products (id,name,category,price,unit,icon,tone,active,image_url,nutrition_verified) VALUES\n%s\nON CONFLICT (id) DO NOTHING;''' % values([(a,b,c,d,e,f,g,True,None,False) for a,b,c,d,e,f,g,h,i,j,k in NEW_PRODUCTS]))
sql.append('''INSERT INTO public.barcodes (code,product_id) VALUES\n%s\nON CONFLICT (code) DO NOTHING;''' % values([(x[-1], x[0]) for x in NEW_PRODUCTS]))
sql.append('''INSERT INTO public.stock (product_id,on_hand,minimum,unit) VALUES\n%s\nON CONFLICT (product_id) DO NOTHING;''' % values([(x[0],x[8],x[9],x[7]) for x in NEW_PRODUCTS]))

# 24 meses de série histórica para os produtos novos; os produtos originais já têm 12 meses.
season = {1:1.12,2:1.20,3:.94,4:.92,5:.98,6:1.00,7:1.04,8:1.02,9:1.08,10:1.04,11:1.10,12:1.24}
profiles = {'PRD-113':(92,.28),'PRD-114':(74,.22),'PRD-115':(58,.18),'PRD-116':(65,.16),'PRD-117':(44,.34),'PRD-118':(52,.30),'PRD-119':(47,.26),'PRD-120':(110,.25)}
demand = []
for pid, (base, share) in profiles.items():
    for year, month in [(2024,m) for m in range(11,13)] + [(2025,m) for m in range(1,13)] + [(2026,m) for m in range(1,11)]:
        idx = year * 12 + month
        noise = .94 + ((idx + int(pid[-1])) % 11) / 100
        total = max(1, round(base * season[month] * noise))
        reg = round(total * share)
        demand.append((f'{year:04d}-{month:02d}',pid,reg,total-reg,'demo-synthetic'))
sql.append('''INSERT INTO public.monthly_demand (month,product_id,registered_units,visitor_units,source) VALUES\n%s\nON CONFLICT (month,product_id) DO NOTHING;''' % values(demand))

# 360 compras históricas (30 por mês), com afinidades repetíveis, basket size e variação de quantidades.
customer_ids = [f'CLI-{501+i:04d}' for i in range(30)] + ['CLI-0248','CLI-0192','CLI-0086','CLI-0317','CLI-0154','CLI-0363','CLI-0279','CLI-0421']
product_ids = list(ALL_PRODUCTS)
preference = {i: [(i*3+j*2) % len(product_ids) for j in range(7)] for i in range(len(customer_ids))}
purchases, items = [], []
for m_index, (year, month) in enumerate([(2025,m) for m in range(11,13)] + [(2026,m) for m in range(1,11)]):
    for d in range(1,31):
        if len(purchases) >= (m_index+1)*30: break
        idx = len(purchases)
        cid_i = (idx*7 + m_index*3) % len(customer_ids)
        cid = customer_ids[cid_i]
        day = min(d, 28)
        pid = f'DEMO-{year}{month:02d}-{idx:04d}'
        chosen = preference[cid_i][:2 + (idx % 3)]
        line_items = []
        total = 0
        for j, pindex in enumerate(chosen):
            prod = product_ids[(pindex + (m_index if j == 0 else 0)) % len(product_ids)]
            qty = 1 + ((idx + j + cid_i) % 3)
            price = ALL_PRODUCTS[prod][2]
            line_items.append((prod, qty, price))
            total += qty * price
        purchases.append((pid,cid,date(year,month,day),f'{8+(idx%12):02d}:{(idx*7)%60:02d}',total,'Loja','Concluída'))
        for prod, qty, price in line_items:
            items.append((pid,prod,qty,price))
sql.append('''INSERT INTO public.purchases (id,customer_id,date,"time",total,channel,status) VALUES\n%s\nON CONFLICT (id) DO NOTHING;''' % values(purchases))
sql.append('''INSERT INTO public.purchase_items (purchase_id,product_id,quantity,price) VALUES\n%s\nON CONFLICT (purchase_id,product_id) DO NOTHING;''' % values(items))

# Entradas, perdas e devoluções para dar sinais de lead time, ruptura e desperdício.
movs = []
for m_index, (year, month) in enumerate([(2025,m) for m in range(11,13)] + [(2026,m) for m in range(1,11)]):
    for p_index, prod in enumerate(product_ids):
        pid = f'MOV-DEMO-{year}{month:02d}-{p_index:03d}'
        supplier = SUPPLIERS[p_index % len(SUPPLIERS)][0] if prod.startswith('PRD-11') else None
        supplier_name = next((s[1] for s in SUPPLIERS if s[0] == supplier), None)
        qty = 25 + ((m_index*7 + p_index*5) % 45)
        movs.append((pid,prod,qty,date(year,month,3),supplier,supplier_name,'Reposição histórica','Entrada'))
        if (m_index + p_index) % 4 == 0:
            movs.append((f'{pid}-LOSS',prod,1+(p_index%3),date(year,month,18),None,None,'Quebra/validade','Perda'))
        if (m_index + p_index) % 9 == 0:
            movs.append((f'{pid}-RET',prod,1,date(year,month,24),None,None,'Devolução de cliente','Devolução'))
sql.append('''INSERT INTO public.stock_movements (id,product_id,quantity,date,supplier_id,supplier_name,reason,type) VALUES\n%s\nON CONFLICT (id) DO NOTHING;''' % values(movs))

# Mantém os agregados dos 30 clientes novos coerentes com as compras demo.
sql.append('''UPDATE public.customers c SET visits = x.visits, spend = x.spend\nFROM (SELECT customer_id, COUNT(*)::integer AS visits, COALESCE(SUM(total),0)::numeric(14,2) AS spend FROM public.purchases WHERE customer_id LIKE 'CLI-05%%' GROUP BY customer_id) x\nWHERE c.id=x.customer_id;''')
sql.append('COMMIT;')
OUT.write_text('\n\n'.join(sql) + '\n', encoding='utf-8')
print(f'Gerado {OUT} com {len(NEW_CUSTOMERS)} clientes, {len(NEW_PRODUCTS)} produtos, {len(demand)} séries mensais, {len(purchases)} compras, {len(items)} itens e {len(movs)} movimentos.')
