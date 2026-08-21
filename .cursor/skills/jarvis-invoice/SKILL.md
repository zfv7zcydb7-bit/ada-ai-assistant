---
name: jarvis-invoice
description: Create CRM clients and invoices for Jarvis; Gmail draft only never auto-send.
---

# Jarvis 發票／CRM

## 流程
1. 「新客戶 Acme 電郵 a@b.com」→ 寫入 `D:\Ada AI Assistant\crm\crm.md` 同腦圖。
2. 「開發票給 Acme 金額 5000」→ `D:\Ada AI Assistant\crm\invoices\INV-*.md` + Gmail **draft only**。
3. 唔好 `messages.send`；只用 drafts.create 或 mailto 草稿視窗。

## 檔案
- `jarvis/crm_invoice.py`
- 範本：`D:\Ada AI Assistant\crm\invoice_template.md`
