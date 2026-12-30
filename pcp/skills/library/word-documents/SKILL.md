---
name: word-documents
description: Create or edit Word documents.
metadata:
  category: documents
  keywords: "word document, docx, .docx, resume, cover letter"
---

1. Ask who reads it and what they must do after reading, unless that is clear.
2. For an existing file, read it with `file_reader` and keep its styles, numbering and headers.
3. Use real heading styles, lists and tables, never spaces or manual numbers.
4. Create the file with `file_writer`, then read it back and check headings, tables and names.
5. Say what you could not check, such as page breaks in Word itself.
