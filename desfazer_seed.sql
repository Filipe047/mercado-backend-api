-- Remove o histórico sintético e repõe os valores originais (backup de 2026-11-14)
BEGIN;
DELETE FROM public.purchases WHERE id LIKE 'SEED-%';           -- apaga os itens em cascata
DELETE FROM public.stock_movements WHERE id LIKE 'SEED-%';
DELETE FROM public.monthly_demand WHERE source = 'seed-historico';
DELETE FROM public.stock WHERE product_id BETWEEN 'PRD-201' AND 'PRD-299';
DELETE FROM public.barcodes WHERE product_id BETWEEN 'PRD-201' AND 'PRD-299';
DELETE FROM public.products WHERE id BETWEEN 'PRD-201' AND 'PRD-299';
DELETE FROM public.customers WHERE id BETWEEN 'CLI-0501' AND 'CLI-0555';
DELETE FROM public.suppliers WHERE id BETWEEN 'FOR-041' AND 'FOR-049';
UPDATE public.customers SET spend = 63780.0, visits = 24 WHERE id = 'CLI-0192';
UPDATE public.customers SET spend = 28930.0, visits = 11 WHERE id = 'CLI-0317';
UPDATE public.customers SET spend = 89450.0, visits = 37 WHERE id = 'CLI-0086';
UPDATE public.customers SET spend = 15780.0, visits = 6 WHERE id = 'CLI-0421';
UPDATE public.customers SET spend = 36420.0, visits = 15 WHERE id = 'CLI-0154';
UPDATE public.customers SET spend = 41890.0, visits = 16 WHERE id = 'CLI-0279';
UPDATE public.customers SET spend = 24190.0, visits = 10 WHERE id = 'CLI-0363';
UPDATE public.customers SET spend = 50340.0, visits = 19 WHERE id = 'CLI-0248';
COMMIT;
