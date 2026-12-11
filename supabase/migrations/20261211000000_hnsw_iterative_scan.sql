-- HNSW 搜尋加上篩選條件（語言、分類）時，預設只取最近 40 筆再篩選，可能一筆不剩。
-- pgvector 0.8+ 的 iterative scan 會持續搜尋直到結果足夠。
-- 設為資料庫預設值，讓所有新連線（包括 Supabase SQL Editor）都生效。
-- 注意：Supabase session pooler 會重用既有的後端連線，那些連線不會套用新預設值，
-- 因此後端程式另外在每個連線上設定（見 backend/app/db.py）。
alter database postgres set hnsw.iterative_scan = 'relaxed_order';
