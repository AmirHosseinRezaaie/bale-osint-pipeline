# Input file examples

نمونه‌های این پوشه فقط برای آموزش قالب ورودی هستند. فایل واقعی خود را با نامی جداگانه در همین پوشه قرار دهید و در `.env` مقدار `INPUT_FILE` را تغییر دهید.

Supported formats: TXT, CSV, XLSX and JSON. For CSV/XLSX, the first row may contain a column named `url`, `link`, `target`, `username`, `invite`, `لینک`, `نشانی` or `هدف`. If no recognized header exists, the first column is used. TXT uses one target per line; JSON accepts a string array or `{ "targets": [...] }`.

Only use destinations you are authorised to access. File runs resolve each destination and send the membership request automatically. Use `--dry-run` to validate destinations without joining.

After a file run, `../logs/failed_with_reasons.csv` records unsuccessful rows and reasons. `../logs/failed_targets.<same extension>` contains valid failed targets in the original input format so it can be used again. These files are private and ignored by Git.

Real input files must stay private. The repository ignore policy only allows these exact sample filenames.
