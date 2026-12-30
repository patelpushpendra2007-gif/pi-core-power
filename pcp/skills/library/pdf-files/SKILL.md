---
name: pdf-files
description: Read, create, split, merge or extract data from PDF files.
metadata:
  category: documents
  keywords: "pdf, merge pdf, split pdf, extract from pdf, scanned pdf"
---

1. Read the text with `file_reader`. Little or no text usually means a scan, which needs OCR.
2. For tables, compare row counts and totals with the page, because extraction often shifts columns.
3. Quote the page number for every fact you take from a long PDF.
4. To split, merge or rotate, use `pypdf` and write a new file. Never overwrite the original.
5. Open the result and check the page count and the first and last page.
